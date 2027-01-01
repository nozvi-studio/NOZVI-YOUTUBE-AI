import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { handle, readEnv } from "../../supabase/functions/market-access/index.ts";

const SECRET = "s".repeat(40);
const KEY = "sb_secret_private";
const env = { url: "https://db.test", secretKey: KEY, accessSecret: SECRET };

/** A tiny Supabase: the two tables and the account API the function talks to. */
function supabase({ fail } = {}) {
  const profiles = [
    { id: "u-admin", email: "boss@x.vn", full_name: "Sếp", role: "admin", is_active: true, allowed_market_ids: [], created_at: "2026-12-01T00:00:00Z" },
    { id: "u-lan", email: "lan@x.vn", full_name: "Lan", role: "member", is_active: true, allowed_market_ids: ["kr", "new"], created_at: "2026-12-02T00:00:00Z" },
  ];
  const markets = ["kr", "jp", "th", "new"].map((id) => ({ id, code: id.toUpperCase(), name: id, target_language: id, is_active: true }));
  const activity = {
    user_activity: [
      { user_id: "u-lan", machine_id: "m1", machine_name: "MAY-LAN", signed_in: true, last_seen_at: "2026-12-30T07:00:00Z" },
    ],
    job_runs: [
      { id: "j1", user_id: "u-lan", actor_email: null, machine_name: "MAY-LAN", video_name: "phim.mp4", market_codes: ["KR"], current_stage: "render", status: "running", progress_pct: 40, started_at: "2026-12-30T06:00:00Z", updated_at: "2026-12-30T07:00:00Z", finished_at: null },
      { user_id: null, actor_email: "cu@x.vn", machine_name: null, video_name: "cu.mp4", market_codes: null, current_stage: "completed", status: "completed", progress_pct: 100, started_at: "2026-12-29T06:00:00Z", updated_at: "2026-12-29T07:00:00Z", finished_at: "2026-12-29T07:00:00Z" },
    ],
    transvoice_event_logs: [
      { event_type: "auth_login", message: "Đăng nhập trên máy MAY-LAN.", actor_id: "u-lan", metadata: { machineId: "m1", machineName: "MAY-LAN" }, created_at: "2026-12-30T06:00:00Z" },
      { event_type: "auth_logout", message: "Đăng xuất.", actor_id: null, metadata: null, created_at: "2026-12-29T06:00:00Z" },
      { event_type: "task_translate_completed", actor_id: null, task_id: "j1", metadata: { costUsd: 0.0123 }, message: "Đã dịch xong 20 câu thoại sang Tiếng Hàn (KR, chi phí $0.0123).", created_at: "2026-12-29T05:00:00Z" },
      { event_type: "srt_job_added", actor_id: "u-lan", task_id: "x", metadata: { fileName: "phim.srt" }, message: "Thêm file phim.srt.", created_at: "2026-12-29T04:00:00Z" },
    ],
  };
  const calls = [];
  const fetchFn = async (input, init = {}) => {
    const url = new URL(input);
    const method = init.method ?? "GET";
    const body = init.body ? JSON.parse(init.body) : null;
    calls.push({ method, path: url.pathname, query: Object.fromEntries(url.searchParams), body, headers: init.headers });
    const forced = fail?.({ method, path: url.pathname, body });
    if (forced) return Response.json(forced.body ?? {}, { status: forced.status });
    if (url.pathname === "/auth/v1/admin/users") {
      profiles.push({ id: `u-${profiles.length}`, email: body.email, full_name: body.user_metadata.full_name || body.email.split("@")[0], role: "member", is_active: true, allowed_market_ids: [], created_at: "2026-12-29T00:00:00Z" });
      return Response.json({ id: `u-${profiles.length - 1}` });
    }
    if (url.pathname.startsWith("/auth/v1/admin/users/")) return Response.json({});
    const table = { profiles, markets, ...activity }[url.pathname.split("/").at(-1)];
    if (method === "GET") {
      const types = url.searchParams.get("event_type")?.match(/^in\.\((.*)\)$/)?.[1].split(",");
      return Response.json(types ? table.filter((row) => types.includes(row.event_type)) : table);
    }
    if (method === "POST") {
      table.push(body);
      return new Response(null, { status: 201 });
    }
    const rows = table.filter((row) =>
      [...url.searchParams].every(([name, value]) => name === "select" || `eq.${row[name]}` === value)
    );
    rows.forEach((row) => Object.assign(row, body));
    return Response.json(rows);
  };
  return { profiles, markets, calls, fetchFn, find: (email) => profiles.find((p) => p.email === email) };
}

function post(body, { secret = SECRET, method = "POST" } = {}) {
  return new Request("https://fn.test/market-access", {
    method,
    headers: { "content-type": "application/json", ...(secret === null ? {} : { "x-access-secret": secret }) },
    body: method === "GET" ? undefined : JSON.stringify(body),
  });
}

async function apply(db, body) {
  const response = await handle(post({ action: "apply", ...body }), env, db.fetchFn);
  assert.equal(response.status, 200);
  return response.json();
}

test("a wrong, missing or unset secret is refused before anything is read", async () => {
  const cases = [
    [env, "x".repeat(40)],
    [env, null],
    [env, ""],
    [{ ...env, accessSecret: "" }, ""],
    [{ ...env, accessSecret: "" }, null],
    // Too short to be safe on a public address.
    [{ ...env, accessSecret: "short" }, "short"],
  ];
  for (const [used, secret] of cases) {
    const db = supabase();
    const response = await handle(post({ action: "list" }, { secret }), used, db.fetchFn);
    assert.equal(response.status, 401);
    assert.equal(db.calls.length, 0);
  }
});

test("the new secret key is read, never the old service_role one", () => {
  const values = {
    SUPABASE_URL: "https://db.test",
    SUPABASE_SECRET_KEYS: JSON.stringify({ default: KEY }),
    SUPABASE_SERVICE_ROLE_KEY: "legacy",
    MARKET_ACCESS_SECRET: SECRET,
  };
  assert.deepEqual(readEnv((name) => values[name]), env);
  assert.equal(readEnv((name) => ({ ...values, SUPABASE_SECRET_KEYS: undefined })[name]).secretKey, "");
});

test("list gives every account and market", async () => {
  const db = supabase();
  const body = await (await handle(post({ action: "list" }), env, db.fetchFn)).json();
  assert.deepEqual(body.accounts[1], {
    email: "lan@x.vn", fullName: "Lan", role: "member", isActive: true,
    createdAt: "2026-12-02T00:00:00Z", marketIds: ["kr", "new"],
  });
  assert.deepEqual(body.markets[0], { id: "kr", code: "KR", name: "kr", targetLanguage: "kr", isActive: true });
});

test("the key travels only where Supabase accepts it", async () => {
  const db = supabase();
  await handle(post({ action: "list" }), env, db.fetchFn);
  for (const { headers } of db.calls) {
    assert.equal(headers.apikey, KEY);
    assert.equal("Authorization" in headers, false);
  }
});

test("only columns the database lets the function use are named", async () => {
  const db = supabase();
  const migration = ["1002_market_access", "1003_activity_log", "1004_sheet_events"]
    .map((name) => readFileSync(new URL(`../../backend/alembic/versions/${name}.py`, import.meta.url), "utf8"))
    .join("\n")
    // Python joins neighbouring strings.
    .replace(/"\s*\n\s*"/g, "");
  const allowed = {};
  for (const [, action, columns, table] of migration.matchAll(/GRANT (\w+) \(([^)]+)\) ON public\.(\w+)/g)) {
    (allowed[`${action} ${table}`] ??= []).push(...columns.split(/,\s*/));
  }
  await handle(post({ action: "list" }), env, db.fetchFn);
  await handle(post({ action: "activity" }), env, db.fetchFn);
  await apply(db, {
    accounts: [{ email: "lan@x.vn", fullName: "L", isActive: false }],
    grants: [{ email: "lan@x.vn", columns: ["kr"], granted: [] }],
    markets: [{ id: "kr", isActive: false }],
    by: "boss@x.vn",
  });
  const calls = db.calls.filter((c) => c.path.startsWith("/rest/"));
  assert.ok(calls.some((c) => c.method === "PATCH"));
  for (const { method, path, query, body } of calls) {
    const table = path.split("/").at(-1);
    if (method === "POST") {
      for (const column of Object.keys(body)) assert.ok(allowed[`INSERT ${table}`].includes(column), column);
      continue;
    }
    // Without `select`, PostgREST returns every column, and the database refuses that.
    const { select, order = "", limit, ...filters } = query;
    const sorted = order.split(",").filter(Boolean).map((column) => column.split(".")[0]);
    const read = [...select.split(","), ...sorted, ...Object.keys(filters)];
    for (const column of read) assert.ok(allowed[`SELECT ${table}`].includes(column), `${table}.${column}`);
    if (method === "PATCH") for (const column of Object.keys(body)) assert.ok(allowed[`UPDATE ${table}`].includes(column), column);
  }
});

test("activity says who is on which machine, what runs and who signed in, and only reads", async () => {
  const db = supabase();
  const body = await (await handle(post({ action: "activity" }), env, db.fetchFn)).json();
  assert.deepEqual(body.machines, [
    { machineId: "m1", machineName: "MAY-LAN", email: "lan@x.vn", signedIn: true, lastSeenAt: "2026-12-30T07:00:00Z" },
  ]);
  assert.deepEqual(body.jobs[0], {
    email: "lan@x.vn", machineName: "MAY-LAN", videoName: "phim.mp4", marketCodes: ["KR"], stage: "render",
    status: "running", progress: 40, startedAt: "2026-12-30T06:00:00Z", updatedAt: "2026-12-30T07:00:00Z", finishedAt: null,
  });
  // The account is gone, but the job still says who ran it.
  assert.deepEqual([body.jobs[1].email, body.jobs[1].machineName, body.jobs[1].marketCodes], ["cu@x.vn", "", []]);
  assert.deepEqual(body.logins, [
    { at: "2026-12-30T06:00:00Z", email: "lan@x.vn", event: "login", machineId: "m1", machineName: "MAY-LAN" },
    { at: "2026-12-29T06:00:00Z", email: "", event: "logout", machineId: "", machineName: "" },
  ]);
  assert.deepEqual(new Set(db.calls.map((c) => c.method)), new Set(["GET"]));
  const query = (table) => db.calls.find((c) => c.path.endsWith(table)).query;
  assert.deepEqual([query("job_runs").order, query("job_runs").limit], ["started_at.desc", "200"]);
  assert.equal(query("transvoice_event_logs").event_type, "in.(auth_login,auth_logout)");
  assert.deepEqual([query("transvoice_event_logs").order, query("transvoice_event_logs").limit], ["created_at.desc", "200"]);
});

test("events read like the app's log, with the video but without any cost", async () => {
  const db = supabase();
  const { events } = await (await handle(post({ action: "activity" }), env, db.fetchFn)).json();
  assert.equal(events.length, 4);
  assert.deepEqual(events[2], {
    at: "2026-12-29T05:00:00Z", email: "lan@x.vn", type: "task_translate_completed",
    message: "Đã dịch xong 20 câu thoại sang Tiếng Hàn (KR).", videoName: "phim.mp4",
  });
  assert.equal(events[3].videoName, "phim.srt");
  assert.doesNotMatch(JSON.stringify(events), /0\.0123|chi phí/);
  const { query } = db.calls.find((c) => c.query.select?.includes("message"));
  assert.deepEqual([query.order, query.limit], ["created_at.desc", "200"]);
});

test("before the database upgrade only the events are missing", async () => {
  const db = supabase();
  const fetchFn = async (input, init) =>
    String(input).includes("message") ? Response.json({}, { status: 403 }) : db.fetchFn(input, init);
  const response = await handle(post({ action: "activity" }), env, fetchFn);
  const body = await response.json();
  assert.deepEqual([response.status, body.events, body.logins.length, body.jobs.length], [200, null, 2, 2]);
});

test("a market switched in the sheet is an event with its author", async () => {
  const db = supabase();
  await apply(db, { markets: [{ id: "kr", isActive: false }, { id: "jp", isActive: true }], by: "Boss@x.vn" });
  const added = db.calls.filter((c) => c.method === "POST").map((c) => c.body);
  // JP was on already, so nothing happened to it.
  assert.deepEqual(added, [{
    actor_id: "u-admin", event_type: "market_disabled",
    message: "Tạm tắt thị trường [KR] kr từ Google Sheet.", metadata: { marketCode: "KR" },
  }]);
});

test("someone without an account in the app is named in the event itself", async () => {
  const db = supabase();
  await apply(db, { markets: [{ id: "kr", isActive: false }], by: "ke.toan@x.vn" });
  const [added] = db.calls.filter((c) => c.method === "POST").map((c) => c.body);
  assert.deepEqual([added.actor_id, added.message], [null, "Tạm tắt thị trường [KR] kr từ Google Sheet. Người bấm: ke.toan@x.vn."]);
});

test("a market is switched even when the event cannot be written", async () => {
  const db = supabase({ fail: ({ method, path }) => (method === "POST" && path.endsWith("/transvoice_event_logs") ? { status: 403 } : null) });
  const { markets } = await apply(db, { markets: [{ id: "kr", isActive: false }] });
  assert.deepEqual([markets[0].ok, markets[0].message], [true, "Đã tắt. Chưa ghi được vào Nhật ký của app."]);
  assert.equal(db.markets[0].is_active, false);
});

test("a database without the activity tables is reported, not half shown", async () => {
  const db = supabase({ fail: ({ path }) => (path.endsWith("/user_activity") ? { status: 404 } : null) });
  assert.equal((await handle(post({ action: "activity" }), env, db.fetchFn)).status, 502);
});

test("an account without a name is listed with an empty one", async () => {
  const db = supabase();
  db.profiles[1].full_name = null;
  const body = await (await handle(post({ action: "list" }), env, db.fetchFn)).json();
  assert.equal(body.accounts[1].fullName, "");
});

test("a new account is a confirmed member that can get its markets in the same call", async () => {
  const db = supabase();
  const result = await apply(db, {
    accounts: [{ email: " Minh@X.vn ", fullName: "Minh", password: "matkhau1", role: "admin" }],
    grants: [{ email: "minh@x.vn", columns: ["kr"], granted: ["kr"] }],
  });
  assert.deepEqual([result.accounts[0].ok, result.grants[0].ok], [true, true]);
  const created = db.calls.find((c) => c.path === "/auth/v1/admin/users");
  assert.deepEqual(created.body, {
    email: "minh@x.vn", password: "matkhau1", email_confirm: true, user_metadata: { full_name: "Minh" },
  });
  assert.equal(db.find("minh@x.vn").role, "member");
  assert.deepEqual(db.find("minh@x.vn").allowed_market_ids, ["kr"]);
});

test("a new account can start locked", async () => {
  const db = supabase();
  await apply(db, { accounts: [{ email: "minh@x.vn", password: "matkhau1", isActive: false }] });
  assert.equal(db.find("minh@x.vn").is_active, false);
});

test("an account needs a real address and a long enough password", async () => {
  const db = supabase();
  const { accounts } = await apply(db, {
    accounts: [{ email: "a@x.vn" }, { email: "b@x.vn", password: "1234567" }, { email: "khong-phai-email", password: "matkhau1" }, { email: "lan@x.vn", password: "1234567" }],
  });
  assert.deepEqual(accounts.map((r) => r.ok), [false, false, false, false]);
  assert.match(accounts[1].message, /8 ký tự/);
  assert.equal(db.calls.some((c) => c.path.startsWith("/auth/")), false);
});

test("a member can be renamed, locked and given a new password", async () => {
  const db = supabase();
  const { accounts } = await apply(db, {
    accounts: [{ email: "lan@x.vn", fullName: "Lan Anh", isActive: false, password: "matkhaumoi" }],
  });
  assert.equal(accounts[0].ok, true);
  assert.deepEqual([db.find("lan@x.vn").full_name, db.find("lan@x.vn").is_active], ["Lan Anh", false]);
  const reset = db.calls.find((c) => c.path === "/auth/v1/admin/users/u-lan");
  assert.deepEqual([reset.method, reset.body], ["PUT", { password: "matkhaumoi" }]);
});

test("an admin account cannot be changed in any way", async () => {
  const db = supabase();
  const before = structuredClone(db.profiles);
  for (const change of [{ fullName: "x" }, { isActive: false }, { password: "matkhau1" }]) {
    const { accounts } = await apply(db, { accounts: [{ email: "BOSS@x.vn", ...change }] });
    assert.equal(accounts[0].ok, false);
  }
  const { grants } = await apply(db, { grants: [{ email: "boss@x.vn", columns: ["kr"], granted: ["kr"] }] });
  assert.equal(grants[0].ok, false);
  assert.deepEqual(db.profiles, before);
  assert.equal(db.calls.some((c) => c.method !== "GET"), false);
});

test("grants change only the columns the sheet sent", async () => {
  const db = supabase();
  const { grants } = await apply(db, { grants: [{ email: "lan@x.vn", columns: ["kr", "jp"], granted: ["jp"] }] });
  assert.equal(grants[0].ok, true);
  // "new" was added after the sheet was loaded, so the sheet did not know about it.
  assert.deepEqual([...db.find("lan@x.vn").allowed_market_ids].sort(), ["jp", "new"]);
});

test("a market that does not exist cannot be granted", async () => {
  const db = supabase();
  const { grants } = await apply(db, {
    grants: [
      { email: "lan@x.vn", columns: ["gone"], granted: ["gone"] },
      { email: "lan@x.vn", columns: ["kr"], granted: ["jp"] },
      { email: "nobody@x.vn", columns: ["kr"], granted: ["kr"] },
    ],
  });
  assert.deepEqual(grants.map((r) => r.ok), [false, false, false]);
  assert.deepEqual(db.find("lan@x.vn").allowed_market_ids, ["kr", "new"]);
});

test("a market can only be switched on and off", async () => {
  const db = supabase();
  const { markets } = await apply(db, { markets: [{ id: "kr", isActive: false, code: "XX" }, { id: "gone", isActive: true }] });
  assert.deepEqual(markets.map((r) => r.ok), [true, false]);
  assert.deepEqual([db.markets[0].is_active, db.markets[0].code], [false, "KR"]);
});

test("one bad row does not stop the others, and nothing private comes back", async () => {
  const db = supabase({
    fail: ({ path, body }) =>
      path === "/auth/v1/admin/users" && body.email === "a@x.vn"
        ? { status: 422, body: { error_code: "weak_password", msg: `bad matkhau1 ${KEY}` } }
        : null,
  });
  const logged = [];
  const saved = { log: console.log, error: console.error, warn: console.warn };
  for (const name of Object.keys(saved)) console[name] = (...args) => logged.push(args.join(" "));
  let text;
  try {
    const response = await handle(
      post({ action: "apply", accounts: [{ email: "a@x.vn", password: "matkhau1" }, { email: "b@x.vn", password: "matkhau2" }] }),
      env,
      db.fetchFn
    );
    text = await response.text();
  } finally {
    Object.assign(console, saved);
  }
  assert.deepEqual(JSON.parse(text).accounts.map((r) => r.ok), [false, true]);
  for (const secret of ["matkhau1", "matkhau2", KEY, SECRET]) {
    assert.equal(text.includes(secret), false);
    assert.equal(logged.join("\n").includes(secret), false);
  }
});

test("a network failure is one row's error, not a crash", async () => {
  const db = supabase();
  const fetchFn = async (input, init) => {
    if (init?.method === "PATCH" && String(input).includes("/markets")) throw new TypeError("network");
    return db.fetchFn(input, init);
  };
  const response = await handle(
    post({ action: "apply", markets: [{ id: "kr", isActive: false }], accounts: [{ email: "lan@x.vn", fullName: "L" }] }), env, fetchFn
  );
  const body = await response.json();
  assert.deepEqual([body.accounts[0].ok, body.markets[0].ok], [true, false]);
});

test("a request it does not understand changes nothing", async () => {
  for (const [body, method, status] of [[{}, "GET", 405], [{ action: "drop" }, "POST", 400], [{ action: "apply", accounts: "x" }, "POST", 400]]) {
    const db = supabase();
    assert.equal((await handle(post(body, { method }), env, db.fetchFn)).status, status);
    assert.equal(db.calls.some((c) => c.method !== "GET"), false);
  }
  const db = supabase({ fail: () => ({ status: 401 }) });
  assert.equal((await handle(post({ action: "list" }), env, db.fetchFn)).status, 502);
});
