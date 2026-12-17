# Machine status polling

Parent: feat/one-click-benchmark at 7c67df7. Inherits .kb-delta/feat-one-click-benchmark.md.

- Frontend Architecture: Settings fetches machine status on entry and after benchmark actions. Successful responses schedule another request only for queued, running or cancelling jobs. Temporary read failures still retry.
- Verification: production build and 56 client tests passed, including request counts on terminal status at entry and after active polling.
