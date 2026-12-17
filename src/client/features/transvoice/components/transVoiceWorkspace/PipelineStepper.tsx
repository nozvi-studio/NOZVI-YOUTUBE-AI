import type { PipelineStepId } from "../../../../contexts/AuthContext.tsx";

const PIPELINE_STEPS: Array<{ id: PipelineStepId; title: string }> = [
  { id: 1, title: "1. Phụ đề SRT" },
  { id: 2, title: "2. Dịch thuật" },
  { id: 3, title: "3. Giọng đọc TTS" },
  { id: 4, title: "4. Render Video" },
];

interface PipelineStepperProps {
  activeStep: PipelineStepId;
  onStepClick: (stepId: PipelineStepId) => void;
}

export function PipelineStepper({ activeStep, onStepClick }: PipelineStepperProps) {
  return (
    <header className="flex flex-wrap items-center justify-between gap-3 border-b border-subtle pb-3">
      <h2 className="text-lg sm:text-xl font-bold font-display text-primary tracking-tight">
        TransVoice Pipeline
      </h2>
      <nav
        aria-label="Quy trình 4 bước TransVoice Pipeline"
        className="overflow-x-auto"
      >
        <ol className="flex items-center gap-1.5 min-w-max">
          {PIPELINE_STEPS.map((step) => {
            const isSelected = activeStep === step.id;
            return (
              <li key={step.id}>
                <button
                  type="button"
                  aria-current={isSelected ? "step" : undefined}
                  onClick={() => onStepClick(step.id)}
                  className={`h-8 px-3 rounded-lg text-xs font-semibold inline-flex items-center justify-center transition-all select-none whitespace-nowrap cursor-pointer ${
                    isSelected
                      ? "bg-accent text-white shadow-xs"
                      : "text-secondary hover:text-primary hover:bg-surface border border-transparent hover:border-subtle"
                  }`}
                >
                  {step.title}
                </button>
              </li>
            );
          })}
        </ol>
      </nav>
    </header>
  );
}
