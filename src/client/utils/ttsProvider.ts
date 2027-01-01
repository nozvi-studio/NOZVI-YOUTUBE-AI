import type { TtsProviderChoice } from "../types/market.ts";

export const VINA_TTS = "vina_tts";

const SHORT_LABELS: Record<string, string> = {
  omnivoice: "OmniVoice",
  gemini_tts: "Gemini TTS",
  [VINA_TTS]: "vina-tts",
};

const USES_ITS_OWN_PROVIDER = new Set(["queued", "running", "ready"]);

/** Who would read this market now: OmniVoice takes over the languages vina-tts lacks. */
export function providerForMarket(
  choice: TtsProviderChoice,
  marketId: string
): string {
  return choice.provider === VINA_TTS && !choice.vinaLanguages[marketId]
    ? "omnivoice"
    : choice.provider;
}

/**
 * Whether saving `selected` would change something this machine can use. A machine that only
 * follows the team may keep what it shows now, except Gemini, which always follows the team.
 */
export function canSaveProvider(
  choice: TtsProviderChoice | null,
  selected: string
): boolean {
  return (
    choice !== null &&
    (selected !== choice.provider ||
      (!choice.isSaved && selected !== "gemini_tts")) &&
    choice.options.some((item) => item.id === selected && item.ready)
  );
}

/**
 * The provider of a video in one line, with market codes only when they differ:
 * "vina-tts" or "vina-tts: KR, JP; OmniVoice: PH".
 */
export function describeProviders(
  choice: TtsProviderChoice,
  markets: Array<{
    id: string;
    code: string;
    state?: string;
    provider?: string;
  }>
): string {
  const codesByProvider = new Map<string, string[]>();
  for (const market of markets) {
    const provider =
      market.provider && USES_ITS_OWN_PROVIDER.has(market.state ?? "")
        ? market.provider
        : providerForMarket(choice, market.id);
    const label = SHORT_LABELS[provider] ?? provider;
    codesByProvider.set(label, [
      ...(codesByProvider.get(label) ?? []),
      market.code,
    ]);
  }
  const groups = [...codesByProvider];
  return groups.length === 1
    ? groups[0][0]
    : groups.map(([label, codes]) => `${label}: ${codes.join(", ")}`).join("; ");
}
