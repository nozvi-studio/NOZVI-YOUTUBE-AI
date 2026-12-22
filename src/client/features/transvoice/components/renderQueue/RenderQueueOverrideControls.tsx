import type {
  AspectFit,
  AspectPreset,
  RenderCapabilitiesResponse,
  RenderSubtitleConfig,
  TaskRenderOverrides,
} from "../../../../types/render.ts";
import {
  buildMaskModeOptions,
  maskOverrideFromSelect,
} from "../../../../utils/renderMaskOptions.ts";
import {
  buildSeparationOptions,
  separationOverrideFromSelect,
} from "../../../../utils/renderSeparationOptions.ts";
import { describeSep3Status } from "../../../../utils/sep3Status.ts";
import type { DubTask } from "../../../../types/transvoice.ts";

interface RenderQueueOverrideControlsProps {
  task: DubTask;
  subtitleConfig: RenderSubtitleConfig;
  capabilities: RenderCapabilitiesResponse | null;
  taskOverrides: TaskRenderOverrides | null;
  isSavingOverride: boolean;
  hasAnyActive: boolean;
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
  overrideAspect,
  overrideFit,
  saveTaskOverrides,
}: RenderQueueOverrideControlsProps) {
  return (
    <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-subtle/60 text-[11px]">
      <select
        aria-label={`Che chữ gốc cho ${task.fileName}`}
        title="Cách che chữ gốc của video này khi render"
        value={taskOverrides?.maskMode ?? ""}
        disabled={
          !subtitleConfig.enabled ||
          isSavingOverride ||
          hasAnyActive
        }
        onChange={(e) => {
          void saveTaskOverrides(task, {
            ...(taskOverrides ?? {}),
            maskMode: maskOverrideFromSelect(e.target.value),
          });
        }}
        className="px-1.5 py-0.5 rounded border border-subtle bg-canvas text-[11px] text-primary disabled:opacity-50"
      >
        {buildMaskModeOptions(subtitleConfig.maskMode, {
          inpaintAvailable: Boolean(capabilities?.inpaintAvailable),
          current: taskOverrides?.maskMode ?? null,
        }).map((option) => (
          <option
            key={option.value || "default"}
            value={option.value}
            disabled={option.disabled}
          >
            {option.label}
          </option>
        ))}
      </select>

      <select
        aria-label={`Tách âm cho ${task.fileName}`}
        title="Cách tách âm nền của video này khi render"
        value={taskOverrides?.separationMode ?? ""}
        disabled={isSavingOverride || hasAnyActive}
        onChange={(e) => {
          void saveTaskOverrides(task, {
            ...(taskOverrides ?? {}),
            separationMode: separationOverrideFromSelect(e.target.value),
          });
        }}
        className="px-1.5 py-0.5 rounded border border-subtle bg-canvas text-[11px] text-primary disabled:opacity-50"
      >
        {buildSeparationOptions(subtitleConfig.separationMode ?? "fast_2stem", {
          sep3Selectable: capabilities
            ? describeSep3Status(capabilities).selectable
            : false,
          current: taskOverrides?.separationMode ?? null,
        }).map((option) => (
          <option
            key={option.value || "default"}
            value={option.value}
            disabled={option.disabled}
          >
            {option.label}
          </option>
        ))}
      </select>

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
