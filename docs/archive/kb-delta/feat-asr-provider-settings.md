# Account ASR preference

Parent: nhut-branch at 2d96a5c. Inherits .kb-delta/nhut-branch.md and its referenced ASR delta.

## Pending changes for main

- Database Schema: migration 0008_asr_preferences adds nullable, constrained asr_provider columns to public.profiles and public.dub_tasks. Deploy the migration before the API and worker.
- API & Worker: authenticated GET/PUT /api/v1/auth/me/asr reads or changes the current account preference. Groq selection requires a configured server key. Drive and local upload batches snapshot the effective provider for each video. Retries use that snapshot. Existing tasks with NULL use the environment default.
- Frontend Architecture: Settings exposes a per-account TransVoice speech recognition selector. A successful change applies to newly created tasks across browsers.
- Decision for review: persist the provider at enqueue time to keep chunk processing and retries consistent.
- State / verification: client suite (51) and production build passed. Focused provider, worker, Drive batch and TUS tests passed (26). Full backend run surfaced two failures in Drive OAuth scope and obsolete destination-folder validation. No live transcription or database migration executed.
