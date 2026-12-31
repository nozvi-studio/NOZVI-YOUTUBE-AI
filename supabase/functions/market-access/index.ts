/**
 * Lets the admins' Google Sheet manage accounts and market grants.
 *
 * The key that can change everything stays here, inside Supabase. The sheet only holds
 * MARKET_ACCESS_SECRET, which opens the few actions below and nothing else. Activity (who is on
 * which machine, recent jobs, sign-ins and events) can only be read, except that switching a
 * market here adds an event, so that the app's log shows it too. Admin accounts cannot be
 * changed. The built-in JWT check has to be off for this function, because the sheet has no
 * signed-in user; the secret is checked on every call.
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

interface MachineRow {
  user_id: string;
  machine_id: string;
  machine_name: string;
  signed_in: boolean;
  last_seen_at: string;
}

interface JobRow {
  user_id: string | null;
  actor_email: string | null;
  machine_name: string | null;
  video_name: string;
  market_codes: string[] | null;
  current_stage: string;
  status: string;
  progress_pct: number;
  started_at: string;
  updated_at: string;
  finished_at: string | null;
}

interface LoginRow {
  event_type: string;
  actor_id: string | null;
  metadata: { machineId?: string; machineName?: string } | null;
  created_at: string;
}

interface EventRow {
  event_type: string;
  actor_id: string | null;
  task_id: string | null;
  message: string;
  metadata: { fileName?: string } | null;
  created_at: string;
}

interface EventJob {
  id: string;
  user_id: string | null;
  actor_email: string | null;
  video_name: string;
}

const MIN_SECRET_LENGTH = 32;
const MIN_PASSWORD_LENGTH = 8;
/** Jobs, sign-ins and events shown in the sheet. */
const RECENT_ROWS = 200;
/** Ids in one address, which must not get too long. */
const IDS_PER_READ = 100;
/** What the app writes into some messages; costs stay out of the sheet. */
const COST = /,? *chi phí \$[\d.]*\d/g;
const EMAIL = /^[^\s@,()]+@[^\s@,()]+\.[^\s@,()]+$/;
const ADMIN_READ_ONLY = "Tài khoản quản trị viên chỉ xem, không sửa từ file này.";

/** A problem to show in the sheet, next to the row that caused it. */
class RowError extends Error {}

/** The database does not let this function read something, so it was not upgraded yet. */
class NotAllowedError extends Error {}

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
  async function send(
    method: string,
    path: string,
    body?: unknown,
    prefer = "return=representation"
  ): Promise<Response> {
    return await fetchFn(`${env.url}${path}`, {
      method,
      headers: {
        // Secret keys are not JWTs: Supabase wants them here and not in Authorization.
        apikey: env.secretKey,
        "Content-Type": "application/json",
        Prefer: prefer,
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  }

  async function read<T>(path: string): Promise<T[]> {
    const response = await send("GET", path);
    if (response.status === 401 || response.status === 403) throw new NotAllowedError();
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
    machines: () =>
      read<MachineRow>(
        "/rest/v1/user_activity?select=user_id,machine_id,machine_name,signed_in,last_seen_at&order=last_seen_at.desc"
      ),
    jobs: () =>
      read<JobRow>(
        "/rest/v1/job_runs?select=user_id,actor_email,machine_name,video_name,market_codes,current_stage,status," +
          `progress_pct,started_at,updated_at,finished_at&order=started_at.desc&limit=${RECENT_ROWS}`
      ),
    logins: () =>
      read<LoginRow>(
        "/rest/v1/transvoice_event_logs?select=event_type,actor_id,metadata,created_at" +
          `&event_type=in.(auth_login,auth_logout)&order=created_at.desc&limit=${RECENT_ROWS}`
      ),
    events: () =>
      read<EventRow>(
        "/rest/v1/transvoice_event_logs?select=event_type,actor_id,task_id,message,metadata,created_at" +
          `&order=created_at.desc&limit=${RECENT_ROWS}`
      ),
    eventJobs: (ids: string[]) =>
      read<EventJob>(
        `/rest/v1/job_runs?select=id,user_id,actor_email,video_name&id=in.(${ids.map(encodeURIComponent).join(",")})`
      ),
    /** False when it was not saved. What it tells about is done already, so this never throws. */
    addEvent: async (values: Record<string, unknown>): Promise<boolean> => {
      try {
        // Nothing is asked back: the function may not read every column of the new row.
        return (await send("POST", "/rest/v1/transvoice_event_logs", values, "return=minimal")).ok;
      } catch {
        return false;
      }
    },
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

async function applyMarket(
  client: Client,
  profiles: Profile[],
  known: Market[],
  by: string,
  change: MarketChange
): Promise<string> {
  const market = known.find((row) => row.id === change.id);
  if (!market) throw new RowError("Thị trường đã bị xóa. Hãy tải lại danh sách.");
  const done = change.isActive ? "Đã bật." : "Đã tắt.";
  const changed = market.is_active !== change.isActive;
  await client.updateMarket(market.id, { is_active: change.isActive, updated_at: new Date().toISOString() });
  market.is_active = change.isActive;
  if (!changed) return done;

  const actor = by ? profiles.find((row) => normalizeEmail(row.email) === by) : undefined;
  const author = by && !actor ? ` Người bấm: ${by}.` : "";
  const saved = await client.addEvent({
    actor_id: actor?.id ?? null,
    event_type: change.isActive ? "market_enabled" : "market_disabled",
    message:
      `${change.isActive ? "Kích hoạt" : "Tạm tắt"} thị trường [${market.code}] ${market.name} từ Google Sheet.` + author,
    metadata: { marketCode: market.code },
  });
  return saved ? done : `${done} Chưa ghi được vào Nhật ký của app.`;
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

/** The newest events with the videos they are about, or null before the database upgrade. */
async function recentEvents(client: Client): Promise<{ rows: EventRow[]; jobs: Map<string, EventJob> } | null> {
  try {
    const rows = await client.events();
    const ids = [...new Set(rows.flatMap((row) => row.task_id ?? []))];
    const parts: Promise<EventJob[]>[] = [];
    for (let start = 0; start < ids.length; start += IDS_PER_READ) {
      parts.push(client.eventJobs(ids.slice(start, start + IDS_PER_READ)));
    }
    return { rows, jobs: new Map((await Promise.all(parts)).flat().map((job) => [job.id, job])) };
  } catch (err) {
    if (err instanceof NotAllowedError) return null;
    throw err;
  }
}

async function activity(client: Client) {
  const [profiles, machines, jobs, logins, events] = await Promise.all([
    client.profiles(),
    client.machines(),
    client.jobs(),
    client.logins(),
    recentEvents(client),
  ]);
  const emails = new Map(profiles.map((row) => [row.id, row.email]));
  const emailOf = (id: string | null) => (id && emails.get(id)) || "";
  return {
    machines: machines.map((row) => ({
      machineId: row.machine_id,
      machineName: row.machine_name,
      email: emailOf(row.user_id),
      signedIn: row.signed_in,
      lastSeenAt: row.last_seen_at,
    })),
    jobs: jobs.map((row) => ({
      email: emailOf(row.user_id) || row.actor_email || "",
      machineName: row.machine_name ?? "",
      videoName: row.video_name,
      marketCodes: row.market_codes ?? [],
      stage: row.current_stage,
      status: row.status,
      progress: row.progress_pct,
      startedAt: row.started_at,
      updatedAt: row.updated_at,
      finishedAt: row.finished_at,
    })),
    logins: logins.map((row) => ({
      at: row.created_at,
      email: emailOf(row.actor_id),
      event: row.event_type === "auth_login" ? "login" : "logout",
      machineId: row.metadata?.machineId ?? "",
      machineName: row.metadata?.machineName ?? "",
    })),
    events:
      events &&
      events.rows.map((row) => {
        const job = row.task_id ? events.jobs.get(row.task_id) : undefined;
        return {
          at: row.created_at,
          email: emailOf(row.actor_id) || emailOf(job?.user_id ?? null) || job?.actor_email || "",
          type: row.event_type,
          message: row.message.replace(COST, ""),
          videoName: job?.video_name ?? row.metadata?.fileName ?? "",
        };
      }),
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
    if (body.action === "activity") return Response.json(await activity(client));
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
    // Who pressed the button, as the sheet says it.
    const by = EMAIL.test(normalizeEmail(body.by)) ? normalizeEmail(body.by) : "";
    // Accounts first, so that a new one can be given its markets in the same call.
    return Response.json({
      accounts: await eachRow(accounts, (row) => normalizeEmail(row.email), (row) => applyAccount(client, profiles, row)),
      grants: await eachRow(grants, (row) => normalizeEmail(row.email), (row) => applyGrant(client, profiles, marketIds, row)),
      markets: await eachRow(markets, (row) => row.id, (row) => applyMarket(client, profiles, known, by, row)),
    });
  } catch {
    return refuse(502, "Không đọc được dữ liệu trên Supabase. Hãy kiểm tra khóa và quyền của hàm.");
  }
}

if (typeof Deno !== "undefined") {
  const { env } = Deno;
  Deno.serve((req) => handle(req, readEnv((name) => env.get(name)), fetch));
}
