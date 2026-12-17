import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

test("Phase 2 Auth lifecycle resolves admin and member camelCase profiles via Fake Auth boundary", async () => {
  const { createFakeAuthBoundary } = await import(
    "./fakes/fakeProfileApi.ts"
  );
  const { getRoleLabel, resolveSessionProfile } = await import(
    "../../src/client/services/authLifecycle.ts"
  );

  const boundary = createFakeAuthBoundary("admin", 10);
  const adminSession = await boundary.authService.signIn({
    email: "admin@nozvi.studio",
    password: "preview-password",
  });
  const adminResult = await resolveSessionProfile(
    adminSession,
    boundary.profileApi,
    boundary.authService
  );

  assert.equal(adminResult.status, "authenticated");
  assert.ok(adminResult.profile);
  assert.equal(adminResult.profile.role, "admin");
  assert.equal(adminResult.profile.isActive, true);
  assert.equal(typeof adminResult.profile.fullName, "string");
  assert.equal(typeof adminResult.profile.createdAt, "string");
  assert.equal(getRoleLabel(adminResult.profile.role), "Quản trị viên");

  boundary.setScenario("member");
  const memberSession = await boundary.authService.signIn({
    email: "member@nozvi.studio",
    password: "preview-password",
  });
  const memberResult = await resolveSessionProfile(
    memberSession,
    boundary.profileApi,
    boundary.authService
  );

  assert.equal(memberResult.status, "authenticated");
  assert.ok(memberResult.profile);
  assert.equal(memberResult.profile.role, "member");
  assert.equal(getRoleLabel(memberResult.profile.role), "Thành viên");
});

test("403 Forbidden from getMe triggers fail-closed signOut and Vietnamese alert message", async () => {
  const { createFakeAuthBoundary } = await import(
    "./fakes/fakeProfileApi.ts"
  );
  const { FORBIDDEN_ACCOUNT_MESSAGE, resolveSessionProfile } = await import(
    "../../src/client/services/authLifecycle.ts"
  );

  const boundary = createFakeAuthBoundary("inactive_403", 10);
  const session = await boundary.authService.signIn({
    email: "member@nozvi.studio",
    password: "preview-password",
  });
  assert.ok(await boundary.authService.getCurrentSession());

  const res = await resolveSessionProfile(
    session,
    boundary.profileApi,
    boundary.authService
  );

  assert.equal(res.status, "forbidden");
  assert.equal(res.profile, null);
  assert.equal(res.message, FORBIDDEN_ACCOUNT_MESSAGE);
  assert.equal(await boundary.authService.getCurrentSession(), null);
});

test("onAuthStateChange handles TOKEN_REFRESHED and SIGNED_OUT and research requests attach Bearer header", async () => {
  const { createFakeAuthBoundary } = await import(
    "./fakes/fakeProfileApi.ts"
  );
  const { buildAuthorizedHeaders } = await import(
    "../../src/client/services/authLifecycle.ts"
  );

  const boundary = createFakeAuthBoundary("member", 10);
  const events = [];
  const unsubscribe = boundary.authService.onAuthStateChange((event, session) => {
    events.push({ event, token: session?.accessToken ?? null });
  });

  boundary.authService.emit("TOKEN_REFRESHED", {
    userId: "user-1",
    email: "member@nozvi.studio",
    accessToken: "refreshed-jwt-token-xyz",
  });
  assert.equal(await boundary.authService.getAccessToken(), "refreshed-jwt-token-xyz");

  const headers = buildAuthorizedHeaders(await boundary.authService.getAccessToken(), {
    "Content-Type": "application/json",
  });
  assert.equal(headers.Authorization, "Bearer refreshed-jwt-token-xyz");
  assert.equal(headers["Content-Type"], "application/json");

  boundary.authService.emit("SIGNED_OUT", null);
  assert.equal(await boundary.authService.getCurrentSession(), null);
  assert.equal(await boundary.authService.getAccessToken(), null);
  assert.deepEqual(
    events.map((e) => e.event),
    ["TOKEN_REFRESHED", "SIGNED_OUT"]
  );
  unsubscribe();

  const workspaceSrc = fs.readFileSync(
    path.resolve("src/client/features/research/components/ChannelResearchWorkspace.tsx"),
    "utf-8"
  );
  assert.match(workspaceSrc, /buildAuthorizedHeaders/);
  assert.match(workspaceSrc, /getAccessToken/);
  assert.match(workspaceSrc, /\/api\/v1\/research\/scan/);
  assert.match(workspaceSrc, /\/api\/v1\/research\/transcript\//);
});

test("resolveSessionProfile respects shouldSignOut guard on 401, 403, and inactive profile", async () => {
  const { resolveSessionProfile } = await import(
    "../../src/client/services/authLifecycle.ts"
  );
  const { ProfileHttpError } = await import(
    "../../src/client/services/profileApi.ts"
  );

  const session = {
    userId: "user-1",
    email: "member@nozvi.studio",
    accessToken: "stale-jwt-token",
    expiresAt: Date.now() + 60_000,
  };

  let signOutCount = 0;
  const authStub = {
    signIn: async () => session,
    signOut: async () => {
      signOutCount += 1;
    },
    getCurrentSession: async () => session,
    getAccessToken: async () => session.accessToken,
    onAuthStateChange: () => () => {},
  };

  const api401 = {
    getMe: async () => {
      throw new ProfileHttpError(401, "Expired");
    },
  };
  const res401Suppressed = await resolveSessionProfile(session, api401, authStub, {
    shouldSignOut: () => false,
  });
  assert.equal(res401Suppressed.status, "unauthenticated");
  assert.equal(signOutCount, 0);

  const api403 = {
    getMe: async () => {
      throw new ProfileHttpError(403, "Inactive");
    },
  };
  const res403Suppressed = await resolveSessionProfile(session, api403, authStub, {
    shouldSignOut: () => false,
  });
  assert.equal(res403Suppressed.status, "forbidden");
  assert.equal(signOutCount, 0);

  const apiInactive = {
    getMe: async () => ({
      id: "user-1",
      email: "member@nozvi.studio",
      fullName: "Inactive User",
      role: "member",
      isActive: false,
      createdAt: "2026-11-22T09:00:00Z",
    }),
  };
  const resInactiveSuppressed = await resolveSessionProfile(
    session,
    apiInactive,
    authStub,
    { shouldSignOut: () => false }
  );
  assert.equal(resInactiveSuppressed.status, "forbidden");
  assert.equal(signOutCount, 0);

  const res401Allowed = await resolveSessionProfile(session, api401, authStub, {
    shouldSignOut: () => true,
  });
  assert.equal(res401Allowed.status, "unauthenticated");
  assert.equal(signOutCount, 1);
});
