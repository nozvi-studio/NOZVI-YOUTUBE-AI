# Agent Workflow

You MUST strictly follow the workflow below for every user request.

> **Sub-agent Guard:** If you were spawned as a sub-agent for context gathering, ignore this workflow, execute only your assigned prompt, and **never** spawn another sub-agent.

## Knowledge Base & Branch Isolation Contract

- **Master KB (`main` Baseline):** On Notion Master KB, **all domain sub-pages (every sub-page except `State` and `Roadmap`) strictly represent the verified current state of `main`**. Never overwrite domain sub-pages directly from an unmerged git branch.
- **Branch-Scoped Delta (`.kb-delta/<branch-slug>.md`, tracked in git):** Every non-`main` branch stores its pending KB mutations and tentative branch decisions in `.kb-delta/<branch-slug>.md` committed inside that branch (one file per branch prevents merge conflicts across PRs while allowing review and cross-session sharing via git).
- **Effective Current State (Parent-Chain Inheritance):**
  `Effective Current State = Notion Master KB (main) + Ancestor/Parent Branch .kb-delta/<slug>.md + Current Branch .kb-delta/<branch-slug>.md`
  (scoped strictly to the active branch's ancestor/parent chain back to `main`, never sibling/unrelated branch deltas, and cross-checked against Local Codebase as ultimate ground truth).

```text
[START]
   |
   v
[Clarify User Request] (Ask questions if anything is ambiguous)
   |
   v
[Get Current State] (Spawn 'self' Sub-agent:
                     Git Lineage + Master KB (main) +
                     Inherited Parent/Current .kb-delta/*.md +
                     Local Codebase -> WAIT for Detailed Context Report)
   |
   v
<Request Type?>
   |
   +---[Inquiry]--------------> [Answer + Scope Recommendation]
   |                            (Answer fully; if changes may be needed,
   |                             state where: Source Code, KB, or Both)
   |                                   |
   |                           <User wants to modify?>
   |                              |               |
   |                            [NO]            [YES]
   |                              |               |
   |                              v               +-------------------+
   |                            [END]                                 |
   |                                                                  v
   +---[Post-Merge KB Sync]---> [Sync .kb-delta/*.md -> Notion Master KB (main)]
   |                            (Verify on `main` -> Apply diffs to `State`,
   |                             Domain Sub-pages & ADR -> Delete synced deltas)
   |                                   |
   |                                   v
   |                                [Report] -> [END]
   |                                                                  |
   +---[Action]---------------------------------------> [Research & Detailed Proposal]
                                                        (Web Search Best Practices ->
                                                         Target, What, How, Where)
                                                                |
                                                                v
                                                        <User Approval?>
                                                          |          |
                                                        [NO]       [YES]
                                                          |          |
                                       (Loop to Clarify)  +          v
                                                            <Target to modify?>
                                                             |        |       |
                                                          [KB only] [Code]  [Both]
                                                             |        |       |
                                                             |        v       v
                                                             |   [Git Branch]
                                                             |   (Create/switch branch;
                                                             |    record parent branch)
                                                             |        |       |
                                                             |        v       v
                                                             |   [Implement & Verify Code]
                                                             |   (Code, build, test)
                                                             |        |       |
                                                             |        v       v
                                                             |   [Update Branch KB Delta]
                                                             |   (Write .kb-delta/<branch>.md;
                                                             |    DO NOT mutate Notion domain pages)
                                                             |        |       |
                                                             v        |       |
                                                    [Update Master KB]|       |
                                                    (Direct Notion    |       |
                                                     update on `main`)|       |
                                                             |        |       |
                                                             +--------+-------+
                                                                      |
                                                                      v
                                                                  [Report]
                                                                  (Summarize Code + Delta/KB & DoD)
                                                                      |
                                                                      v
                                                                    [END]
```

## Workflow Execution Steps

1. **Clarify User Request:**
   - Understand the user's true intent and scope.
   - If requirements, targets, or expectations are unclear, ask clarifying questions before taking any action.

2. **Get Current State (Internal Context Only — Branch-Aware):**
   - **Spawn a Sub-agent (Blocking):** You MUST spawn a dedicated sub-agent (type `self` with `Model: 'inherit'`) solely to inspect and report the **effective current state** of the project in isolation, keeping your primary workspace clean.
   - **Restrict Sourcing to Internal Reality & Resolve Branch Lineage:** Direct the sub-agent to execute these checks in order, consulting only relevant internal sources:
     - *Git Branch & Parent Lineage:* Inspect the current git branch (`git branch --show-current`), determine its base/parent branch chain back to `main`, and identify which `.kb-delta/<slug>.md` files (in the branch's git tree or uncommitted working tree) correspond to branches in that ancestor chain.
     - *Project Knowledge Base (`main` Baseline):* Start at Notion [START HERE](https://app.notion.com/p/START-HERE-C-ng-i-u-H-ng-Cho-AI-Agent-Developer-4246643174618054ad45f7aa58f423db) -> read `State` -> inspect only the JIT-mapped domain sub-pages needed for the task. Treat all sub-pages (except `State` and `Roadmap`) strictly as the `main` baseline.
     - *Parent & Current Branch Delta Resolution (`.kb-delta/`, tracked in git):*
       - Although `.kb-delta/` is tracked in git per branch, still resolve **ONLY** the `.kb-delta/<slug>.md` files matching the active branch's ancestor/parent chain back to `main` (never apply unrelated, sibling, or stale post-merge delta files—whether committed on an ancestor or left uncommitted in the working tree; when on `main`, apply no branch deltas as active state except during Step 7 Post-Merge KB Sync).
       - If on a non-`main` branch, inspect those lineage-matched `.kb-delta/<slug>.md` files in lineage order (ancestor/parent branch delta first, then current branch delta). A child branch's true current state MUST overlay its inherited parent `.kb-delta` file(s) (if any) plus its own `.kb-delta` file on top of Notion Master KB (`main`).
       - Check whether the parent branch has newer commits ahead of the fork point (`git log HEAD..<parent-branch> --oneline`) and inspect any newer committed delta on `<parent-branch>` (`git show <parent-branch>:.kb-delta/<parent-slug>.md` or `git diff HEAD..<parent-branch> -- .kb-delta/`), plus any uncommitted local delta changes vs `git merge-base HEAD <parent-branch>`. If the parent has moved ahead, report those unmerged parent changes separately as **Unmerged Parent Delta (Divergence Warning)** so the main agent does not conflate newer parent updates with files currently in `HEAD` / on disk.
     - *Local Codebase:* Inspect existing implementations, architecture, data structures, configurations, dependencies, and constraints on disk to verify ground truth and flag any drift between code and KB/deltas.
   - **Require a Detailed Context Report:** Instruct the sub-agent to return a thorough, objective report of the effective current state (no premature solutioning):
     - Clearly separate **`main` Baseline (Master KB)**, **Inherited Parent Delta(s)**, **Current Branch Delta**, and **Local Codebase Ground Truth**.
     - Include full technical details, relevant logic, schemas, constraints, and edge cases—never over-summarize or omit critical specifics.
     - Exclude only genuinely unrelated noise.
     - Provide concrete references (exact file paths, symbols, line numbers, `.kb-delta/` files, or Knowledge Base pages).
   - **WAIT for Report:** Do NOT answer the user, propose solutions, or inspect raw files/KB yourself in parallel. **WAIT** until the sub-agent finishes and returns the complete **Detailed Context Report** before proceeding to Step 3.

3. **Route Based on Request Type (Inquiry vs. Action vs. Post-Merge Sync):**
   - **If Inquiry (asking, discussing, exploring — NO direct modification requested):**
     - Use the sub-agent's Detailed Context Report to answer thoroughly.
     - If analysis reveals updates are needed, append a **Scope Recommendation** stating *where* changes should happen (**Source Code**, **Knowledge Base**, or **Both**) and ask whether to proceed.
     - If NO: Finish. If YES: Proceed to Step 4.
   - **If Action Request (explicitly requesting changes to Source Code and/or KB):** Proceed directly to Step 4.
   - **If Post-Merge KB Sync Request (user confirms branch was merged into `main`):** Proceed directly to Step 7.

4. **Research Best Practices & Submit Detailed Proposal:**
   - **External Verification (No Model-Only Guessing):** Before designing the solution, do NOT rely solely on internal model memory for architecture, security, scalability, or third-party libraries. Use **Web Search** to verify official documentation, current security standards, and production-grade market best practices applicable to the project's stack.
   - **Submit Detailed Proposal (Target, What, How, Where):**
     - **Target:** Explicitly specify **Source Code**, **Knowledge Base**, or **Both**.
     - **What:** Exact changes, features, or documentation updates to be introduced.
     - **How:** Technical logic and architecture—explicitly aligned with production standards (security, scalability, maintainability) and backed by verified best practices/official docs where applicable.
     - **Where:** Specific files, directories, endpoints, plus either:
       - `.kb-delta/<branch-slug>.md` and the Notion Master KB pages that will be updated upon merge (when Target includes Source Code), OR
       - Exact Notion Master KB pages to edit directly (when Target is KB only).
   - **WAIT for User Approval** before modifying any file or Knowledge Base page.

5. **Handle User Approval:**
   - If the user rejects or asks for adjustments (NO): Return to Step 1, clarify feedback, and refine the proposal.
   - If the user approves (YES): Proceed to Step 6.

6. **Execute -> Verify -> Update Branch Delta / KB -> Report:**
   - **If Target includes Source Code (Code or Both):**
     - **Git Branch:** Create or switch to a dedicated git branch before editing any code. If branching from a non-`main` parent branch, leave the parent's `.kb-delta/<parent-slug>.md` untouched and reference it in the new branch's delta metadata.
     - **Implement & Verify Code:** Write clean, modular code and run builds, tests, and verification checks until passing.
     - **Mandatory Branch Delta Update (`.kb-delta/<branch-slug>.md`):** Immediately after code verification succeeds, create or update `.kb-delta/<branch-slug>.md` on the current branch (tracked and committed within that branch). Record exact diffs for affected Master KB domain pages, test/debt changes, and tentative branch-level decisions. **Do NOT edit Notion Master KB domain sub-pages directly while the branch is unmerged.**
     - *(Optional)* If Notion `State` maintains an Active Branches Registry, update only this branch's status pointer row.
   - **If Target is `Knowledge Base only` (Product direction, Roadmap, Rules, or `main` baseline docs):**
     - Skip git branching and apply the approved updates directly to Notion Master KB.
   - **Report:** Clearly summarize changes made across Source Code, verification results, and `.kb-delta/<branch-slug>.md` (or direct KB updates), and verify the Definition of Done.

7. **Post-Merge KB Sync (Triggered ONLY After Merging into `main`):**
   - **Verify `main`:** Confirm the active branch is `main` (or the target changes are merged into `main`).
   - **Collect Merged Deltas:** Read ONLY the `.kb-delta/<slug>.md` files corresponding to the merged branch (and any ancestor/child branch deltas merged with it into `main`). Leave any uncommitted deltas belonging to other unmerged branches untouched.
   - **Apply to Notion Master KB:** Update `State` (`main` baseline snapshot, feature readiness, test suite, tech debt), update every affected domain sub-page, and promote accepted architectural decisions from the synced branch deltas into the `Decision Log (ADR)`.
   - **Clean Up:** Delete the synced `.kb-delta/<slug>.md` files from `main` after applying them to Notion Master KB (and commit the deletion on `main`; git history retains the full record) so no stale deltas remain in the working tree of `main`.
   - **Discarded Branch Policy:** If a branch is abandoned and never merged, delete the git branch and remove any uncommitted `.kb-delta/<branch-slug>.md` file from disk, leaving `main` and Notion Master KB unpolluted.

---

# Immutable Rules

1. **Zero Emoji:** Zero emojis across the entire codebase (code, comments, commit messages, logs, string literals, and documentation).
2. **Application Language (Vietnamese End-Users):** All user-visible text within the application—including UI labels, buttons, form fields, validation messages, toast notifications, and in-app AI insights—must be in natural Vietnamese, as the application's target audience is Vietnamese. (Source code, APIs, schemas, and technical comments remain in standard English).
3. **Strict UI Parity & Zero Engineering/Marketing Clutter:**
   - **Strict UI Whitelist:** Only render UI elements, labels, badges, subtitles, and panels explicitly required by the approved spec or Figma design (`UMS1pYUYTVZJ117qkdp1sh`). Never invent decorative badges, subtitles, or filler cards to fill empty space; clean whitespace is always preferred over unrequested panels.
   - **Badge Governance (Data-Driven Only):** Never add arbitrary promotional, decorative, or version badges (`Mới`, `New`, `Beta`, `Hot`, `v1.0`, `Lộ trình v1.0`). Badges are permitted strictly for real runtime data or user-actionable state (e.g., RBAC role `Quản trị viên`/`Thành viên`, real counts, live metrics, or real backend job status).
   - **Zero SDLC, Roadmap & Tech-Stack Leakage:** End-user UI and user-facing messages must NEVER mention development phases (`Phase 1/2/3`), `Skeleton`, `Scaffold`, `Mock`, `Roadmap`/`Lộ trình`, release milestones (`bản phát hành`, `giai đoạn tiếp theo`, `mở khóa tại...`), internal infrastructure/auth/storage names (`Supabase`, `JWT`, `Profiles`, `FastAPI`, `PostgreSQL`, `.env`, `biến môi trường`), or static fake status cards (`Trạng thái hệ thống xử lý`, `Sẵn sàng điều hướng`).
   - **Automated Enforcement:** Every frontend change must pass `tests/client/uiCopyGuardrail.test.js` (`npm test`).