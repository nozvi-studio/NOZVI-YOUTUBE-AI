import React from "react";
import { useAuth } from "../../../contexts/AuthContext.tsx";
import { authService } from "../../../services/authService.ts";

export function LoginView() {
  const { login, authNotice, clearAuthNotice } = useAuth();
  const [email, setEmail] = React.useState(() => authService.getSavedRememberEmail());
  const [password, setPassword] = React.useState("");
  const [rememberMe, setRememberMe] = React.useState(
    () => Boolean(authService.getSavedRememberEmail())
  );
  const [showPassword, setShowPassword] = React.useState(false);
  const [isSubmitting, setIsSubmitting] = React.useState(false);
  const [errorMessage, setErrorMessage] = React.useState("");

  const displayedError = errorMessage || authNotice || "";

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage("");
    clearAuthNotice();

    if (!email.trim() || !password) {
      setErrorMessage("Vui lòng điền đầy đủ email và mật khẩu.");
      return;
    }

    setIsSubmitting(true);
    try {
      await login({
        email: email.trim(),
        password,
        rememberMe,
      });
    } catch (err) {
      setErrorMessage(
        err instanceof Error
          ? err.message
          : "Đăng nhập thất bại. Vui lòng kiểm tra lại thông tin."
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen flex flex-col justify-center items-center px-4 py-8 bg-canvas text-primary">
      <div className="w-full max-w-md bg-surface border border-subtle shadow-card rounded-2xl p-6 sm:p-8 space-y-6">
        <div className="text-center space-y-2">
          <div className="inline-flex items-center justify-center w-12 h-12 rounded-xl bg-indigo-50 border border-indigo-200 text-accent font-bold text-xl font-serif">
            N
          </div>
          <h1 className="text-2xl sm:text-3xl font-extrabold text-primary font-serif tracking-tight">
            NOZVI Studio
          </h1>
        </div>

        {displayedError && (
          <div
            role="alert"
            className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs sm:text-sm font-medium animate-in fade-in"
          >
            {displayedError}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-1.5">
            <label
              htmlFor="auth-email"
              className="block text-xs font-semibold text-secondary uppercase tracking-wider"
            >
              Địa chỉ Email
            </label>
            <input
              id="auth-email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@example.com"
              required
              autoComplete="email"
              disabled={isSubmitting}
              className="w-full px-3.5 py-2.5 rounded-lg border border-subtle bg-canvas text-primary text-sm focus:outline-none focus:ring-2 focus:ring-accent focus:border-transparent transition-all disabled:opacity-50"
            />
          </div>

          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <label
                htmlFor="auth-password"
                className="block text-xs font-semibold text-secondary uppercase tracking-wider"
              >
                Mật khẩu
              </label>
            </div>
            <div className="relative">
              <input
                id="auth-password"
                type={showPassword ? "text" : "password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Nhập mật khẩu của bạn"
                required
                autoComplete="current-password"
                disabled={isSubmitting}
                className="w-full px-3.5 py-2.5 pr-20 rounded-lg border border-subtle bg-canvas text-primary text-sm focus:outline-none focus:ring-2 focus:ring-accent focus:border-transparent transition-all disabled:opacity-50"
              />
              <button
                type="button"
                onClick={() => setShowPassword((prev) => !prev)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-xs font-semibold text-muted hover:text-primary px-2 py-1 rounded transition-colors"
              >
                {showPassword ? "Ẩn" : "Hiện"}
              </button>
            </div>
          </div>

          <div className="flex items-center pt-1">
            <label className="flex items-center gap-2 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={rememberMe}
                onChange={(e) => setRememberMe(e.target.checked)}
                disabled={isSubmitting}
                className="w-4 h-4 rounded border-subtle text-accent focus:ring-accent focus:ring-offset-0 transition-colors"
              />
              <span className="text-xs sm:text-sm text-secondary font-medium">
                Ghi nhớ đăng nhập
              </span>
            </label>
          </div>

          <button
            type="submit"
            disabled={isSubmitting}
            className="w-full mt-2 py-2.5 px-4 rounded-lg bg-accent hover:bg-accent-hover text-white text-sm font-semibold shadow-sm transition-all focus:outline-none focus:ring-2 focus:ring-accent focus:ring-offset-2 disabled:opacity-60 flex items-center justify-center gap-2"
          >
            {isSubmitting ? (
              <>
                <span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                <span>Đang xử lý đăng nhập...</span>
              </>
            ) : (
              "Đăng nhập hệ thống"
            )}
          </button>
        </form>
      </div>
    </div>
  );
}
