import type { Session, SupabaseClient } from "@supabase/supabase-js";
import { supabase } from "../lib/supabaseClient.ts";

export interface AuthClientLike {
  auth: Pick<
    SupabaseClient["auth"],
    | "signInWithPassword"
    | "signOut"
    | "getSession"
    | "refreshSession"
    | "onAuthStateChange"
  >;
}

export interface LoginCredentials {
  email: string;
  password: string;
  rememberMe?: boolean;
}

export interface AuthTokenSession {
  userId: string;
  email: string;
  accessToken: string;
  expiresAt?: number;
}

export type AuthChangeEvent =
  | "INITIAL_SESSION"
  | "SIGNED_IN"
  | "SIGNED_OUT"
  | "TOKEN_REFRESHED"
  | "USER_UPDATED";

export interface IAuthService {
  signIn(credentials: LoginCredentials): Promise<AuthTokenSession>;
  signOut(): Promise<void>;
  getCurrentSession(): Promise<AuthTokenSession | null>;
  getAccessToken(): Promise<string | null>;
  onAuthStateChange(
    callback: (event: AuthChangeEvent, session: AuthTokenSession | null) => void
  ): () => void;
}

const STORAGE_KEY_REMEMBER = "nozvi_auth_remember";

function mapSupabaseError(errorMsg: string): string {
  const lower = (errorMsg || "").toLowerCase();
  if (lower.includes("invalid login credentials") || lower.includes("invalid_credentials")) {
    return "Email hoặc mật khẩu không chính xác. Vui lòng kiểm tra lại.";
  }
  if (lower.includes("email not confirmed")) {
    return "Tài khoản chưa được kích hoạt qua email.";
  }
  if (lower.includes("too many requests")) {
    return "Bạn đã thao tác quá nhiều lần. Vui lòng đợi trong giây lát.";
  }
  if (lower.includes("network") || lower.includes("fetch")) {
    return "Không thể kết nối đến máy chủ xác thực. Vui lòng kiểm tra kết nối mạng.";
  }
  return errorMsg || "Đã xảy ra lỗi trong quá trình xác thực.";
}

function mapSupabaseSession(session: Session | null): AuthTokenSession | null {
  if (!session || !session.user || !session.access_token) {
    return null;
  }
  return {
    userId: session.user.id,
    email: session.user.email || "",
    accessToken: session.access_token,
    expiresAt: session.expires_at ? session.expires_at * 1000 : undefined,
  };
}

function mapAuthEvent(event: string): AuthChangeEvent | null {
  if (
    event === "INITIAL_SESSION" ||
    event === "SIGNED_IN" ||
    event === "SIGNED_OUT" ||
    event === "TOKEN_REFRESHED" ||
    event === "USER_UPDATED"
  ) {
    return event;
  }
  return null;
}

export class SupabaseAuthService implements IAuthService {
  private readonly clientOverride?: AuthClientLike | null;
  private readonly nowProvider: () => number;

  constructor(
    clientOverride?: AuthClientLike | null,
    nowProvider: () => number = () => Date.now()
  ) {
    this.clientOverride = clientOverride;
    this.nowProvider = nowProvider;
  }

  private getClient(): AuthClientLike | null {
    return this.clientOverride !== undefined ? this.clientOverride : supabase;
  }

  async signIn(credentials: LoginCredentials): Promise<AuthTokenSession> {
    const normalizedEmail = (credentials.email || "").trim().toLowerCase();
    const password = credentials.password || "";

    if (!normalizedEmail || !password) {
      throw new Error("Vui lòng nhập đầy đủ email và mật khẩu.");
    }

    if (!normalizedEmail.includes("@")) {
      throw new Error("Định dạng email không hợp lệ.");
    }

    const activeClient = this.getClient();
    if (!activeClient) {
      throw new Error(
        "Dịch vụ đăng nhập hiện chưa sẵn sàng. Vui lòng liên hệ Quản trị viên."
      );
    }

    const { data, error } = await activeClient.auth.signInWithPassword({
      email: normalizedEmail,
      password,
    });

    if (error) {
      throw new Error(mapSupabaseError(error.message));
    }

    const mapped = mapSupabaseSession(data.session);
    if (!mapped) {
      throw new Error("Không nhận được phiên đăng nhập hợp lệ từ máy chủ xác thực.");
    }

    this.saveRememberEmail(normalizedEmail, credentials.rememberMe);
    return mapped;
  }

  private saveRememberEmail(email: string, rememberMe?: boolean): void {
    try {
      if (typeof localStorage === "undefined") return;
      if (rememberMe) {
        localStorage.setItem(STORAGE_KEY_REMEMBER, email);
      } else {
        localStorage.removeItem(STORAGE_KEY_REMEMBER);
      }
    } catch {
      // ignore storage errors
    }
  }

  async signOut(): Promise<void> {
    const activeClient = this.getClient();
    if (activeClient) {
      try {
        await activeClient.auth.signOut();
      } catch {
        // ignore network error during sign out
      }
    }
  }

  async getCurrentSession(): Promise<AuthTokenSession | null> {
    const activeClient = this.getClient();
    if (!activeClient) {
      return null;
    }
    try {
      const { data } = await activeClient.auth.getSession();
      let session = data.session;
      const nowMs = this.nowProvider();
      const expiresAtMs = session?.expires_at ? session.expires_at * 1000 : null;
      if (session && expiresAtMs !== null && expiresAtMs - nowMs <= 60_000) {
        const { data: refreshed, error } = await activeClient.auth.refreshSession();
        if (!error && refreshed.session) {
          session = refreshed.session;
        } else if (expiresAtMs <= this.nowProvider()) {
          return null;
        }
      }
      return mapSupabaseSession(session);
    } catch {
      return null;
    }
  }

  async getAccessToken(): Promise<string | null> {
    const session = await this.getCurrentSession();
    return session?.accessToken ?? null;
  }

  onAuthStateChange(
    callback: (event: AuthChangeEvent, session: AuthTokenSession | null) => void
  ): () => void {
    const activeClient = this.getClient();
    if (!activeClient) {
      return () => {};
    }
    const {
      data: { subscription },
    } = activeClient.auth.onAuthStateChange((event, session) => {
      const mappedEvent = mapAuthEvent(event);
      if (mappedEvent) {
        callback(mappedEvent, mapSupabaseSession(session));
      }
    });
    return () => {
      subscription.unsubscribe();
    };
  }

  getSavedRememberEmail(): string {
    try {
      if (typeof localStorage === "undefined") return "";
      return localStorage.getItem(STORAGE_KEY_REMEMBER) || "";
    } catch {
      return "";
    }
  }
}

export const authService = new SupabaseAuthService();
