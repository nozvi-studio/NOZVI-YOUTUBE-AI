import test from "node:test";
import assert from "node:assert/strict";

test("SupabaseAuthService implements Phase 2 IAuthService contract without mock fallbacks", async () => {
  const { authService } = await import("../../src/client/services/authService.ts");

  assert.equal(typeof authService.signIn, "function");
  assert.equal(typeof authService.signOut, "function");
  assert.equal(typeof authService.getCurrentSession, "function");
  assert.equal(typeof authService.getAccessToken, "function");
  assert.equal(typeof authService.onAuthStateChange, "function");

  assert.equal("verifyToken" in authService, false);

  await assert.rejects(
    async () => {
      await authService.signIn({ email: "", password: "" });
    },
    { message: "Vui lòng nhập đầy đủ email và mật khẩu." }
  );

  await assert.rejects(
    async () => {
      await authService.signIn({ email: "invalid-email", password: "secret" });
    },
    { message: "Định dạng email không hợp lệ." }
  );

  const unsubscribe = authService.onAuthStateChange(() => {});
  assert.equal(typeof unsubscribe, "function");
  unsubscribe();
});

test("SupabaseAuthService.getCurrentSession returns null instead of expired session when refresh fails", async () => {
  const { SupabaseAuthService } = await import(
    "../../src/client/services/authService.ts"
  );

  const fixedNowMs = 1_760_000_000_000;
  const expiredSec = Math.floor((fixedNowMs - 5_000) / 1000);
  const soonExpiringSec = Math.floor((fixedNowMs + 30_000) / 1000);
  const freshSec = Math.floor((fixedNowMs + 3_600_000) / 1000);

  const makeClient = ({ session, refreshResult }) => ({
    auth: {
      signInWithPassword: async () => ({ data: { session: null }, error: null }),
      signOut: async () => ({ error: null }),
      getSession: async () => ({ data: { session }, error: null }),
      refreshSession: async () => refreshResult,
      onAuthStateChange: () => ({
        data: { subscription: { unsubscribe() {} } },
      }),
    },
  });

  const expiredSession = {
    access_token: "expired-access-token",
    expires_at: expiredSec,
    user: { id: "user-1", email: "member@nozvi.studio" },
  };

  // 1. Expired session + refresh error -> returns null
  const serviceRefreshErr = new SupabaseAuthService(
    makeClient({
      session: expiredSession,
      refreshResult: { data: { session: null }, error: new Error("refresh_failed") },
    }),
    () => fixedNowMs
  );
  assert.equal(await serviceRefreshErr.getCurrentSession(), null);
  assert.equal(await serviceRefreshErr.getAccessToken(), null);

  // 2. Expired session + null refreshed session -> returns null
  const serviceRefreshEmpty = new SupabaseAuthService(
    makeClient({
      session: expiredSession,
      refreshResult: { data: { session: null }, error: null },
    }),
    () => fixedNowMs
  );
  assert.equal(await serviceRefreshEmpty.getCurrentSession(), null);

  // 3. Still-valid session within 60s window + transient refresh error -> keeps valid token
  const soonSession = {
    access_token: "soon-expiring-but-valid-token",
    expires_at: soonExpiringSec,
    user: { id: "user-1", email: "member@nozvi.studio" },
  };
  const serviceTransientErr = new SupabaseAuthService(
    makeClient({
      session: soonSession,
      refreshResult: { data: { session: null }, error: new Error("network_timeout") },
    }),
    () => fixedNowMs
  );
  const fallbackValid = await serviceTransientErr.getCurrentSession();
  assert.ok(fallbackValid);
  assert.equal(fallbackValid.accessToken, "soon-expiring-but-valid-token");

  // 4. Refresh succeeds -> returns refreshed session
  const refreshedSession = {
    access_token: "fresh-refreshed-token",
    expires_at: freshSec,
    user: { id: "user-1", email: "member@nozvi.studio" },
  };
  const serviceRefreshOk = new SupabaseAuthService(
    makeClient({
      session: expiredSession,
      refreshResult: { data: { session: refreshedSession }, error: null },
    }),
    () => fixedNowMs
  );
  const fresh = await serviceRefreshOk.getCurrentSession();
  assert.ok(fresh);
  assert.equal(fresh.accessToken, "fresh-refreshed-token");
});
