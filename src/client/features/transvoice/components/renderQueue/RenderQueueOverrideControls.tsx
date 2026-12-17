import type {
  AspectFit,
  AspectPreset,
  RenderCapabilitiesResponse,
  RenderSubtitleConfig,
  SubtitleMaskMode,
  TaskRenderOverrides,
} from "../../../../types/render.ts";
import type { DubTask } from "../../../../types/transvoice.ts";

interface RenderQueueOverrideControlsProps {
  task: DubTask;
  subtitleConfig: RenderSubtitleConfig;
  capabilities: RenderCapabilitiesResponse | null;
  taskOverrides: TaskRenderOverrides | null;
  isSavingOverride: boolean;
  hasAnyActive: boolean;
  hardsubChecked: boolean;
  overrideAspect: AspectPreset | "";
  overrideFit: AspectFit;
  saveTaskOverrides: (
    task: DubTask,
    next: TaskRenderOverrides
  ) => Promise<void>;
}

export function RenderQueueOverrideControls({
  task,
  subtitleConfig,
  capabilities,
  taskOverrides,
  isSavingOverride,
  hasAnyActive,
  hardsubChecked,
  overrideAspect,
  overrideFit,
  saveTaskOverrides,
}: RenderQueueOverrideControlsProps) {
  return (
    <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-subtle/60 text-[11px]">
      <label
        className={`inline-flex items-center gap-1 select-none ${
          !subtitleConfig.enabled ||
          isSavingOverride ||
          hasAnyActive
            ? "opacity-50 cursor-not-allowed"
            : "cursor-pointer text-secondary hover:text-primary"
        }`}
        title={
          hardsubChecked
            ? "Đang bật xóa/che chữ gốc cho video này"
            : "Đang tắt xóa/che chữ gốc cho video này"
        }
      >
        <input
          type="checkbox"
          aria-label={`Bật tắt xóa Hardsub cho ${task.fileName}`}
          checked={hardsubChecked}
          disabled={
            !subtitleConfig.enabled ||
            isSavingOverride ||
            hasAnyActive
          }
          onChange={(e) => {
            const checked = e.target.checked;
            const nextMask: SubtitleMaskMode | null =
              !checked
                ? "none"
                : subtitleConfig.maskMode !== "none"
                  ? null
                  : capabilities?.inpaintAvailable
                    ? "inpaint"
                    : "blur";
            void saveTaskOverrides(task, {
              ...(taskOverrides ?? {}),
              maskMode: nextMask,
            });
          }}
          className="w-3 h-3 rounded border-subtle accent-indigo-600"
        />
        <span>Xóa hardsub</span>
      </label>

      <select
        aria-label={`Tỷ lệ khung hình riêng cho ${task.fileName}`}
        value={overrideAspect}
        disabled={isSavingOverride || hasAnyActive}
        onChange={(e) => {
          const raw = e.target.value;
          const nextAspect =
            raw === "original" ||
            raw === "9:16" ||
            raw === "3:4"
              ? raw
              : null;
          void saveTaskOverrides(task, {
            ...(taskOverrides ?? {}),
            aspectPreset: nextAspect,
            aspectFit:
              nextAspect && nextAspect !== "original"
                ? taskOverrides?.aspectFit ?? "pad"
                : null,
          });
        }}
        className="px-1.5 py-0.5 rounded border border-subtle bg-canvas text-[11px] text-primary"
      >
        <option value="">
          Theo chung (
          {subtitleConfig.aspectPreset === "9:16"
            ? "9:16"
            : subtitleConfig.aspectPreset === "3:4"
              ? "3:4"
              : "Gốc"}
          )
        </option>
        <option value="original">Gốc</option>
        <option value="9:16">9:16</option>
        <option value="3:4">3:4</option>
      </select>

      {overrideAspect &&
        overrideAspect !== "original" && (
          <select
            aria-label={`Kiểu khung hình riêng cho ${task.fileName}`}
            value={overrideFit}
            disabled={isSavingOverride || hasAnyActive}
            onChange={(e) => {
              const nextFit = e.target
                .value as AspectFit;
              void saveTaskOverrides(task, {
                ...(taskOverrides ?? {}),
                aspectPreset:
                  overrideAspect as AspectPreset,
                aspectFit: nextFit,
              });
            }}
            className="px-1.5 py-0.5 rounded border border-subtle bg-canvas text-[11px] text-primary"
          >
            <option value="pad">Viền đen</option>
            <option value="crop">Cắt bớt</option>
            <option value="blur_bg">Nền mờ</option>
          </select>
        )}
    </div>
  );
}
