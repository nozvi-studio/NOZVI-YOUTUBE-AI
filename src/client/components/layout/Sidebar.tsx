import { useAuth, type WorkspaceView } from "../../contexts/AuthContext.tsx";
import { getRoleLabel } from "../../services/authLifecycle.ts";
import { UserAvatar } from "../ui/UserAvatar.tsx";

export function Sidebar() {
  const {
    session,
    profile,
    isProfileLoading,
    activeWorkspace,
    setActiveWorkspace,
    openLogoutModal,
  } = useAuth();

  const navGroups: Array<{
    heading: string;
    headingId: string;
    items: Array<{
      id: WorkspaceView;
      title: string;
    }>;
  }> = [
    {
      heading: "Không gian làm việc",
      headingId: "sidebar-group-workspaces",
      items: [
        {
          id: "transvoice",
          title: "TransVoice Pipeline",
        },
        {
          id: "srt-translate",
          title: "Dịch SRT",
        },
        {
          id: "research",
          title: "Kênh & Script Velocity",
        },
      ],
    },
    {
      heading: "Cấu hình & Giám sát",
      headingId: "sidebar-group-ops",
      items: [
        {
          id: "markets",
          title: "Thị trường",
        },
        {
          id: "logs",
          title: "Nhật ký",
        },
        {
          id: "settings",
          title: "Cài đặt",
        },
      ],
    },
  ];

  const roleBadgeClass =
    profile?.role === "admin"
      ? "bg-indigo-50 text-indigo-700 border-indigo-200"
      : "bg-emerald-50 text-emerald-700 border-emerald-200";

  return (
    <aside
      aria-label="Thanh điều hướng ứng dụng"
      className="w-64 flex-shrink-0 bg-surface border-r border-subtle flex flex-col h-screen sticky top-0 select-none z-30"
    >
      {/* Brand Header */}
      <div className="p-4 sm:p-5 border-b border-subtle flex items-center gap-3">
        <div className="w-9 h-9 rounded-xl bg-accent text-white flex items-center justify-center font-serif font-black text-lg shadow-sm">
          N
        </div>
        <h1 className="font-serif font-extrabold text-base tracking-tight text-primary leading-tight">
          NOZVI Studio
        </h1>
      </div>

      {/* Navigation Menus */}
      <nav className="flex-1 p-3 space-y-4 overflow-y-auto" aria-label="Điều hướng chính">
        {navGroups.map((group) => (
          <div key={group.headingId} className="space-y-1.5">
            <h2
              id={group.headingId}
              className="px-3 py-1.5 text-[10px] font-bold uppercase tracking-wider text-muted"
            >
              {group.heading}
            </h2>
            <ul aria-labelledby={group.headingId} className="space-y-1">
              {group.items.map((item) => {
                const isActive = activeWorkspace === item.id;
                return (
                  <li key={item.id}>
                    <button
                      type="button"
                      aria-current={isActive ? "page" : undefined}
                      onClick={() => setActiveWorkspace(item.id)}
                      className={`w-full text-left px-3 py-2.5 rounded-xl transition-all flex items-center relative ${
                        isActive
                          ? "bg-accent/10 text-accent font-semibold shadow-xs"
                          : "text-secondary hover:text-primary hover:bg-canvas"
                      }`}
                    >
                      <span className="text-xs sm:text-sm font-semibold truncate">
                        {item.title}
                      </span>
                      {isActive && (
                        <span className="absolute left-0 top-2 bottom-2 w-1 bg-accent rounded-r-full" />
                      )}
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>

      {/* User Section & Logout */}
      <div className="p-3 border-t border-subtle bg-canvas/50">
        <div className="p-3 rounded-xl border border-subtle bg-surface space-y-3">
          {isProfileLoading ? (
            <div
              className="flex items-center gap-3 animate-pulse"
              aria-label="Đang tải thông tin người dùng"
            >
              <div className="w-9 h-9 rounded-full bg-elevated flex-shrink-0" />
              <div className="min-w-0 flex-1 space-y-1.5">
                <div className="h-3 bg-elevated rounded w-3/4" />
                <div className="h-2.5 bg-elevated rounded w-full" />
              </div>
            </div>
          ) : (
            <div className="space-y-2">
              <div className="flex items-center gap-3">
                <UserAvatar
                  fullName={profile?.fullName}
                  email={profile?.email || session?.email}
                  seed={profile?.email || profile?.id || session?.email}
                  size="md"
                />
                <div className="min-w-0 flex-1">
                  <p className="text-xs font-semibold text-primary truncate">
                    {profile?.fullName || session?.email || "Người dùng"}
                  </p>
                  <p className="text-[11px] text-muted truncate">
                    {profile?.email || session?.email || ""}
                  </p>
                </div>
              </div>
              {profile && (
                <div className="flex items-center">
                  <span
                    className={`inline-flex items-center px-2 py-0.5 rounded-md border text-[10px] font-semibold ${roleBadgeClass}`}
                  >
                    {getRoleLabel(profile.role)}
                  </span>
                </div>
              )}
            </div>
          )}

          <button
            type="button"
            onClick={openLogoutModal}
            className="w-full py-1.5 px-3 rounded-lg border border-subtle text-xs font-semibold text-rose-600 hover:text-rose-700 hover:bg-rose-50 transition-colors text-center"
          >
            Đăng xuất
          </button>
        </div>
      </div>
    </aside>
  );
}
