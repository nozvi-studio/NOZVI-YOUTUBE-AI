import type { UserProfile } from "../../../src/client/types/api.ts";
import type {
  AuthChangeEvent,
  AuthTokenSession,
  IAuthService,
  LoginCredentials,
} from "../../../src/client/services/authService.ts";
import {
  ProfileHttpError,
  type IProfileApi,
} from "../../../src/client/services/profileApi.ts";

export type FakeAuthScenario = "admin" | "member" | "inactive_403" | "loading";

export const FAKE_PROFILES: Record<"admin" | "member", UserProfile> = {
  admin: {
    id: "00000000-0000-4000-8000-000000000001",
    email: "admin@nozvi.studio",
    fullName: "Nguyễn Minh Anh",
    role: "admin",
    isActive: true,
    createdAt: "2026-11-22T09:00:00Z",
  },
  member: {
    id: "00000000-0000-4000-8000-000000000002",
    email: "member@nozvi.studio",
    fullName: "Trần Quốc Bảo",
    role: "member",
    isActive: true,
    createdAt: "2026-11-22T09:05:00Z",
  },
};

const SCENARIO_BY_EMAIL: Record<string, FakeAuthScenario> = {
  "admin@nozvi.studio": "admin",
  "member@nozvi.studio": "member",
  "loading@nozvi.studio": "loading",
  "inactive@nozvi.studio": "inactive_403",
};

export class FakeAuthService implements IAuthService {
  private currentSession: AuthTokenSession | null = null;
  private listeners = new Set<
    (event: AuthChangeEvent, session: AuthTokenSession | null) => void
  >();
  private scenario: FakeAuthScenario;

  constructor(initialScenario: FakeAuthScenario = "admin") {
    this.scenario = initialScenario;
  }

  setScenario(scenario: FakeAuthScenario): void {
    this.scenario = scenario;
  }

  async signIn(credentials: LoginCredentials): Promise<AuthTokenSession> {
    const email = (credentials.email || "").trim().toLowerCase();
    const password = credentials.password || "";

    if (!email || !password) {
      throw new Error("Vui lòng nhập đầy đủ email và mật khẩu.");
    }
    if (!email.includes("@")) {
      throw new Error("Định dạng email không hợp lệ.");
    }

    const activeScenario = SCENARIO_BY_EMAIL[email];
    if (!activeScenario) {
      throw new Error("Email không tồn tại trong bộ dữ liệu kiểm thử.");
    }
    const profile =
      activeScenario === "member" || activeScenario === "loading"
        ? FAKE_PROFILES.member
        : FAKE_PROFILES.admin;

    const session: AuthTokenSession = {
      userId: profile.id,
      email:
        activeScenario === "admin" || activeScenario === "member"
          ? profile.email
          : email,
      accessToken: `test-fake-token-${activeScenario}-${Date.now()}`,
      expiresAt: Date.now() + 3600 * 1000,
    };

    this.currentSession = session;
    this.emit("SIGNED_IN", session);
    return session;
  }

  async signOut(): Promise<void> {
    this.currentSession = null;
    this.emit("SIGNED_OUT", null);
  }

  async getCurrentSession(): Promise<AuthTokenSession | null> {
    return this.currentSession;
  }

  async getAccessToken(): Promise<string | null> {
    return this.currentSession?.accessToken ?? null;
  }

  onAuthStateChange(
    callback: (event: AuthChangeEvent, session: AuthTokenSession | null) => void
  ): () => void {
    this.listeners.add(callback);
    return () => {
      this.listeners.delete(callback);
    };
  }

  emit(event: AuthChangeEvent, session: AuthTokenSession | null): void {
    this.currentSession = session;
    for (const listener of this.listeners) {
      listener(event, session);
    }
  }
}

export class FakeProfileApi implements IProfileApi {
  private scenario: FakeAuthScenario;
  private loadingDelayMs: number;

  constructor(initialScenario: FakeAuthScenario = "admin", loadingDelayMs = 1200) {
    this.scenario = initialScenario;
    this.loadingDelayMs = loadingDelayMs;
  }

  setScenario(scenario: FakeAuthScenario): void {
    this.scenario = scenario;
  }

  async getMe(accessToken: string): Promise<UserProfile> {
    if (!accessToken) {
      throw new ProfileHttpError(
        401,
        "Phiên đăng nhập không hợp lệ hoặc đã hết hạn."
      );
    }

    if (
      this.scenario === "loading" ||
      accessToken.includes("test-fake-token-loading-")
    ) {
      await new Promise((resolve) => setTimeout(resolve, this.loadingDelayMs));
      return { ...FAKE_PROFILES.member };
    }

    if (
      this.scenario === "inactive_403" ||
      accessToken.includes("test-fake-token-inactive_403-")
    ) {
      throw new ProfileHttpError(
        403,
        "Tài khoản chưa được kích hoạt hoặc đã bị vô hiệu hóa."
      );
    }

    if (
      this.scenario === "member" ||
      accessToken.includes("test-fake-token-member-")
    ) {
      return { ...FAKE_PROFILES.member };
    }

    return { ...FAKE_PROFILES.admin };
  }
}

export function createFakeAuthBoundary(
  initialScenario: FakeAuthScenario = "admin",
  loadingDelayMs = 1200
) {
  const fakeAuthService = new FakeAuthService(initialScenario);
  const fakeProfileApi = new FakeProfileApi(initialScenario, loadingDelayMs);

  const setScenario = (scenario: FakeAuthScenario) => {
    fakeAuthService.setScenario(scenario);
    fakeProfileApi.setScenario(scenario);
  };

  return {
    authService: fakeAuthService,
    profileApi: fakeProfileApi,
    setScenario,
  };
}
