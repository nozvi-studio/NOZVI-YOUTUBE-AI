import type { DriveConnectionStatus } from "../../types/transvoice.ts";
import { BTN_DANGER, BTN_PRIMARY, BTN_SECONDARY } from "../ui/uiTokens.ts";

interface DriveConnectionBarProps {
  driveStatus: DriveConnectionStatus;
  isLoading: boolean;
  onConnect: () => void;
  onDisconnect: () => void;
}

export function DriveConnectionBar({
  driveStatus,
  isLoading,
  onConnect,
  onDisconnect,
}: DriveConnectionBarProps) {
  const isRevoked = driveStatus.status === "revoked";
  const isConnected = driveStatus.connected && !isRevoked;

  return (
    <section
      aria-label="Kết nối Google Drive"
      className={`rounded-2xl border px-4 py-2.5 flex flex-wrap items-center justify-between gap-3 transition-colors ${
        isRevoked
          ? "bg-amber-50 border-amber-200"
          : "bg-surface border-subtle shadow-xs"
      }`}
    >
      <div className="flex items-center gap-3 min-w-0">
        <div
          className={`w-8 h-8 rounded-lg flex items-center justify-center shrink-0 ${
            isConnected
              ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
              : isRevoked
              ? "bg-amber-100 text-amber-800 border border-amber-300"
              : "bg-accent/10 text-accent"
          }`}
        >
          <svg
            aria-hidden="true"
            className="w-4 h-4"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d="M12 10l-6 10l-3 -5l6 -10z" />
            <path d="M9 15h12l-3 5h-12" />
            <path d="M15 15l-6 -10h6l6 10z" />
          </svg>
        </div>

        <div className="min-w-0">
          {isConnected ? (
            <div className="flex items-center gap-2 flex-wrap">
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-emerald-700">
                <span className="w-2 h-2 rounded-full bg-emerald-500" />
                Đã kết nối Google Drive
              </span>
              <span className="text-xs font-mono text-primary truncate">
                {driveStatus.googleEmail}
              </span>
            </div>
          ) : isRevoked ? (
            <p className="text-xs font-semibold text-amber-900">
              Kết nối Google Drive đã hết hạn hoặc bị thu hồi
            </p>
          ) : (
            <p className="text-xs font-semibold text-primary">
              Chưa kết nối Google Drive
            </p>
          )}
        </div>
      </div>

      <div className="flex items-center gap-2 shrink-0">
        {isConnected ? (
          <>
            <button
              key="switch-drive-account"
              type="button"
              disabled={isLoading}
              onClick={onConnect}
              className={BTN_SECONDARY}
            >
              Đổi tài khoản
            </button>
            <button
              key="disconnect-drive-account"
              type="button"
              disabled={isLoading}
              onClick={onDisconnect}
              className={BTN_DANGER}
            >
              Ngắt kết nối
            </button>
          </>
        ) : (
          <button
            key="connect-drive-account"
            type="button"
            disabled={isLoading}
            onClick={onConnect}
            className={BTN_PRIMARY}
          >
            {isRevoked ? "Kết nối lại Google Drive" : "Kết nối Google Drive"}
          </button>
        )}
      </div>
    </section>
  );
}
