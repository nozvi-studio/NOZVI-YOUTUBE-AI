# Video speaker detection and reusable narration roles

Parent branch `feat/speaker-aware-tts` at `1c56b15`. Inherits `.kb-delta/feat-speaker-aware-tts.md`.

## Media worker and subtitles

- After transcription the worker groups speech turns across the video. If configured Community-1 is unavailable, it runs Silero VAD and 3D-Speaker CAM++ locally using sherpa-onnx. The first CAM++ run fetches SHA-256-verified weights into the media model cache. Embedding extraction uses two CPU threads.
- The task sidecar records the estimated count, all speakers intersecting each cue, and a sample interval for each speaker. A processing failure records an unknown count. Multiple speakers or uncertain speech can require review. Short turns and simultaneous speech remain difficult for the fallback.
- The SRT comparison API exposes the speaker count and cue labels. The authorized source SRT download accepts `labeled=true` for an annotated copy. Clean source files remain available for translation.

## Narration API and workspace

- The TTS editor exposes one sample and one role selector per speaker. A versioned PUT to the narration's `/voice` endpoint immediately saves the selected male or female role. Subsequent lines and markets resolve that role to their configured voices. Multiple speakers can share a role.
- Role choices are atomic files under the task's narration directory, scoped to a speaker identity. On reanalysis, a prior identity can be inherited through an unambiguous timeline match covering at least 85% of each identity's duration. Manual assignments have separate keys. Playback checks current roles against the generated snapshot.
- Existing videos can rebuild the speaker catalog using the TTS preparation action. No database migration. The API and worker need the same media volume.

## Verification and State update on merge

- Production client build and 56 client tests passed, including the copy guardrail. Chromium passed the TTS selection and warning confirmation scenario. Backend returned 171 passes and the two pre-existing failures for Drive scopes and upload settings validation.
- A controlled synthetic video with two alternating voices yielded four turns and two speaker identities in the expected order. Service tests also verified a three-person catalog, a cue containing two labels, and a shared role in a second market. Natural overlapping conversation accuracy is unmeasured.
- On merge update State, the media/ASR and TTS workflow documentation, the API contract and the testing record. Proposed decision for the ADR is an ungated local fallback with per-video role persistence on the shared media volume.
