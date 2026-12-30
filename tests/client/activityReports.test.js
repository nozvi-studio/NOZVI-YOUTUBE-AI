import assert from "node:assert/strict";
import test from "node:test";
import { reportActivity, startActivityReports } from "../../src/client/services/activityApi.ts";
import { AuthSessionController } from "../../src/client/services/authLifecycle.ts";

const SESSION = { accessToken: "t1", user: { id: "u1" } };
const PROFILE = { id: "u1", email: "lan@x.vn", role: "member", isActive: true };

function signedOutApp({ profile = async () => PROFILE, report } = {}) {
  let session = null;
  const reports = [];
  const order = [];
  const controller = new AuthSessionController(
    {
      signIn: async () => SESSION,
      signOut: async () => { order.push("signOut"); },
      getCurrentSession: async () => session,
      getAccessToken: async () => session?.accessToken ?? null,
      onAuthStateChange: () => () => {},
    },
    { getMe: profile },
    {
      isMounted: () => true,
      getSession: () => session,
      setSession: (next) => { session = next; },
      setProfile() {}, setIsProfileLoading() {}, setAuthNotice() {}, showToast() {},
      reportActivity: (event, token) => {
        reports.push([event, token]);
        order.push(event);
        return report?.();
      },
    }
  );
  return { controller, reports, order, session: () => session };
}

test("signing in and out is reported once each, reopening the app is not", async () => {
  const app = signedOutApp();
  await app.controller.hydrateInitialSession(SESSION);
  assert.deepEqual(app.reports, []);
  await app.controller.login({ email: "lan@x.vn", password: "x" });
  await app.controller.logout();
  assert.deepEqual(app.reports, [["login", "t1"], ["logout", "t1"]]);
  assert.deepEqual(app.order, ["login", "logout", "signOut"]);
});

test("a report that never ends does not hold up signing in or out", async () => {
  const app = signedOutApp({ report: () => new Promise(() => {}) });
  assert.equal((await app.controller.login({ email: "a", password: "b" })).id, "u1");
  await app.controller.logout();
  assert.equal(app.session(), null);
});

test("a refused account and an ended session are not sign-ins or sign-outs", async () => {
  const refused = signedOutApp({ profile: async () => { throw Object.assign(new Error("no"), { status: 403 }); } });
  await refused.controller.login({ email: "a", password: "b" });
  assert.deepEqual(refused.reports, []);

  const ended = signedOutApp();
  await ended.controller.login({ email: "a", password: "b" });
  await ended.controller.handleAuthError(401);
  assert.deepEqual(ended.reports, [["login", "t1"]]);
});

test("a report carries the session and gives up quietly", async () => {
  const calls = [];
  await reportActivity("login", "t1", async (url, init) => {
    calls.push([url, init.method, JSON.parse(init.body), init.headers.Authorization, init.signal instanceof AbortSignal]);
    return new Response(null, { status: 204 });
  });
  assert.deepEqual(calls, [["/api/v1/auth/me/activity", "POST", { event: "login" }, "Bearer t1", true]]);
  await reportActivity("active", "t1", async () => { throw new TypeError("offline"); });
  await reportActivity("active", "t1", async () => new Response("{}", { status: 500 }));
});

function fakePage() {
  const page = {
    time: 0, visible: true, tick: null, changed: null,
    now: () => page.time,
    isVisible: () => page.visible,
    every: (ms, run) => { page.tick = (early = 0) => { page.time += ms - early; run(); }; return () => { page.tick = null; }; },
    onVisibilityChange: (run) => { page.changed = run; return () => { page.changed = null; }; },
  };
  return page;
}

test("an open page reports now and every 5 minutes, a hidden one does not", () => {
  const page = fakePage();
  let sent = 0;
  const stop = startActivityReports(() => { sent += 1; }, page);
  assert.equal(sent, 1);
  const sentAt = [0];
  while (page.time < 29 * 60_000) {
    const before = sent;
    // Timers are not exact: a tick a moment early must not cost a whole round.
    page.tick(sentAt.length);
    if (sent > before) sentAt.push(page.time);
  }
  for (let i = 1; i < sentAt.length; i++) {
    const gap = sentAt[i] - sentAt[i - 1];
    assert.ok(gap >= 5 * 60_000 && gap <= 6 * 60_000, `${gap} ms between reports`);
  }
  assert.ok(sentAt.length >= 5);
  sent = 2;
  page.visible = false;
  for (let i = 0; i < 6; i++) page.tick();
  assert.equal(sent, 2);
  // Coming back after a while counts at once, switching quickly back and forth does not.
  page.visible = true;
  page.changed();
  assert.equal(sent, 3);
  page.changed();
  assert.equal(sent, 3);
  stop();
  assert.deepEqual([page.tick, page.changed], [null, null]);
});
