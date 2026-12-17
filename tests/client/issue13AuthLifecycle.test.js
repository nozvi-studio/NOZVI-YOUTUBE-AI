import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

// The TransVoiceUploadContext module is split into the provider file plus the
// hooks in contexts/transVoiceUpload/; source assertions cover all of them.
function readTransVoiceUploadContextSource() {
  const mainFile = path.resolve("src/client/contexts/TransVoiceUploadContext.tsx");
  const partsDir = path.resolve("src/client/contexts/transVoiceUpload");
  const partFiles = fs
    .readdirSync(partsDir)
    .filter((name) => name.endsWith(".ts") || name.endsWith(".tsx"))
    .sort()
    .map((name) => path.join(partsDir, name));
  return [mainFile, ...partFiles]
    .map((file) => fs.readFileSync(file, "utf-8"))
    .join("\n");
}

function createDeferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function createControllerHarness({
  authService,
  profileApi,
  nowMs = 1_760_000_000_000,
}) {
  let mounted = true;
  let session = null;
  let profile = null;
  let isProfileLoading = false;
  let authNotice = null;
  const toasts = [];
  const authNotices = [];

  return import("../../src/client/services/authLifecycle.ts").then(
    ({ AuthSessionController }) => {
      const controller = new AuthSessionController(
        authService,
        profileApi,
        {
          isMounted: () => mounted,
          getSession: () => session,
          setSession: (next) => {
            session = next;
          },
          setProfile: (next) => {
            profile = next;
          },
          setIsProfileLoading: (loading) => {
            isProfileLoading = loading;
          },
          setAuthNotice: (msg) => {
            authNotice = msg;
            authNotices.push(msg);
          },
          showToast: (message, type = "info") => {
            toasts.push({ message, type });
          },
        },
        () => nowMs
      );

      const unsubscribe = authService.onAuthStateChange((event, nextSession) => {
        controller.handleAuthStateChange(event, nextSession);
      });

      return {
        controller,
        getState: () => ({
          mounted,
          session,
          profile,
          isProfileLoading,
          authNotice,
          toasts,
          authNotices,
        }),
        setSessionDirect: (next) => {
          session = next;
        },
        unmount: () => {
          mounted = false;
          controller.clearDeferredTimers();
          unsubscribe();
        },
      };
    }
  );
}

test("Issue #13: login() with synchronous SIGNED_IN invokes /api/v1/auth/me exactly once and shows success toast", async () => {
  const { createFakeAuthBoundary } = await import("./fakes/fakeProfileApi.ts");
  const { LOGIN_SUCCESS_MESSAGE, deriveIsProfileVerified } = await import(
    "../../src/client/services/authLifecycle.ts"
  );

  const boundary = createFakeAuthBoundary("member", 10);
  let getMeCalls = 0;
  const wrappedProfileApi = {
    getMe: async (token) => {
      getMeCalls += 1;
      return boundary.profileApi.getMe(token);
    },
  };

  const harness = await createControllerHarness({
    authService: boundary.authService,
    profileApi: wrappedProfileApi,
  });

  const loaded = await harness.controller.login({
    email: "member@nozvi.studio",
    password: "preview-password",
  });

  // Allow any deferred macrotasks to flush
  await new Promise((resolve) => setTimeout(resolve, 20));

  assert.ok(loaded);
  assert.equal(getMeCalls, 1);

  const state = harness.getState();
  assert.equal(deriveIsProfileVerified(state.session, state.profile), true);
  assert.equal(state.toasts.length, 1);
  assert.equal(state.toasts[0].message, LOGIN_SUCCESS_MESSAGE);
  assert.equal(state.toasts[0].type, "success");

  // Duplicate SIGNED_IN or TOKEN_REFRESHED for already verified token is skipped
  boundary.authService.emit("SIGNED_IN", state.session);
  boundary.authService.emit("TOKEN_REFRESHED", state.session);
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.equal(getMeCalls, 1);

  harness.unmount();
});

test("Issue #13: stale 401 resolving after newer 200 OK never triggers signOut or clears active session", async () => {
  const { FAKE_PROFILES } = await import("./fakes/fakeProfileApi.ts");
  const { ProfileHttpError } = await import(
    "../../src/client/services/profileApi.ts"
  );
  const { deriveIsProfileVerified } = await import(
    "../../src/client/services/authLifecycle.ts"
  );

  const nowMs = 1_760_000_000_000;
  const staleSession = {
    userId: FAKE_PROFILES.member.id,
    email: FAKE_PROFILES.member.email,
    accessToken: "token-stale-1",
    expiresAt: nowMs + 3600_000,
  };
  const freshSession = {
    userId: FAKE_PROFILES.member.id,
    email: FAKE_PROFILES.member.email,
    accessToken: "token-fresh-2",
    expiresAt: nowMs + 3600_000,
  };

  let signOutCalls = 0;
  const listeners = new Set();
  const authStub = {
    signIn: async () => freshSession,
    signOut: async () => {
      signOutCalls += 1;
    },
    getCurrentSession: async () => freshSession,
    getAccessToken: async () => freshSession.accessToken,
    onAuthStateChange: (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
  };

  const staleDeferred = createDeferred();
  const freshDeferred = createDeferred();
  const profileApi = {
    getMe: async (token) => {
      if (token === "token-stale-1") {
        return staleDeferred.promise;
      }
      return freshDeferred.promise;
    },
  };

  const harness = await createControllerHarness({
    authService: authStub,
    profileApi,
    nowMs,
  });

  harness.setSessionDirect(staleSession);
  const req1 = harness.controller.loadProfileForSession(staleSession, true, true);

  harness.setSessionDirect(freshSession);
  const req2 = harness.controller.loadProfileForSession(freshSession, true, true);

  // Newer request succeeds first
  freshDeferred.resolve({ ...FAKE_PROFILES.member });
  const profile2 = await req2;
  assert.ok(profile2);

  // Older request fails 401 AFTER newer request already succeeded
  staleDeferred.reject(
    new ProfileHttpError(401, "Phiên đăng nhập không hợp lệ hoặc đã hết hạn.")
  );
  const profile1 = await req1;
  assert.equal(profile1, null);

  assert.equal(signOutCalls, 0);
  const state = harness.getState();
  assert.equal(state.session?.accessToken, "token-fresh-2");
  assert.equal(state.profile?.email, FAKE_PROFILES.member.email);
  assert.equal(deriveIsProfileVerified(state.session, state.profile), true);
  assert.equal(state.authNotice, null);
  assert.equal(state.toasts.length, 0);

  harness.unmount();
});

test("Issue #13: 403 Forbidden during login signs out and surfaces Vietnamese alert banner", async () => {
  const { createFakeAuthBoundary } = await import("./fakes/fakeProfileApi.ts");
  const { FORBIDDEN_ACCOUNT_MESSAGE, deriveIsProfileVerified } = await import(
    "../../src/client/services/authLifecycle.ts"
  );

  const boundary = createFakeAuthBoundary("inactive_403", 10);
  const harness = await createControllerHarness({
    authService: boundary.authService,
    profileApi: boundary.profileApi,
  });

  const loaded = await harness.controller.login({
    email: "inactive@nozvi.studio",
    password: "preview-password",
  });

  assert.equal(loaded, null);
  const state = harness.getState();
  assert.equal(state.session, null);
  assert.equal(state.profile, null);
  assert.equal(deriveIsProfileVerified(state.session, state.profile), false);
  assert.equal(state.authNotice, FORBIDDEN_ACCOUNT_MESSAGE);
  assert.equal(state.toasts.length, 1);
  assert.equal(state.toasts[0].message, FORBIDDEN_ACCOUNT_MESSAGE);
  assert.equal(state.toasts[0].type, "error");

  harness.unmount();
});

test("Issue #13: onAuthStateChange defers profile load out of SDK callback to avoid signOut deadlock", async () => {
  const { FAKE_PROFILES } = await import("./fakes/fakeProfileApi.ts");

  const listeners = new Set();
  const authStub = {
    signIn: async () => {
      throw new Error("unused");
    },
    signOut: async () => {},
    getCurrentSession: async () => null,
    getAccessToken: async () => null,
    onAuthStateChange: (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
  };

  let getMeCalls = 0;
  const profileApi = {
    getMe: async () => {
      getMeCalls += 1;
      return { ...FAKE_PROFILES.admin };
    },
  };

  const harness = await createControllerHarness({
    authService: authStub,
    profileApi,
  });

  const refreshed = {
    userId: FAKE_PROFILES.admin.id,
    email: FAKE_PROFILES.admin.email,
    accessToken: "external-refreshed-token",
    expiresAt: Date.now() + 3600_000,
  };
  for (const cb of listeners) {
    cb("TOKEN_REFRESHED", refreshed);
  }

  // Must not invoke getMe synchronously inside onAuthStateChange callback
  assert.equal(getMeCalls, 0);

  await new Promise((resolve) => setTimeout(resolve, 25));
  assert.equal(getMeCalls, 1);
  assert.equal(harness.getState().profile?.email, FAKE_PROFILES.admin.email);

  harness.unmount();
});

test("Issue #13: getAccessToken never falls back to expired or undated cached session", async () => {
  const { resolveFallbackAccessToken } = await import(
    "../../src/client/services/authLifecycle.ts"
  );

  const nowMs = 1_760_000_000_000;
  assert.equal(
    resolveFallbackAccessToken(
      {
        userId: "u1",
        email: "m@nozvi.studio",
        accessToken: "expired-tok",
        expiresAt: nowMs - 1,
      },
      nowMs
    ),
    null
  );
  assert.equal(
    resolveFallbackAccessToken(
      {
        userId: "u1",
        email: "m@nozvi.studio",
        accessToken: "undated-tok",
      },
      nowMs
    ),
    null
  );
  assert.equal(
    resolveFallbackAccessToken(
      {
        userId: "u1",
        email: "m@nozvi.studio",
        accessToken: "valid-tok",
        expiresAt: nowMs + 60_000,
      },
      nowMs
    ),
    "valid-tok"
  );

  const authStub = {
    signIn: async () => {
      throw new Error("unused");
    },
    signOut: async () => {},
    getCurrentSession: async () => null,
    getAccessToken: async () => null,
    onAuthStateChange: () => () => {},
  };
  const harness = await createControllerHarness({
    authService: authStub,
    profileApi: { getMe: async () => { throw new Error("unused"); } },
    nowMs,
  });

  harness.setSessionDirect({
    userId: "u1",
    email: "m@nozvi.studio",
    accessToken: "expired-cached-token",
    expiresAt: nowMs - 10_000,
  });
  assert.equal(await harness.controller.getAccessToken(), null);

  harness.setSessionDirect({
    userId: "u1",
    email: "m@nozvi.studio",
    accessToken: "valid-cached-token",
    expiresAt: nowMs + 120_000,
  });
  assert.equal(await harness.controller.getAccessToken(), "valid-cached-token");

  harness.unmount();
});

test("Issue #13: handleAuthError deduplicates concurrent 401 bursts to a single signOut and toast", async () => {
  const { SESSION_EXPIRED_MESSAGE } = await import(
    "../../src/client/services/authLifecycle.ts"
  );

  let signOutCount = 0;
  const signOutDeferred = createDeferred();
  const authStub = {
    signIn: async () => {
      throw new Error("unused");
    },
    signOut: async () => {
      signOutCount += 1;
      await signOutDeferred.promise;
    },
    getCurrentSession: async () => null,
    getAccessToken: async () => null,
    onAuthStateChange: () => () => {},
  };

  const harness = await createControllerHarness({
    authService: authStub,
    profileApi: { getMe: async () => { throw new Error("unused"); } },
  });

  harness.setSessionDirect({
    userId: "u1",
    email: "m@nozvi.studio",
    accessToken: "active-token",
    expiresAt: Date.now() + 60_000,
  });

  const p1 = harness.controller.handleAuthError(401);
  const p2 = harness.controller.handleAuthError(401);
  const p3 = harness.controller.handleAuthError(401);

  signOutDeferred.resolve(undefined);
  await Promise.all([p1, p2, p3]);

  // A 4th call right after signOut completes is also ignored because session is null
  await harness.controller.handleAuthError(401);

  assert.equal(signOutCount, 1);
  const state = harness.getState();
  assert.equal(state.session, null);
  assert.equal(state.authNotice, SESSION_EXPIRED_MESSAGE);
  assert.equal(state.toasts.length, 1);

  harness.unmount();
});

test("Issue #13: TransVoiceUploadContext gates Drive/TransVoice sync and SSE on isProfileVerified", () => {
  const src = readTransVoiceUploadContextSource();
  assert.match(src, /isProfileVerified/);
  assert.doesNotMatch(src, /\bisAuthenticated\b/);
});
