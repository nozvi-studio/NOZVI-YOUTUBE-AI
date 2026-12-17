# Per-member worker benchmark

Parent: feat/asr-provider-settings at 7109027. Inherits .kb-delta/feat-asr-provider-settings.md and its parent chain.

## Pending main KB changes

- Database Schema: migration 0009_worker_machines creates public.worker_machines with a single pairing per account, unique persistent machine identity, short-lived pairing digest, heartbeat, process lease, run ID, status and latest structured measurements. Browser database roles have no direct access.
- API & Worker: authenticated /api/v1/machine status and /pair, /start, /cancel actions use the current profile. Run python -m backend.app.worker --pair CODE on the member's machine, then run the normal worker. Identity resides in MEDIA_DATA_DIR/.worker-machine-id. Run each physical machine with its own data directory. A worker waits for its active media jobs to drain, suspends new claims during testing and publishes measurements. Ordinary media jobs retain their existing routing.
- Frontend Architecture: Settings displays the paired worker's connectivity, host configuration, FFmpeg/ffprobe versions, progress, cancellation and per-level throughput, elapsed time and host RAM use.
- Decision for review: use a bundled synthetic 7.32-second speech/video clip. Test 1 through 4 concurrent videos, two timed runs per level. Local ASR benchmarks use the configured model, device and precision with one inference slot per concurrent video. Render uses libx264, 1080p, 24 fps, veryfast, CRF 23 and burned subtitles. Report the smallest concurrency within 5% of peak measured throughput and label a successful ceiling as a lower bound. Results model this workload only.
- State / verification: frontend build and 51 client tests passed. Eight focused worker/queue tests passed. Live smoke test with cached faster-whisper small on CPU and local FFmpeg completed SRT and render at 1 and 2 concurrent videos and reclaimed scratch. Alembic offline upgrade SQL verified. Existing backend suite has two unrelated failures in Drive scope and destination-folder validation. Migration and deployment to the shared runtime remain pending.
