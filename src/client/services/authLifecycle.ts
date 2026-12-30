import type { ProfileApiError, UserProfile, UserRole } from "../types/api.ts";
import type {
  AuthChangeEvent,
  AuthTokenSession,
  IAuthService,
  LoginCredentials,
} from "./authService.ts";
import type { IProfileApi } from "./profileApi.ts";

export const FORBIDDEN_ACCOUNT_MESSAGE =
  "Tài khoản của bạn chưa được kích hoạt hoặc đã bị vô hiệu hóa. Vui lòng liên hệ Quản trị viên.";

export const SESSION_EXPIRED_MESSAGE =
  "Phiên đăng nhập đã hết hạn hoặc không hợp lệ. Vui lòng đăng nhập lại.";

export const LOGIN_SUCCESS_MESSAGE = "Đăng nhập thành công vào NOZVI Studio.";
export const LOGOUT_SUCCESS_MESSAGE = "Đã đăng xuất khỏi hệ thống.";

export interface ProfileResolutionResult {
  status: "unauthenticated" | "authenticated" | "forbidden" | "error";
  profile: UserProfile | null;
  message?: string;
}

export interface ResolveSessionProfileOptions {
  shouldSignOut?: () => boolean;
}

export interface AuthEventDeduplicationState {
  loginInFlight: boolean;
  verifiedAccessToken: string | null;
  inFlightAccessToken: string | null;
}

export interface AuthLifecycleCallbacks {
  isMounted: () => boolean;
  getSession: () => AuthTokenSession | null;
  setSession: (session: AuthTokenSession | null) => void;
  setProfile: (profile: UserProfile | null) => void;
  setIsProfileLoading: (loading: boolean) => void;
  setAuthNotice: (message: string | null) => void;
  showToast: (message: string, type?: "success" | "error" | "info") => void;
  /** Not waited for: signing in or out never depends on it. */
  reportActivity?: (event: "login" | "logout", accessToken: string) => void;
}

export function getRoleLabel(role: UserRole): string {
  return role === "admin" ? "Quản trị viên" : "Thành viên";
}

export function buildAuthorizedHeaders(
  accessToken: string | null | undefined,
  extraHeaders: Record<string, string> = {}
): Record<string, string> {
  const headers: Record<string, string> = { ...extraHeaders };
  if (accessToken) {
    headers.Authorization = `Bearer ${accessToken}`;
  }
  return headers;
}

export function isProfileApiError(err: unknown): err is ProfileApiError {
  return (
    Boolean(err) &&
    typeof err === "object" &&
    "status" in (err as Record<string, unknown>) &&
    typeof (err as ProfileApiError).status === "number"
  );
}

export function deriveIsProfileVerified(
  session: AuthTokenSession | null,
  profile: UserProfile | null
): boolean {
  return Boolean(session && profile && profile.isActive);
}

export function resolveFallbackAccessToken(
  cachedSession: AuthTokenSession | null,
  nowMs: number = Date.now()
): string | null {
  if (!cachedSession?.accessToken) {
    return null;
  }
  if (
    typeof cachedSession.expiresAt !== "number" ||
    cachedSession.expiresAt <= nowMs
  ) {
    return null;
  }
  return cachedSession.accessToken;
}

export function shouldLoadProfileOnAuthEvent(
  event: AuthChangeEvent,
  nextSession: AuthTokenSession | null,
  state: AuthEventDeduplicationState
): boolean {
  if (!nextSession?.accessToken) {
    return false;
  }
  if (
    event !== "SIGNED_IN" &&
    event !== "TOKEN_REFRESHED" &&
    event !== "USER_UPDATED"
  ) {
    return false;
  }
  if (state.loginInFlight) {
    return false;
  }
  const token = nextSession.accessToken;
  if (event === "USER_UPDATED") {
    return token !== state.inFlightAccessToken;
  }
  return (
    token !== state.verifiedAccessToken &&
    token !== state.inFlightAccessToken
  );
}

export async function resolveSessionProfile(
  session: AuthTokenSession | null,
  profileApi: IProfileApi,
  authService: IAuthService,
  options?: ResolveSessionProfileOptions
): Promise<ProfileResolutionResult> {
  if (!session || !session.accessToken) {
    return {
      status: "unauthenticated",
      profile: null,
    };
  }

  const canSignOut = () =>
    options?.shouldSignOut ? options.shouldSignOut() : true;

  try {
    const profile = await profileApi.getMe(session.accessToken);
    if (!profile.isActive) {
      if (canSignOut()) {
        await authService.signOut();
      }
      return {
        status: "forbidden",
        profile: null,
        message: FORBIDDEN_ACCOUNT_MESSAGE,
      };
    }
    return {
      status: "authenticated",
      profile,
    };
  } catch (err) {
    if (isProfileApiError(err)) {
      if (err.status === 403) {
        if (canSignOut()) {
          await authService.signOut();
        }
        return {
          status: "forbidden",
          profile: null,
          message: FORBIDDEN_ACCOUNT_MESSAGE,
        };
      }
      if (err.status === 401) {
        if (canSignOut()) {
          await authService.signOut();
        }
        return {
          status: "unauthenticated",
          profile: null,
          message: SESSION_EXPIRED_MESSAGE,
        };
      }
    }
    return {
      status: "error",
      profile: null,
      message:
        err instanceof Error
          ? err.message
          : "Không thể tải hồ sơ người dùng. Vui lòng thử lại.",
    };
  }
}

export class AuthSessionController {
  private latestProfileRequestId = 0;
  private loginInFlight = false;
  private verifiedAccessToken: string | null = null;
  private inFlightAccessToken: string | null = null;
  private authErrorInFlight = false;
  private selfSignOutRequestId: number | null = null;
  private deferredTimers = new Set<ReturnType<typeof setTimeout>>();

  private readonly authService: IAuthService;
  private readonly profileApi: IProfileApi;
  private readonly callbacks: AuthLifecycleCallbacks;
  private readonly nowProvider: () => number;

  constructor(
    authService: IAuthService,
    profileApi: IProfileApi,
    callbacks: AuthLifecycleCallbacks,
    nowProvider: () => number = () => Date.now()
  ) {
    this.authService = authService;
    this.profileApi = profileApi;
    this.callbacks = callbacks;
    this.nowProvider = nowProvider;
  }

  clearDeferredTimers(): void {
    for (const timerId of this.deferredTimers) {
      clearTimeout(timerId);
    }
    this.deferredTimers.clear();
  }

  private resetTracking(): void {
    this.latestProfileRequestId += 1;
    this.verifiedAccessToken = null;
    this.inFlightAccessToken = null;
    this.clearDeferredTimers();
  }

  async loadProfileForSession(
    targetSession: AuthTokenSession | null,
    showFailureToast = true,
    showLoadingIndicator = true
  ): Promise<UserProfile | null> {
    const requestId = ++this.latestProfileRequestId;

    if (!targetSession || !targetSession.accessToken) {
      this.verifiedAccessToken = null;
      this.inFlightAccessToken = null;
      if (this.callbacks.isMounted()) {
        this.callbacks.setProfile(null);
        this.callbacks.setIsProfileLoading(false);
      }
      return null;
    }

    const token = targetSession.accessToken;
    this.inFlightAccessToken = token;
    if (this.callbacks.isMounted() && showLoadingIndicator) {
      this.callbacks.setIsProfileLoading(true);
    }

    const guardedAuthService: IAuthService = {
      signIn: (credentials) => this.authService.signIn(credentials),
      getCurrentSession: () => this.authService.getCurrentSession(),
      getAccessToken: () => this.authService.getAccessToken(),
      onAuthStateChange: (cb) => this.authService.onAuthStateChange(cb),
      signOut: async () => {
        this.selfSignOutRequestId = requestId;
        try {
          await this.authService.signOut();
        } finally {
          if (this.selfSignOutRequestId === requestId) {
            this.selfSignOutRequestId = null;
          }
        }
      },
    };

    const result = await resolveSessionProfile(
      targetSession,
      this.profileApi,
      guardedAuthService,
      {
        shouldSignOut: () =>
          this.callbacks.isMounted() &&
          requestId === this.latestProfileRequestId,
      }
    );

    if (this.inFlightAccessToken === token) {
      this.inFlightAccessToken = null;
    }

    if (
      !this.callbacks.isMounted() ||
      requestId !== this.latestProfileRequestId
    ) {
      return null;
    }

    this.callbacks.setIsProfileLoading(false);

    if (result.status === "authenticated" && result.profile) {
      this.verifiedAccessToken = token;
      this.callbacks.setProfile(result.profile);
      this.callbacks.setAuthNotice(null);
      return result.profile;
    }

    if (result.status === "forbidden" || result.status === "unauthenticated") {
      this.verifiedAccessToken = null;
      this.callbacks.setSession(null);
      this.callbacks.setProfile(null);
      if (result.message) {
        this.callbacks.setAuthNotice(result.message);
        if (showFailureToast) {
          this.callbacks.showToast(result.message, "error");
        }
      }
      return null;
    }

    this.verifiedAccessToken = null;
    this.callbacks.setProfile(null);
    if (result.message && showFailureToast) {
      this.callbacks.showToast(result.message, "error");
    }
    return null;
  }

  async hydrateInitialSession(
    initialSession: AuthTokenSession | null
  ): Promise<UserProfile | null> {
    if (!this.callbacks.isMounted()) {
      return null;
    }
    this.callbacks.setSession(initialSession);
    if (!initialSession?.accessToken) {
      return null;
    }
    if (
      initialSession.accessToken === this.verifiedAccessToken ||
      initialSession.accessToken === this.inFlightAccessToken
    ) {
      return null;
    }
    return this.loadProfileForSession(initialSession, true, true);
  }

  handleAuthStateChange(
    event: AuthChangeEvent,
    nextSession: AuthTokenSession | null
  ): void {
    if (!this.callbacks.isMounted()) {
      return;
    }

    if (event === "SIGNED_OUT" || !nextSession) {
      if (this.selfSignOutRequestId !== this.latestProfileRequestId) {
        this.resetTracking();
      } else {
        this.verifiedAccessToken = null;
        this.inFlightAccessToken = null;
        this.clearDeferredTimers();
      }
      this.callbacks.setSession(null);
      this.callbacks.setProfile(null);
      this.callbacks.setIsProfileLoading(false);
      return;
    }

    this.callbacks.setSession(nextSession);

    if (
      !shouldLoadProfileOnAuthEvent(event, nextSession, {
        loginInFlight: this.loginInFlight,
        verifiedAccessToken: this.verifiedAccessToken,
        inFlightAccessToken: this.inFlightAccessToken,
      })
    ) {
      return;
    }

    const expectedToken = nextSession.accessToken;
    const timerId = setTimeout(() => {
      this.deferredTimers.delete(timerId);
      if (!this.callbacks.isMounted()) {
        return;
      }
      if (this.callbacks.getSession()?.accessToken !== expectedToken) {
        return;
      }
      if (
        !shouldLoadProfileOnAuthEvent(event, nextSession, {
          loginInFlight: this.loginInFlight,
          verifiedAccessToken: this.verifiedAccessToken,
          inFlightAccessToken: this.inFlightAccessToken,
        })
      ) {
        return;
      }
      const isBackgroundRefresh = event === "TOKEN_REFRESHED";
      void this.loadProfileForSession(
        nextSession,
        !isBackgroundRefresh,
        !isBackgroundRefresh
      );
    }, 0);
    this.deferredTimers.add(timerId);
  }

  async login(credentials: LoginCredentials): Promise<UserProfile | null> {
    this.callbacks.setAuthNotice(null);
    this.loginInFlight = true;
    try {
      const newSession = await this.authService.signIn(credentials);
      if (!this.callbacks.isMounted()) {
        return null;
      }
      this.callbacks.setSession(newSession);
      const loadedProfile = await this.loadProfileForSession(
        newSession,
        true,
        true
      );
      if (loadedProfile && this.callbacks.isMounted()) {
        this.callbacks.showToast(LOGIN_SUCCESS_MESSAGE, "success");
        this.callbacks.reportActivity?.("login", newSession.accessToken);
      }
      return loadedProfile;
    } finally {
      this.loginInFlight = false;
    }
  }

  async logout(): Promise<void> {
    const session = this.callbacks.getSession();
    if (session) {
      this.callbacks.reportActivity?.("logout", session.accessToken);
    }
    this.resetTracking();
    await this.authService.signOut();
    if (!this.callbacks.isMounted()) {
      return;
    }
    this.callbacks.setSession(null);
    this.callbacks.setProfile(null);
    this.callbacks.setIsProfileLoading(false);
    this.callbacks.showToast(LOGOUT_SUCCESS_MESSAGE, "info");
  }

  async getAccessToken(): Promise<string | null> {
    const freshToken = await this.authService.getAccessToken();
    if (freshToken) {
      return freshToken;
    }
    return resolveFallbackAccessToken(
      this.callbacks.getSession(),
      this.nowProvider()
    );
  }

  async handleAuthError(status: number, detail?: string): Promise<void> {
    if (status !== 401 && status !== 403) {
      return;
    }
    if (!this.callbacks.getSession() || this.authErrorInFlight) {
      return;
    }
    this.authErrorInFlight = true;
    this.resetTracking();
    try {
      await this.authService.signOut();
      if (!this.callbacks.isMounted()) {
        return;
      }
      this.callbacks.setSession(null);
      this.callbacks.setProfile(null);
      this.callbacks.setIsProfileLoading(false);
      const message =
        status === 403
          ? detail || FORBIDDEN_ACCOUNT_MESSAGE
          : detail || SESSION_EXPIRED_MESSAGE;
      this.callbacks.setAuthNotice(message);
      this.callbacks.showToast(message, "error");
    } finally {
      this.authErrorInFlight = false;
    }
  }
}
