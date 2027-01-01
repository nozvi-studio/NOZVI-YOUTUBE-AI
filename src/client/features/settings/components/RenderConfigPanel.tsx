import { useState } from "react";
import type {
  AspectFit,
  AspectPreset,
  InpaintFallbackMode,
  RenderCapabilitiesResponse,
  RenderSubtitleConfig,
  SeparationMode,
  SubtitleMaskMode,
} from "../../../types/render.ts";
import {
  ASPECT_OPTIONS,
  formatAspectShort,
} from "../../../utils/renderAspectOptions.ts";
import { BADGE_AMBER, BADGE_EMERALD, TOOLBAR_CONTROL } from "../../../components/ui/uiTokens.ts";

interface StatusDescriptor {
  selectable: boolean;
  badgeLabel: string;
  badgeClass: string;
  warning: string;
}

interface FontStatusDescriptor {
  total: number;
  installed: number;
  missing: Array<{ family: string; languages: string[] }>;
  selectableFamilies: string[];
}

interface RenderConfigPanelProps {
  subtitleConfig: RenderSubtitleConfig;
  onUpdateConfig: (patch: Partial<RenderSubtitleConfig>) => void;
  capabilities: RenderCapabilitiesResponse | null;
  sep3Status: StatusDescriptor | null;
  inpaintStatus: StatusDescriptor | null;
  fontStatus: FontStatusDescriptor | null;
  videoSpeedOptions: number[];
  embedded?: boolean;
}

function formatMaskShort(mode: SubtitleMaskMode): string {
  if (mode === "inpaint") return "Xóa AI";
  if (mode === "box") return "Dải đen";
  if (mode === "blur") return "Làm mờ";
  return "Tắt";
}

export function RenderConfigPanel({
  subtitleConfig,
  onUpdateConfig,
  capabilities,
  sep3Status,
  inpaintStatus,
  fontStatus,
  videoSpeedOptions,
  embedded = false,
}: RenderConfigPanelProps) {
  const [isOpen, setIsOpen] = useState(true);
  const [lastActiveMaskMode, setLastActiveMaskMode] = useState<
    Exclude<SubtitleMaskMode, "none">
  >(() =>
    subtitleConfig.maskMode !== "none" ? subtitleConfig.maskMode : "blur"
  );

  const isHardsubEnabled = subtitleConfig.maskMode !== "none";
  const activeMaskType: Exclude<SubtitleMaskMode, "none"> =
    subtitleConfig.maskMode !== "none"
      ? subtitleConfig.maskMode
      : lastActiveMaskMode;
  const is3Stem =
    (subtitleConfig.separationMode ?? "fast_2stem") === "cinematic_3stem";
  const musicPct = Math.round((subtitleConfig.musicGain ?? 0.75) * 100);
  const duckOn = typeof subtitleConfig.musicDuckGain === "number";
  // The lowered level can never be above the normal music level.
  const duckMaxPct = Math.min(100, musicPct);
  const duckPct = Math.min(
    duckMaxPct,
    Math.round((subtitleConfig.musicDuckGain ?? 0.3) * 100)
  );
  const aspectPreset = subtitleConfig.aspectPreset ?? "original";
  const speed = subtitleConfig.videoSpeed ?? 1.0;

  const summaryText = [
    is3Stem ? "Âm thanh: 3 lớp" : "Âm thanh: 2 lớp",
    `Khung: ${formatAspectShort(aspectPreset)}`,
    `Tốc độ: ${speed.toFixed(2)}x`,
    subtitleConfig.enabled
      ? `Phụ đề: Bật (${formatMaskShort(subtitleConfig.maskMode)})`
      : "Phụ đề: Tắt",
  ].join(" · ");

  return (
    <div className={embedded ? "" : "border-b border-subtle bg-canvas/40"}>
      {/* Collapsible Header Bar */}
      {!embedded && (
        <div className="px-5 py-2.5 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2 min-w-0">
            <span className="text-xs font-bold text-primary">
              Cấu hình xuất video
            </span>
            {!isOpen && (
              <span className="text-[11px] text-secondary truncate">
                {summaryText}
              </span>
            )}
          </div>
          <button
            type="button"
            onClick={() => setIsOpen((prev) => !prev)}
            className="px-2.5 py-1 rounded-lg border border-subtle bg-surface hover:bg-canvas text-[11px] font-semibold text-secondary hover:text-primary transition-colors cursor-pointer"
          >
            {isOpen ? "Thu gọn cấu hình" : "Mở cấu hình"}
          </button>
        </div>
      )}

      {(embedded || isOpen) && (
        <div
          className={
            embedded
              ? "space-y-4 text-xs"
              : "px-5 pb-4 pt-1 space-y-4 text-xs border-t border-subtle/60"
          }
        >
          {/* Group 1: Audio */}
          <div className="space-y-3 pt-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-xs font-bold text-primary">Âm thanh</h4>
              <div className="flex flex-wrap items-center gap-2.5">
                <label className="inline-flex items-center gap-1.5 text-secondary">
                  <span>Tách nền</span>
                  <select
                    aria-label="Chế độ tách âm thanh nền"
                    value={subtitleConfig.separationMode ?? "fast_2stem"}
                    onChange={(e) =>
                      onUpdateConfig({
                        separationMode: e.target.value as SeparationMode,
                      })
                    }
                    className={TOOLBAR_CONTROL}
                  >
                    <option value="fast_2stem">
                      Nhanh 2 lớp (Thoại + Nhạc nền)
                    </option>
                    <option
                      value="cinematic_3stem"
                      disabled={sep3Status ? !sep3Status.selectable : false}
                    >
                      Chuyên sâu 3 lớp (Thoại + Nhạc + Hiệu ứng)
                    </option>
                  </select>
                </label>

                {sep3Status && (
                  <span
                    className={sep3Status.badgeClass}
                    title="Trạng thái bộ tách âm thanh 3 lớp"
                  >
                    3 lớp: {sep3Status.badgeLabel}
                  </span>
                )}

                {/* Always shown: a video can choose 3 lớp on its own in step 4, and this
                    setting then applies to it even when Settings uses 2 lớp. */}
                {(
                  <label
                    className="inline-flex items-center gap-1.5 text-secondary cursor-pointer select-none"
                    title={
                      capabilities?.sep3DeepClean === false
                        ? "Máy chủ tách 3 lớp chưa cài bộ lọc sạch sâu"
                        : "Lọc sâu tiếng thoại sót và khử nhiễu nền khi video tách 3 lớp"
                    }
                  >
                    <input
                      type="checkbox"
                      checked={Boolean(subtitleConfig.deepClean)}
                      disabled={capabilities?.sep3DeepClean === false}
                      onChange={(e) =>
                        onUpdateConfig({ deepClean: e.target.checked })
                      }
                      className="w-3.5 h-3.5 rounded border-subtle accent-indigo-600"
                    />
                    <span>Lọc sạch sâu (khi tách 3 lớp)</span>
                  </label>
                )}
              </div>
            </div>

            <div
              className={`grid grid-cols-1 sm:grid-cols-2 ${
                is3Stem ? "lg:grid-cols-3" : "lg:grid-cols-4"
              } gap-4`}
            >
              {/* Slider 1: Music / BG */}
              <div className="p-3 rounded-xl bg-surface border border-subtle space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-primary">
                    Nhạc nền phim gốc
                  </span>
                  <span className="font-mono font-bold text-primary tabular-nums">
                    {Math.round((subtitleConfig.musicGain ?? 0.75) * 100)}%
                  </span>
                </div>
                <input
                  type="range"
                  aria-label="Âm lượng nhạc nền"
                  min={0}
                  max={150}
                  step={5}
                  value={Math.round((subtitleConfig.musicGain ?? 0.75) * 100)}
                  onChange={(e) =>
                    onUpdateConfig({
                      musicGain: (Number(e.target.value) || 0) / 100,
                    })
                  }
                  className="w-full accent-indigo-600"
                />
                <p className="text-[11px] text-secondary">
                  Nhạc nền, tiếng động của phim gốc
                </p>
              </div>

              {/* Music level while a character speaks */}
              <div className="p-3 rounded-xl bg-surface border border-subtle space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <label className="inline-flex items-center gap-1.5 font-semibold text-primary cursor-pointer select-none">
                    <input
                      type="checkbox"
                      aria-label="Tự hạ nhạc nền lúc nhân vật nói"
                      checked={duckOn}
                      onChange={(e) =>
                        onUpdateConfig({
                          musicDuckGain: e.target.checked ? 0.3 : null,
                        })
                      }
                      className="w-3.5 h-3.5 rounded border-subtle accent-indigo-600"
                    />
                    <span>Nhạc nền lúc nhân vật nói</span>
                  </label>
                  <span className="font-mono font-bold text-primary tabular-nums">
                    {duckOn ? `${duckPct}%` : "Tắt"}
                  </span>
                </div>
                <input
                  type="range"
                  aria-label="Âm lượng nhạc nền lúc nhân vật nói"
                  min={0}
                  max={duckMaxPct}
                  step={5}
                  disabled={!duckOn || duckMaxPct === 0}
                  value={duckPct}
                  onChange={(e) =>
                    onUpdateConfig({
                      musicDuckGain: (Number(e.target.value) || 0) / 100,
                    })
                  }
                  className="w-full accent-indigo-600 disabled:opacity-40"
                />
                <p className="text-[11px] text-secondary">
                  Tự nhỏ đi khi có giọng lồng, hết tiếng thì lên lại
                </p>
              </div>

              {/* Slider 2 (optional): SFX for 3-stem */}
              {is3Stem && (
                <div className="p-3 rounded-xl bg-surface border border-subtle space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-primary">
                      Hiệu ứng âm thanh
                    </span>
                    <span className="font-mono font-bold text-primary tabular-nums">
                      {Math.round((subtitleConfig.sfxGain ?? 0.85) * 100)}%
                    </span>
                  </div>
                  <input
                    type="range"
                    aria-label="Âm lượng hiệu ứng âm thanh"
                    min={0}
                    max={150}
                    step={5}
                    value={Math.round((subtitleConfig.sfxGain ?? 0.85) * 100)}
                    onChange={(e) =>
                      onUpdateConfig({
                        sfxGain: (Number(e.target.value) || 0) / 100,
                      })
                    }
                    className="w-full accent-indigo-600"
                  />
                  <p className="text-[11px] text-secondary">
                    Tiếng động, hiệu ứng môi trường khi tách 3 lớp
                  </p>
                </div>
              )}

              {/* Slider 3: Original Dialogue */}
              <div className="p-3 rounded-xl bg-surface border border-subtle space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <label className="inline-flex items-center gap-1.5 font-semibold text-primary cursor-pointer select-none">
                    <input
                      type="checkbox"
                      aria-label="Giữ lại một phần tiếng thoại gốc"
                      checked={
                        typeof subtitleConfig.originalDialogueGainDb ===
                        "number"
                      }
                      onChange={(e) =>
                        onUpdateConfig({
                          originalDialogueGainDb: e.target.checked ? -18 : null,
                        })
                      }
                      className="w-3.5 h-3.5 rounded border-subtle accent-indigo-600"
                    />
                    <span>Âm gốc lúc nhân vật nói</span>
                  </label>
                  <span className="font-mono font-bold text-primary tabular-nums">
                    {typeof subtitleConfig.originalDialogueGainDb === "number"
                      ? `${Math.round(subtitleConfig.originalDialogueGainDb)} dB`
                      : "Tắt"}
                  </span>
                </div>
                <input
                  type="range"
                  aria-label="Mức âm lượng thoại gốc (dB)"
                  min={-40}
                  max={0}
                  step={1}
                  disabled={
                    typeof subtitleConfig.originalDialogueGainDb !== "number"
                  }
                  value={
                    typeof subtitleConfig.originalDialogueGainDb === "number"
                      ? Math.round(subtitleConfig.originalDialogueGainDb)
                      : -18
                  }
                  onChange={(e) =>
                    onUpdateConfig({
                      originalDialogueGainDb: Math.max(
                        -40,
                        Math.min(0, Number(e.target.value))
                      ),
                    })
                  }
                  className="w-full accent-indigo-600 disabled:opacity-40"
                />
                <p className="text-[11px] text-secondary">
                  Hạ nhỏ hoặc tắt để không lẫn tiếng gốc với giọng lồng
                </p>
              </div>

              {/* Slider 4: Dubbed Voice */}
              <div className="p-3 rounded-xl bg-surface border border-subtle space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-primary">
                    Âm lượng giọng lồng
                  </span>
                  <span className="font-mono font-bold text-primary tabular-nums">
                    {Math.round((subtitleConfig.voiceGain ?? 1.0) * 100)}%
                  </span>
                </div>
                <input
                  type="range"
                  aria-label="Âm lượng giọng lồng tiếng"
                  min={0}
                  max={150}
                  step={5}
                  value={Math.round((subtitleConfig.voiceGain ?? 1.0) * 100)}
                  onChange={(e) =>
                    onUpdateConfig({
                      voiceGain: (Number(e.target.value) || 0) / 100,
                    })
                  }
                  className="w-full accent-indigo-600"
                />
                <p className="text-[11px] text-secondary">
                  Giọng đọc lồng tiếng cho từng thị trường
                </p>
              </div>
            </div>
          </div>

          {/* Group 2: Video */}
          <div className="space-y-3 pt-3 border-t border-subtle/60">
            <h4 className="text-xs font-bold text-primary">Video</h4>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <label className="space-y-1">
                <span className="block text-[11px] font-semibold text-secondary">
                  Tỷ lệ khung hình mặc định
                </span>
                <select
                  aria-label="Tỷ lệ khung hình xuất video"
                  value={aspectPreset}
                  onChange={(e) =>
                    onUpdateConfig({
                      aspectPreset: e.target.value as AspectPreset,
                    })
                  }
                  className={`${TOOLBAR_CONTROL} w-full`}
                >
                  {ASPECT_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>

              <label className="space-y-1">
                <span className="block text-[11px] font-semibold text-secondary">
                  Phần thừa khi đổi tỷ lệ
                </span>
                <select
                  aria-label="Kiểu lấp đầy khung hình"
                  value={subtitleConfig.aspectFit ?? "pad"}
                  disabled={aspectPreset === "original"}
                  onChange={(e) =>
                    onUpdateConfig({
                      aspectFit: e.target.value as AspectFit,
                    })
                  }
                  className={`${TOOLBAR_CONTROL} w-full disabled:opacity-50`}
                >
                  <option value="pad">Thêm viền đen</option>
                  <option value="crop">Cắt bớt cho đầy khung</option>
                  <option value="blur_bg">Nền mờ phóng to</option>
                </select>
              </label>

              <label className="space-y-1">
                <span className="block text-[11px] font-semibold text-secondary">
                  Tốc độ video
                </span>
                <select
                  aria-label="Tốc độ phát video"
                  value={speed.toFixed(2)}
                  onChange={(e) =>
                    onUpdateConfig({
                      videoSpeed: Math.max(
                        0.95,
                        Math.min(1.1, Number(e.target.value) || 1.0)
                      ),
                    })
                  }
                  className={`${TOOLBAR_CONTROL} w-full`}
                >
                  {videoSpeedOptions.map((sp) => (
                    <option key={sp} value={sp.toFixed(2)}>
                      {sp.toFixed(2)}x
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <p className="text-[11px] text-secondary">
              Cấu hình khung hình mặc định áp dụng cho toàn bộ danh sách. Có thể
              chọn tỷ lệ riêng cho từng video ở cột Bước xử lý bên dưới.
            </p>
          </div>

          {/* Group 3: Hardsub Removal & Translated Subtitles */}
          <div className="space-y-3 pt-3 border-t border-subtle/60">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-xs font-bold text-primary">
                Xóa chữ gốc &amp; Hiện phụ đề dịch
              </h4>
              {fontStatus && fontStatus.total > 0 && (
                <span
                  className={
                    fontStatus.missing.length === 0 ? BADGE_EMERALD : BADGE_AMBER
                  }
                  title={
                    fontStatus.missing.length === 0
                      ? `Đã sẵn sàng đủ ${fontStatus.installed}/${fontStatus.total} bộ font đa ngôn ngữ.`
                      : `Thiếu ${fontStatus.missing.length} bộ font: ${fontStatus.missing
                          .map((m) => `${m.family} (${m.languages.join(", ")})`)
                          .join("; ")}`
                  }
                >
                  Font: {fontStatus.installed}/{fontStatus.total}
                </span>
              )}
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {/* Left: Enable toggles */}
              <div className="space-y-2.5">
                <label className="flex items-center gap-2 font-semibold text-primary cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={subtitleConfig.enabled}
                    onChange={(e) =>
                      onUpdateConfig({ enabled: e.target.checked })
                    }
                    className="w-3.5 h-3.5 rounded border-subtle accent-indigo-600"
                  />
                  <span>Hiện phụ đề dịch lên video</span>
                </label>

                <label
                  className={`flex items-center gap-2 font-semibold select-none ${
                    subtitleConfig.enabled
                      ? "text-primary cursor-pointer"
                      : "text-secondary opacity-50 cursor-not-allowed"
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={isHardsubEnabled}
                    disabled={!subtitleConfig.enabled}
                    onChange={(e) => {
                      if (e.target.checked) {
                        onUpdateConfig({ maskMode: activeMaskType });
                      } else {
                        if (subtitleConfig.maskMode !== "none") {
                          setLastActiveMaskMode(subtitleConfig.maskMode);
                        }
                        onUpdateConfig({ maskMode: "none" });
                      }
                    }}
                    className="w-3.5 h-3.5 rounded border-subtle accent-indigo-600"
                  />
                  <span>
                    Xóa/che chữ gốc mặc định (có thể bật/tắt riêng từng video)
                  </span>
                </label>
              </div>

              {/* Right: Band position & height */}
              {subtitleConfig.enabled && (
                <div className="p-3 rounded-xl bg-surface border border-subtle space-y-2">
                  <p className="text-[11px] font-semibold text-secondary">
                    Vùng che &amp; vùng đặt phụ đề: cách đáy{" "}
                    <span className="text-primary font-mono">
                      {subtitleConfig.marginBottomPct}%
                    </span>
                    {isHardsubEnabled && (
                      <>
                        {" · "}cao vùng che{" "}
                        <span className="text-primary font-mono">
                          {subtitleConfig.maskHeightPct}%
                        </span>
                      </>
                    )}
                  </p>
                  <div className="flex flex-wrap items-center gap-3">
                    <label className="inline-flex items-center gap-1.5 text-secondary">
                      <span>Cách đáy (%)</span>
                      <input
                        type="number"
                        min={0}
                        max={40}
                        step={1}
                        value={subtitleConfig.marginBottomPct}
                        onChange={(e) =>
                          onUpdateConfig({
                            marginBottomPct: Math.max(
                              0,
                              Math.min(40, Number(e.target.value) || 0)
                            ),
                          })
                        }
                        className={`${TOOLBAR_CONTROL} w-16 text-center tabular-nums`}
                      />
                    </label>

                    <label className="inline-flex items-center gap-1.5 text-secondary">
                      <span>Cao vùng che (%)</span>
                      <input
                        type="number"
                        min={4}
                        max={35}
                        step={1}
                        value={subtitleConfig.maskHeightPct}
                        onChange={(e) =>
                          onUpdateConfig({
                            maskHeightPct: Math.max(
                              4,
                              Math.min(35, Number(e.target.value) || 14)
                            ),
                          })
                        }
                        className={`${TOOLBAR_CONTROL} w-16 text-center tabular-nums`}
                      />
                    </label>
                  </div>
                </div>
              )}
            </div>

            {subtitleConfig.enabled && (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                <label className="space-y-1">
                  <span className="block text-[11px] font-semibold text-secondary">
                    Kiểu xóa/che chữ gốc
                  </span>
                  <select
                    aria-label="Kiểu che phụ đề gốc"
                    value={activeMaskType}
                    onChange={(e) => {
                      const nextMode = e.target.value as Exclude<
                        SubtitleMaskMode,
                        "none"
                      >;
                      setLastActiveMaskMode(nextMode);
                      onUpdateConfig({ maskMode: nextMode });
                    }}
                    className={`${TOOLBAR_CONTROL} w-full`}
                  >
                    <option value="blur">Làm mờ vùng chữ gốc</option>
                    <option value="box">Che dải nền đen</option>
                    <option
                      value="inpaint"
                      disabled={inpaintStatus ? !inpaintStatus.selectable : false}
                    >
                      Xóa phụ đề AI (Inpainting)
                    </option>
                  </select>
                </label>

                {activeMaskType === "blur" && (
                  <label className="space-y-1">
                    <span className="block text-[11px] font-semibold text-secondary">
                      Độ mờ vùng chữ gốc
                    </span>
                    <select
                      aria-label="Độ mờ vùng phụ đề gốc"
                      value={subtitleConfig.blurStrength}
                      onChange={(e) =>
                        onUpdateConfig({
                          blurStrength: Math.max(
                            2,
                            Math.min(30, Number(e.target.value) || 14)
                          ),
                        })
                      }
                      className={`${TOOLBAR_CONTROL} w-full`}
                    >
                      <option value={8}>Nhẹ</option>
                      <option value={14}>Vừa</option>
                      <option value={20}>Mạnh</option>
                      <option value={28}>Rất mạnh</option>
                    </select>
                  </label>
                )}

                {activeMaskType === "inpaint" && (
                  <label className="space-y-1">
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-[11px] font-semibold text-secondary">
                        Kiểu dự phòng AI
                      </span>
                      {inpaintStatus && (
                        <span className={inpaintStatus.badgeClass}>
                          {inpaintStatus.badgeLabel}
                        </span>
                      )}
                    </div>
                    <select
                      aria-label="Kiểu che dự phòng khi không thể xóa phụ đề AI"
                      value={subtitleConfig.inpaintFallback ?? "blur"}
                      onChange={(e) =>
                        onUpdateConfig({
                          inpaintFallback: e.target
                            .value as InpaintFallbackMode,
                        })
                      }
                      className={`${TOOLBAR_CONTROL} w-full`}
                    >
                      <option value="blur">Làm mờ</option>
                      <option value="box">Dải nền đen</option>
                    </select>
                  </label>
                )}

                <label className="space-y-1">
                  <span className="block text-[11px] font-semibold text-secondary">
                    Cỡ chữ phụ đề
                  </span>
                  <select
                    aria-label="Cỡ chữ phụ đề"
                    value={subtitleConfig.fontSize}
                    onChange={(e) =>
                      onUpdateConfig({
                        fontSize: Number(e.target.value) || 0,
                      })
                    }
                    className={`${TOOLBAR_CONTROL} w-full`}
                  >
                    <option value={0}>Tự động (vừa với vùng)</option>
                    <option value={28}>Nhỏ (28px)</option>
                    <option value={36}>Vừa (36px)</option>
                    <option value={44}>Lớn (44px)</option>
                    <option value={54}>Rất lớn (54px)</option>
                  </select>
                </label>

                <label className="space-y-1">
                  <span className="block text-[11px] font-semibold text-secondary">
                    Font chữ phụ đề
                  </span>
                  <select
                    aria-label="Font chữ phụ đề"
                    value={subtitleConfig.fontName ?? ""}
                    onChange={(e) =>
                      onUpdateConfig({
                        fontName: e.target.value.trim() || null,
                      })
                    }
                    className={`${TOOLBAR_CONTROL} w-full`}
                  >
                    <option value="">Tự động theo thị trường</option>
                    {(fontStatus?.selectableFamilies ?? []).map((family) => (
                      <option key={family} value={family}>
                        {family}
                      </option>
                    ))}
                    {subtitleConfig.fontName &&
                      !(fontStatus?.selectableFamilies ?? []).includes(
                        subtitleConfig.fontName
                      ) && (
                        <option value={subtitleConfig.fontName}>
                          {subtitleConfig.fontName}
                        </option>
                      )}
                  </select>
                </label>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
