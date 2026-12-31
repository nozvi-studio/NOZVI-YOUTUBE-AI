import { AsrSettingsField } from "./AsrSettingsField.tsx";
import {
  HARDWARE_MODE_META,
  HardwareSettingsField,
  type HardwareMode,
  type HardwareSettingsData,
} from "./HardwareSettingsField.tsx";
import { MachineSettings } from "./MachineSettings.tsx";
import { StorageCleanerSection } from "./StorageCleanerSection.tsx";
import { TtsProviderPicker } from "../../../components/TtsProviderPicker.tsx";
import { useTtsProviderChoice } from "../../../utils/useTtsProviderChoice.ts";
import React from "react";
import { useAuth } from "../../../contexts/AuthContext.tsx";
import {
  useTransVoiceActions,
  useTransVoiceState,
} from "../../../contexts/TransVoiceUploadContext.tsx";
import { getRoleLabel } from "../../../services/authLifecycle.ts";
import { requestAuthorizedJson } from "../../../services/httpClient.ts";
import { listMarkets } from "../../../services/marketApi.ts";
import { fetchRenderCapabilities } from "../../../services/renderApi.ts";
import { describeSep3Status } from "../../../utils/sep3Status.ts";
import { useTheme, type ThemeMode } from "../../../utils/theme.ts";
import type { Market } from "../../../types/market.ts";
import type {
  RenderCapabilitiesResponse,
  RenderSubtitleConfig,
} from "../../../types/render.ts";
import {
  consumePendingSettingsSection,
  getVideoSpeedOptions,
  loadSavedSubtitleConfig,
  saveSubtitleConfig,
} from "../../../utils/renderConfigStorage.ts";
import {
  MONITORING_INTERVAL_OPTIONS,
  getDefaultMarketId,
  getMonitoringIntervalMs,
  setDefaultMarketId,
  setMonitoringIntervalMs,
} from "../../../utils/userSettings.ts";
import { UserAvatar } from "../../../components/ui/UserAvatar.tsx";
import { DriveConnectionBar } from "../../../components/common/DriveConnectionBar.tsx";
import { RenderConfigPanel } from "./RenderConfigPanel.tsx";
import {
  BADGE_AMBER,
  BADGE_EMERALD,
  BADGE_NEUTRAL,
  BADGE_ROSE,
} from "../../../components/ui/uiTokens.ts";

type SettingsSectionId =
  | "account"
  | "drive"
  | "asr"
  | "tts"
  | "render"
  | "hardware"
  | "machine"
  | "preferences"
  | "storage";

function ChevronIcon({ open }: { open: boolean }) {
  return (
    <svg
      className={`w-4 h-4 text-muted shrink-0 transition-transform duration-150 ${
        open ? "rotate-180 text-primary" : ""
      }`}
      viewBox="0 0 20 20"
      fill="none"
      aria-hidden="true"
    >
      <path
        d="M5 7.5L10 12.5L15 7.5"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

const THEME_OPTIONS: Array<{ value: ThemeMode; label: string }> = [
  { value: "dark", label: "Tối" },
  { value: "light", label: "Sáng" },
];

export function SettingsWorkspace() {
  const [themeMode, setThemeMode] = useTheme();
  const {
    session,
    profile,
    getAccessToken,
    setActiveWorkspace,
    setActivePipelineStep,
    openLogoutModal,
    showToast,
  } = useAuth();

  const { driveStatus, isDriveLoading } = useTransVoiceState();
  const { connectDrive, disconnectDrive } = useTransVoiceActions();

  const [openSectionId, setOpenSectionId] =
    React.useState<SettingsSectionId | null>(() => {
      const pending = consumePendingSettingsSection();
      if (
        pending === "account" ||
        pending === "drive" ||
        pending === "asr" ||
        pending === "tts" ||
        pending === "render" ||
        pending === "hardware" ||
        pending === "machine" ||
        pending === "preferences" ||
        pending === "storage"
      ) {
        return pending;
      }
      return null;
    });
  const ttsProvider = useTtsProviderChoice(openSectionId === "tts");
  const [renderConfig, setRenderConfig] = React.useState<RenderSubtitleConfig>(
    loadSavedSubtitleConfig
  );
  const [renderCapabilities, setRenderCapabilities] =
    React.useState<RenderCapabilitiesResponse | null>(null);
  const [monitoringInterval, setMonitoringInterval] = React.useState<number>(
    getMonitoringIntervalMs
  );
  const [defaultMarketId, setDefaultMarketIdState] = React.useState<string>(
    () => getDefaultMarketId() || ""
  );
  const [activeMarkets, setActiveMarkets] = React.useState<Market[]>([]);
  const [isLoadingMarkets, setIsLoadingMarkets] = React.useState(true);
  const [hardwareMode, setHardwareMode] = React.useState<HardwareMode>("balanced");

  React.useEffect(() => {
    let cancelled = false;
    async function loadSettingsSummary() {
      const token = await getAccessToken();
      if (!token) {
        if (!cancelled) setIsLoadingMarkets(false);
        return;
      }
      try {
        const [items, hwData] = await Promise.all([
          listMarkets(token, { isActive: true }).catch(() => []),
          requestAuthorizedJson<HardwareSettingsData>(
            "/api/v1/auth/me/hardware",
            token
          ).catch(() => null),
        ]);
        if (!cancelled) {
          setActiveMarkets(items);
          if (hwData?.mode) setHardwareMode(hwData.mode);
        }
      } finally {
        if (!cancelled) setIsLoadingMarkets(false);
      }
    }
    void loadSettingsSummary();
    return () => {
      cancelled = true;
    };
  }, [getAccessToken]);

  React.useEffect(() => {
    if (openSectionId !== "render" || renderCapabilities) return;
    let active = true;
    void (async () => {
      try {
        const token = await getAccessToken();
        if (!token) return;
        const caps = await fetchRenderCapabilities(token);
        if (active) setRenderCapabilities(caps);
      } catch {
        // Advisory probe
      }
    })();
    return () => {
      active = false;
    };
  }, [openSectionId, renderCapabilities, getAccessToken]);

  const handleUpdateRenderConfig = React.useCallback(
    (patch: Partial<RenderSubtitleConfig>) => {
      setRenderConfig((prev) => {
        const next = { ...prev, ...patch };
        saveSubtitleConfig(next);
        return next;
      });
    },
    []
  );

  const renderFontStatus = React.useMemo(() => {
    if (!renderCapabilities) return null;
    const coverage = renderCapabilities.fontCoverage ?? [];
    const installedItems = coverage.filter((item) => item.installed);
    const missingItems = coverage.filter((item) => !item.installed);
    const selectableFamilies = Array.from(
      new Set(
        [
          ...installedItems.map((item) => item.family),
          ...(renderCapabilities.bundledFonts ?? []),
        ].filter(Boolean)
      )
    ).sort((a, b) => a.localeCompare(b));
    return {
      total: coverage.length,
      installed: installedItems.length,
      missing: missingItems,
      selectableFamilies,
    };
  }, [renderCapabilities]);

  const renderSep3Status = React.useMemo(() => {
    if (!renderCapabilities) return null;
    const { state, selectable, badgeLabel } =
      describeSep3Status(renderCapabilities);
    const badgeClass =
      state === "not_installed"
        ? BADGE_NEUTRAL
        : state === "not_running"
          ? BADGE_ROSE
          : state === "ready_gpu"
            ? BADGE_EMERALD
            : BADGE_AMBER;
    // The settings page shows no warning text, only the badge.
    return { selectable, badgeLabel, badgeClass, warning: "" };
  }, [renderCapabilities]);

  const renderInpaintStatus = React.useMemo(() => {
    if (!renderCapabilities) return null;
    if (!renderCapabilities.inpaintConfigured) {
      return {
        selectable: false,
        badgeLabel: "Chưa cấu hình",
        badgeClass: BADGE_NEUTRAL,
        warning: "",
      };
    }
    if (!renderCapabilities.inpaintAvailable) {
      return {
        selectable: false,
        badgeLabel: "Chưa chạy",
        badgeClass: BADGE_ROSE,
        warning: "",
      };
    }
    if (!renderCapabilities.inpaintGpuReady) {
      return {
        selectable: true,
        badgeLabel: "Thiếu VRAM",
        badgeClass: BADGE_AMBER,
        warning: "",
      };
    }
    return {
      selectable: true,
      badgeLabel: "Sẵn sàng (GPU)",
      badgeClass: BADGE_EMERALD,
      warning: "",
    };
  }, [renderCapabilities]);

  const handleMonitoringIntervalChange = (nextMs: number) => {
    setMonitoringInterval(nextMs);
    setMonitoringIntervalMs(nextMs);
    showToast(
      `Đã cập nhật chu kỳ làm mới bảng giám sát thành ${nextMs / 1000} giây.`,
      "success"
    );
  };

  const handleDefaultMarketChange = (nextId: string) => {
    setDefaultMarketIdState(nextId);
    setDefaultMarketId(nextId || null);
    showToast("Đã lưu thị trường mặc định cho bước Dịch thuật và TTS.", "success");
  };

  const toggleSection = (id: SettingsSectionId) => {
    setOpenSectionId((prev) => (prev === id ? null : id));
  };

  const roleBadgeClass =
    profile?.role === "admin"
      ? "bg-indigo-50 text-indigo-700 border-indigo-200"
      : "bg-emerald-50 text-emerald-700 border-emerald-200";

  return (
    <div className="flex-1 flex flex-col bg-canvas text-primary px-4 sm:px-5 py-4 space-y-4 w-full">
      {/* Header */}
      <header className="border-b border-subtle pb-3">
        <h2 className="text-lg sm:text-xl font-bold font-display text-primary tracking-tight">
          Cài đặt
        </h2>
      </header>

      <div className="bg-surface border border-subtle rounded-2xl divide-y divide-subtle overflow-hidden shadow-card">
        {/* 1. Account */}
        <div>
          <button
            type="button"
            onClick={() => toggleSection("account")}
            aria-expanded={openSectionId === "account"}
            className="w-full px-5 py-4 flex items-center justify-between gap-4 text-left hover:bg-canvas/60 transition-colors"
          >
            <div className="min-w-0 space-y-0.5">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-sm font-bold text-primary">
                  Thông tin tài khoản
                </span>
                {profile && (
                  <span
                    className={`inline-flex items-center px-2 py-0.5 rounded-md border text-[11px] font-semibold ${roleBadgeClass}`}
                  >
                    {getRoleLabel(profile.role)}
                  </span>
                )}
              </div>
              <p className="text-xs text-secondary truncate">
                {profile?.fullName || session?.email || "Người dùng"}
                {profile?.email && profile?.fullName ? ` · ${profile.email}` : ""}
              </p>
            </div>
            <ChevronIcon open={openSectionId === "account"} />
          </button>
          {openSectionId === "account" && (
            <div className="px-5 py-4 bg-canvas/50 border-t border-subtle flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div className="flex items-center gap-4 min-w-0">
                <UserAvatar
                  fullName={profile?.fullName}
                  email={profile?.email || session?.email}
                  seed={profile?.email || profile?.id || session?.email}
                  size="lg"
                />
                <div className="min-w-0 space-y-1">
                  <p className="text-sm sm:text-base font-bold text-primary truncate">
                    {profile?.fullName || session?.email || "Người dùng"}
                  </p>
                  <p className="text-xs text-secondary truncate">
                    {profile?.email || session?.email || ""}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={openLogoutModal}
                className="px-3.5 py-2 rounded-lg border border-subtle bg-surface text-xs font-semibold text-rose-600 hover:bg-rose-50 transition-colors self-start sm:self-auto"
              >
                Đăng xuất
              </button>
            </div>
          )}
        </div>

        {/* 2. Google Drive Integration */}
        <div>
          <button
            type="button"
            onClick={() => toggleSection("drive")}
            aria-expanded={openSectionId === "drive"}
            className="w-full px-5 py-4 flex items-center justify-between gap-4 text-left hover:bg-canvas/60 transition-colors"
          >
            <div className="min-w-0 space-y-0.5">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-sm font-bold text-primary">
                  Kết nối nguồn video
                </span>
                <span
                  className={`inline-flex items-center px-2 py-0.5 rounded-md border text-[11px] font-semibold ${
                    driveStatus.connected
                      ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                      : "bg-canvas text-secondary border-subtle"
                  }`}
                >
                  {driveStatus.connected ? "Đã kết nối" : "Chưa kết nối"}
                </span>
              </div>
              {driveStatus.connected && driveStatus.googleEmail && (
                <p className="text-xs text-secondary truncate">
                  {driveStatus.googleEmail}
                </p>
              )}
            </div>
            <ChevronIcon open={openSectionId === "drive"} />
          </button>
          {openSectionId === "drive" && (
            <div className="px-5 py-4 bg-canvas/50 border-t border-subtle">
              <DriveConnectionBar
                driveStatus={driveStatus}
                isLoading={isDriveLoading}
                onConnect={() => void connectDrive()}
                onDisconnect={() => void disconnectDrive()}
              />
            </div>
          )}
        </div>

        {/* 3. ASR Settings */}
        <div>
          <button
            type="button"
            onClick={() => toggleSection("asr")}
            aria-expanded={openSectionId === "asr"}
            className="w-full px-5 py-4 flex items-center justify-between gap-4 text-left hover:bg-canvas/60 transition-colors"
          >
            <div className="min-w-0">
              <span className="text-sm font-bold text-primary block">
                Nhận dạng giọng nói
              </span>
            </div>
            <ChevronIcon open={openSectionId === "asr"} />
          </button>
          {openSectionId === "asr" && (
            <div className="px-5 py-4 bg-canvas/50 border-t border-subtle">
              <AsrSettingsField key={profile?.id} />
            </div>
          )}
        </div>

        {/* Voice provider */}
        <div>
          <button
            type="button"
            onClick={() => toggleSection("tts")}
            aria-expanded={openSectionId === "tts"}
            className="w-full px-5 py-4 flex items-center justify-between gap-4 text-left hover:bg-canvas/60 transition-colors"
          >
            <span className="text-sm font-bold text-primary">Giọng đọc</span>
            <ChevronIcon open={openSectionId === "tts"} />
          </button>
          {openSectionId === "tts" && (
            <div className="px-5 py-4 bg-canvas/50 border-t border-subtle">
              <TtsProviderPicker
                choice={ttsProvider.choice}
                loadFailed={ttsProvider.loadFailed}
                onRetry={() => void ttsProvider.reload()}
                onSaved={ttsProvider.setChoice}
              />
            </div>
          )}
        </div>

        {/* 4. Hardware Limit Mode */}
        <div>
          <button
            type="button"
            onClick={() => toggleSection("hardware")}
            aria-expanded={openSectionId === "hardware"}
            className="w-full px-5 py-4 flex items-center justify-between gap-4 text-left hover:bg-canvas/60 transition-colors"
          >
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-sm font-bold text-primary">
                  Giới hạn phần cứng
                </span>
                <span
                  className={`inline-flex items-center px-2 py-0.5 rounded-md border text-[11px] font-semibold ${HARDWARE_MODE_META[hardwareMode].badgeClass}`}
                >
                  {HARDWARE_MODE_META[hardwareMode].label}
                </span>
              </div>
            </div>
            <ChevronIcon open={openSectionId === "hardware"} />
          </button>
          {openSectionId === "hardware" && (
            <div className="px-5 py-4 bg-canvas/50 border-t border-subtle">
              <HardwareSettingsField
                key={`hw-${profile?.id}`}
                onModeLoaded={setHardwareMode}
              />
            </div>
          )}
        </div>

        {/* 5. Machine Benchmark */}
        <div>
          <button
            type="button"
            onClick={() => toggleSection("machine")}
            aria-expanded={openSectionId === "machine"}
            className="w-full px-5 py-4 flex items-center justify-between gap-4 text-left hover:bg-canvas/60 transition-colors"
          >
            <div className="min-w-0">
              <span className="text-sm font-bold text-primary block">
                Kiểm tra máy của tôi
              </span>
            </div>
            <ChevronIcon open={openSectionId === "machine"} />
          </button>
          {openSectionId === "machine" && (
            <div className="px-5 py-4 bg-canvas/50 border-t border-subtle">
              <MachineSettings key={`machine-${profile?.id}`} />
            </div>
          )}
        </div>

        {/* Cấu hình xuất video (Render) */}
        <div>
          <button
            type="button"
            onClick={() => toggleSection("render")}
            aria-expanded={openSectionId === "render"}
            className="w-full px-5 py-4 flex items-center justify-between gap-4 text-left hover:bg-canvas/60 transition-colors"
          >
            <div className="min-w-0">
              <span className="text-sm font-bold text-primary block">
                Cấu hình xuất video (Render)
              </span>
            </div>
            <ChevronIcon open={openSectionId === "render"} />
          </button>
          {openSectionId === "render" && (
            <div className="px-5 py-4 bg-canvas/50 border-t border-subtle space-y-4">
              <RenderConfigPanel
                embedded
                subtitleConfig={renderConfig}
                onUpdateConfig={handleUpdateRenderConfig}
                capabilities={renderCapabilities}
                sep3Status={renderSep3Status}
                inpaintStatus={renderInpaintStatus}
                fontStatus={renderFontStatus}
                videoSpeedOptions={getVideoSpeedOptions(
                  renderConfig.videoSpeed ?? 1.0
                )}
              />
              <div className="flex items-center justify-end pt-2 border-t border-subtle/60">
                <button
                  type="button"
                  onClick={() => {
                    setActivePipelineStep(4);
                    setActiveWorkspace("transvoice");
                  }}
                  className="px-3.5 py-1.5 rounded-xl bg-accent hover:bg-accent-hover text-white text-xs font-semibold transition-colors cursor-pointer"
                >
                  Quay lại Bước 4 (Xuất video)
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Quản lý dung lượng & Môi trường chạy (Admin only) */}
        {profile?.role === "admin" && (
          <div>
            <button
              type="button"
              onClick={() => toggleSection("storage")}
              aria-expanded={openSectionId === "storage"}
              className="w-full px-5 py-4 flex items-center justify-between gap-4 text-left hover:bg-canvas/60 transition-colors"
            >
              <div className="min-w-0">
                <span className="text-sm font-bold text-primary block">
                  Quản lý dung lượng &amp; Môi trường chạy
                </span>
              </div>
              <ChevronIcon open={openSectionId === "storage"} />
            </button>
            {openSectionId === "storage" && (
              <div className="px-5 py-4 bg-canvas/50 border-t border-subtle">
                <StorageCleanerSection
                  getAccessToken={getAccessToken}
                  showToast={showToast}
                />
              </div>
            )}
          </div>
        )}

        {/* Tùy chọn vận hành (luôn ở cuối cùng) */}
        <div>
          <button
            type="button"
            onClick={() => toggleSection("preferences")}
            aria-expanded={openSectionId === "preferences"}
            className="w-full px-5 py-4 flex items-center justify-between gap-4 text-left hover:bg-canvas/60 transition-colors"
          >
            <div className="min-w-0">
              <span className="text-sm font-bold text-primary block">
                Tùy chọn vận hành
              </span>
            </div>
            <ChevronIcon open={openSectionId === "preferences"} />
          </button>
          {openSectionId === "preferences" && (
            <div className="px-5 py-4 bg-canvas/50 border-t border-subtle space-y-4">
              <div className="space-y-1.5">
                <span id="settings-theme-label" className="block text-xs font-semibold text-primary">
                  Giao diện
                </span>
                <div
                  role="radiogroup"
                  aria-labelledby="settings-theme-label"
                  className="inline-flex rounded-xl border border-subtle bg-surface p-0.5"
                >
                  {THEME_OPTIONS.map((opt) => {
                    const selected = themeMode === opt.value;
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        role="radio"
                        aria-checked={selected}
                        onClick={() => setThemeMode(opt.value)}
                        className={`px-4 py-1.5 rounded-lg text-xs font-semibold transition-colors focus:outline-none focus:ring-2 focus:ring-accent ${
                          selected ? "bg-accent text-white" : "text-secondary hover:text-primary"
                        }`}
                      >
                        {opt.label}
                      </button>
                    );
                  })}
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="space-y-1.5">
                  <label
                    htmlFor="settings-monitoring-interval"
                    className="block text-xs font-semibold text-primary"
                  >
                    Chu kỳ làm mới bảng Giám sát hệ thống
                  </label>
                  <select
                    id="settings-monitoring-interval"
                    value={monitoringInterval}
                    onChange={(e) =>
                      handleMonitoringIntervalChange(Number(e.target.value))
                    }
                    className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs sm:text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent"
                  >
                    {MONITORING_INTERVAL_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <label
                      htmlFor="settings-default-market"
                      className="block text-xs font-semibold text-primary"
                    >
                      Thị trường mặc định (Dịch thuật &amp; TTS)
                    </label>
                    <button
                      type="button"
                      onClick={() => setActiveWorkspace("markets")}
                      className="text-[11px] font-semibold text-accent hover:underline"
                    >
                      Quản lý thị trường
                    </button>
                  </div>
                  <select
                    id="settings-default-market"
                    disabled={isLoadingMarkets}
                    value={defaultMarketId}
                    onChange={(e) => handleDefaultMarketChange(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl bg-surface border border-subtle text-xs sm:text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent disabled:opacity-60"
                  >
                    <option value="">
                      {isLoadingMarkets
                        ? "Đang tải thị trường..."
                        : activeMarkets.length === 0
                          ? "Chưa có thị trường đang bật"
                          : "Tự động chọn thị trường đầu tiên"}
                    </option>
                    {activeMarkets.filter((market) => market.canUse).map((market) => (
                      <option key={market.id} value={market.id}>
                        [{market.code}] {market.name} — {market.targetLanguage}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
