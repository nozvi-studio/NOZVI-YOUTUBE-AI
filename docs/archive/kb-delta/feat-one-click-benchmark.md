# One-click worker benchmark

Parent: feat/worker-benchmark at 3adaf5f. Inherits .kb-delta/feat-worker-benchmark.md and its parent chain.

- Frontend Architecture: Settings starts a benchmark with one click. The signed-in browser obtains a single-use pairing code from the API, then posts only that code to its own machine. Local-network access permission may be required by the browser.
- API & Worker: the native worker serves POST /benchmark on 127.0.0.1:17843. Require the exact Host and a configured CORS_ORIGINS entry. Pairing, consuming the code and queueing the run share one transaction. Duplicate starts reuse the active run. Conflicting ownership and moving an active run across machines are rejected.
- Database Schema: reuses revision 0009_worker_machines. No migration.
- Verification: client build and 51 tests passed. Eight benchmark/queue tests passed including first click, repeat click, wrong origin and two users on two worker identities. Restarted the local frontend, API and native worker. Verified Settings HTTP 200, connected API database and worker preflight HTTP 204. No benchmark run was submitted under a live member account.
