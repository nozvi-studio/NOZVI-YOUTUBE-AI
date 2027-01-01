import type {
  AspectFit,
  AspectPreset,
  RenderCapabilitiesResponse,
  RenderSubtitleConfig,
  TaskRenderOverrides,
} from "../../../../types/render.ts";
import {
  ASPECT_OPTIONS,
  aspectFromValue,
  formatAspectShort,
} from "../../../../utils/renderAspectOptions.ts";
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

const CHOICE_ROW = "flex items-center gap-1.5";
const CHOICE_NAME = "w-[62px] shrink-0 text-secondary";
const CHOICE_SELECT =
  "min-w-0 flex-1 px-1.5 py-0.5 rounded border border-subtle bg-canvas text-[11px] text-primary disabled:opacity-50";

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
    <div className="space-y-1.5 pt-1.5 border-t border-subtle/60 text-[11px]">
      <label className={CHOICE_ROW}>
        <span className={CHOICE_NAME}>Che chữ</span>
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
          className={CHOICE_SELECT}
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
      </label>

      <label className={CHOICE_ROW}>
        <span className={CHOICE_NAME}>Tách âm</span>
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
          className={CHOICE_SELECT}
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
      </label>

      <label className={CHOICE_ROW}>
        <span className={CHOICE_NAME}>Khung hình</span>
        <select
          aria-label={`Tỷ lệ khung hình riêng cho ${task.fileName}`}
          value={overrideAspect}
          disabled={isSavingOverride || hasAnyActive}
          onChange={(e) => {
            const nextAspect = aspectFromValue(e.target.value);
            void saveTaskOverrides(task, {
              ...(taskOverrides ?? {}),
              aspectPreset: nextAspect,
              aspectFit:
                nextAspect && nextAspect !== "original"
                  ? taskOverrides?.aspectFit ?? "pad"
                  : null,
            });
          }}
          className={CHOICE_SELECT}
        >
          <option value="">
            {`Theo chung (${formatAspectShort(subtitleConfig.aspectPreset)})`}
          </option>
          {ASPECT_OPTIONS.map((option) => (
            <option key={option.value} value={option.value}>
              {formatAspectShort(option.value)}
            </option>
          ))}
        </select>
      </label>

      {overrideAspect &&
        overrideAspect !== "original" && (
          <label className={CHOICE_ROW}>
            <span className={CHOICE_NAME}>Phần thừa</span>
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
              className={CHOICE_SELECT}
            >
              <option value="pad">Viền đen</option>
              <option value="crop">Cắt bớt</option>
              <option value="blur_bg">Nền mờ</option>
            </select>
          </label>
        )}
    </div>
  );
}
