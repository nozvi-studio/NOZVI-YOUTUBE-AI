/**
 * Lets the admins' Google Sheet manage accounts and market grants.
 *
 * The key that can change everything stays here, inside Supabase. The sheet only holds
 * MARKET_ACCESS_SECRET, which opens the few actions below and nothing else: no other table is
 * read, and admin accounts cannot be changed. The built-in JWT check has to be off for this
 * function, because the sheet has no signed-in user; the secret is checked on every call.
 *
 * One file without imports, so it can be pasted into the Supabase dashboard.
 */

declare const Deno:
  | { env: { get(name: string): string | undefined }; serve(handler: (req: Request) => Promise<Response>): void }
  | undefined;

export interface Env {
  url: string;
  secretKey: string;
  accessSecret: string;
}

interface Profile {
  id: string;
  email: string;
  full_name: string | null;
  role: string;
  is_active: boolean;
  allowed_market_ids: string[];
  created_at: string;
}

interface Market {
  id: string;
  code: string;
  name: string;
  target_language: string;
  is_active: boolean;
}

interface AccountChange {
  email: string;
  fullName?: string;
  password?: string;
  isActive?: boolean;
}

interface GrantChange {
  email: string;
  /** The markets this change is about; every other grant is left as it is. */
  columns: string[];
  granted: string[];
}

interface MarketChange {
  id: string;
  isActive: boolean;
}

interface RowResult {
  key: string;
  ok: boolean;
  message: string;
}

const MIN_SECRET_LENGTH = 32;
const MIN_PASSWORD_LENGTH = 8;
const EMAIL = /^[^\s@,()]+@[^\s@,()]+\.[^\s@,()]+$/;
const ADMIN_READ_ONLY = "Tài khoản quản trị viên chỉ xem, không sửa từ file này.";

/** A problem to show in the sheet, next to the row that caused it. */
class RowError extends Error {}

export function readEnv(get: (name: string) => string | undefined): Env {
  let secretKey = "";
  try {
    secretKey = JSON.parse(get("SUPABASE_SECRET_KEYS") ?? "{}").default ?? "";
  } catch {
    // Left empty: every call to Supabase is then refused.
  }
  return { url: get("SUPABASE_URL") ?? "", secretKey, accessSecret: get("MARKET_ACCESS_SECRET") ?? "" };
}

async function isAuthorized(req: Request, env: Env): Promise<boolean> {
  if (env.accessSecret.length < MIN_SECRET_LENGTH) return false;
  const digest = async (text: string) =>
    new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));
  const [given, expected] = await Promise.all([
    digest(req.headers.get("x-access-secret") ?? ""),
    digest(env.accessSecret),
  ]);
  // Every byte is compared, so the time taken says nothing about how close a guess was.
  let difference = 0;
  for (let i = 0; i < expected.length; i++) difference |= given[i] ^ expected[i];
  return difference === 0;
}

function supabaseClient(env: Env, fetchFn: typeof fetch) {
  async function send(method: string, path: string, body?: unknown): Promise<Response> {
    return await fetchFn(`${env.url}${path}`, {
      method,
      headers: {
        // Secret keys are not JWTs: Supabase wants them here and not in Authorization.
        apikey: env.secretKey,
        "Content-Type": "application/json",
        Prefer: "return=representation",
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  }

  async function read<T>(path: string): Promise<T[]> {
    const response = await send("GET", path);
    if (!response.ok) throw new Error(`read failed: ${response.status}`);
    return await response.json();
  }

  async function update(path: string, values: Record<string, unknown>): Promise<void> {
    const response = await send("PATCH", path, values);
    if (!response.ok) throw new RowError(`Không ghi được dữ liệu (mã ${response.status}).`);
    if ((await response.json()).length !== 1) {
      throw new RowError("Dữ liệu đã thay đổi. Hãy tải lại danh sách.");
    }
  }

  async function account(method: string, path: string, body: unknown): Promise<void> {
    const response = await send(method, path, body);
    if (response.ok) return;
    const { error_code: code } = await response.json().catch(() => ({}));
    // Only our own words: the reply may repeat what was sent.
    if (code === "email_exists") throw new RowError("Email này đã có tài khoản đăng nhập.");
    if (code === "weak_password") throw new RowError("Mật khẩu quá yếu. Hãy đặt mật khẩu khác.");
    throw new RowError(`Không lưu được tài khoản (mã ${response.status}).`);
  }

  return {
    profiles: () =>
      read<Profile>(
        "/rest/v1/profiles?select=id,email,full_name,role,is_active,allowed_market_ids,created_at&order=created_at,id"
      ),
    markets: () => read<Market>("/rest/v1/markets?select=id,code,name,target_language,is_active&order=code"),
    // `role` is repeated here in case someone was made an admin a moment ago.
    updateMember: (id: string, values: Record<string, unknown>) =>
      update(`/rest/v1/profiles?id=eq.${encodeURIComponent(id)}&role=eq.member&select=id`, values),
    updateMarket: (id: string, values: Record<string, unknown>) =>
      update(`/rest/v1/markets?id=eq.${encodeURIComponent(id)}&select=id`, values),
    createUser: (email: string, password: string, fullName: string) =>
      account("POST", "/auth/v1/admin/users", {
        email,
        password,
        email_confirm: true,
        user_metadata: { full_name: fullName },
      }),
    setPassword: (id: string, password: string) =>
      account("PUT", `/auth/v1/admin/users/${encodeURIComponent(id)}`, { password }),
  };
}

type Client = ReturnType<typeof supabaseClient>;

const normalizeEmail = (email: unknown) => String(email ?? "").trim().toLowerCase();

function findMember(profiles: Profile[], email: string): Profile | undefined {
  const profile = profiles.find((row) => normalizeEmail(row.email) === email);
  if (profile && profile.role !== "member") throw new RowError(ADMIN_READ_ONLY);
  return profile;
}

async function applyAccount(client: Client, profiles: Profile[], change: AccountChange): Promise<string> {
  const email = normalizeEmail(change.email);
  let member = findMember(profiles, email);
  const values: Record<string, unknown> = {};
  if (typeof change.isActive === "boolean") values.is_active = change.isActive;
  const password = typeof change.password === "string" ? change.password : "";
  const fullName = typeof change.fullName === "string" ? change.fullName.trim() : undefined;
  if (password && password.length < MIN_PASSWORD_LENGTH) {
    throw new RowError(`Mật khẩu cần tối thiểu ${MIN_PASSWORD_LENGTH} ký tự.`);
  }

  if (!member) {
    if (!EMAIL.test(email)) throw new RowError("Email không hợp lệ.");
    if (!password) throw new RowError(`Tài khoản mới cần mật khẩu, tối thiểu ${MIN_PASSWORD_LENGTH} ký tự.`);
    await client.createUser(email, password, fullName ?? "");
    // The database adds the profile itself, as a member without any market.
    const fresh = await client.profiles();
    profiles.splice(0, profiles.length, ...fresh);
    member = findMember(profiles, email);
    if (!member) throw new RowError("Đã tạo đăng nhập nhưng chưa có hồ sơ. Hãy tải lại danh sách.");
    if (values.is_active === false) await client.updateMember(member.id, values);
    return "Đã tạo tài khoản.";
  }

  if (fullName !== undefined) values.full_name = fullName;
  if (Object.keys(values).length > 0) await client.updateMember(member.id, values);
  if (password) await client.setPassword(member.id, password);
  return password ? "Đã lưu và đổi mật khẩu." : "Đã lưu.";
}

async function applyGrant(
  client: Client,
  profiles: Profile[],
  marketIds: Set<string>,
  change: GrantChange
): Promise<string> {
  const member = findMember(profiles, normalizeEmail(change.email));
  if (!member) throw new RowError("Chưa có tài khoản này.");
  if (!change.columns.every((id) => marketIds.has(id))) {
    throw new RowError("Có thị trường đã bị xóa. Hãy tải lại danh sách.");
  }
  if (!change.granted.every((id) => change.columns.includes(id))) throw new RowError("Dữ liệu quyền không hợp lệ.");
  const kept = member.allowed_market_ids.filter((id) => !change.columns.includes(id));
  const next = [...kept, ...new Set(change.granted)];
  await client.updateMember(member.id, { allowed_market_ids: next });
  member.allowed_market_ids = next;
  return "Đã lưu quyền.";
}

async function eachRow<T>(rows: T[], key: (row: T) => string, run: (row: T) => Promise<string>): Promise<RowResult[]> {
  const results: RowResult[] = [];
  for (const row of rows) {
    try {
      results.push({ key: key(row), ok: true, message: await run(row) });
    } catch (err) {
      const message = err instanceof RowError ? err.message : "Không kết nối được cơ sở dữ liệu. Hãy thử lại.";
      results.push({ key: key(row), ok: false, message });
    }
  }
  return results;
}

const isObject = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null;
const isIdList = (value: unknown) => Array.isArray(value) && value.every((id) => typeof id === "string");

function rowsOf<T>(value: unknown, isValid: (row: Record<string, unknown>) => boolean): T[] | null {
  if (value === undefined) return [];
  if (!Array.isArray(value) || !value.every((row) => isObject(row) && isValid(row))) return null;
  return value as T[];
}

async function list(client: Client) {
  const [profiles, markets] = await Promise.all([client.profiles(), client.markets()]);
  return {
    accounts: profiles.map((row) => ({
      email: row.email,
      fullName: row.full_name ?? "",
      role: row.role,
      isActive: row.is_active,
      createdAt: row.created_at,
      marketIds: row.allowed_market_ids,
    })),
    markets: markets.map((row) => ({
      id: row.id,
      code: row.code,
      name: row.name,
      targetLanguage: row.target_language,
      isActive: row.is_active,
    })),
  };
}

export async function handle(req: Request, env: Env, fetchFn: typeof fetch): Promise<Response> {
  const refuse = (status: number, error: string) => Response.json({ error }, { status });
  if (req.method !== "POST") return refuse(405, "Yêu cầu không hợp lệ.");
  if (!(await isAuthorized(req, env))) return refuse(401, "Mã bí mật không đúng hoặc chưa được cài.");

  const body = await req.json().catch(() => null);
  if (!isObject(body)) return refuse(400, "Yêu cầu không hợp lệ.");
  const client = supabaseClient(env, fetchFn);
  try {
    if (body.action === "list") return Response.json(await list(client));
    if (body.action !== "apply") return refuse(400, "Yêu cầu không hợp lệ.");

    const accounts = rowsOf<AccountChange>(body.accounts, (row) => typeof row.email === "string");
    const grants = rowsOf<GrantChange>(
      body.grants,
      (row) => typeof row.email === "string" && isIdList(row.columns) && isIdList(row.granted)
    );
    const markets = rowsOf<MarketChange>(
      body.markets,
      (row) => typeof row.id === "string" && typeof row.isActive === "boolean"
    );
    if (!accounts || !grants || !markets) return refuse(400, "Yêu cầu không hợp lệ.");

    const [profiles, known] = await Promise.all([client.profiles(), client.markets()]);
    const marketIds = new Set(known.map((market) => market.id));
    // Accounts first, so that a new one can be given its markets in the same call.
    return Response.json({
      accounts: await eachRow(accounts, (row) => normalizeEmail(row.email), (row) => applyAccount(client, profiles, row)),
      grants: await eachRow(grants, (row) => normalizeEmail(row.email), (row) => applyGrant(client, profiles, marketIds, row)),
      markets: await eachRow(markets, (row) => row.id, async (row) => {
        if (!marketIds.has(row.id)) throw new RowError("Thị trường đã bị xóa. Hãy tải lại danh sách.");
        await client.updateMarket(row.id, { is_active: row.isActive, updated_at: new Date().toISOString() });
        return row.isActive ? "Đã bật." : "Đã tắt.";
      }),
    });
  } catch {
    return refuse(502, "Không đọc được dữ liệu trên Supabase. Hãy kiểm tra khóa và quyền của hàm.");
  }
}

if (typeof Deno !== "undefined") {
  const { env } = Deno;
  Deno.serve((req) => handle(req, readEnv((name) => env.get(name)), fetch));
}
