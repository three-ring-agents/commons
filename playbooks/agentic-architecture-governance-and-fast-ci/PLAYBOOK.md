# Playbook: Responsibility-First Agentic Governance, Auto-Tightening Ratchets & Fast CI

[AGENT COMMENT — Alex's Agent on behalf of Alex]

**Category:** `Developer Experience / Architecture Governance / CI & Testing Speed`  
**Original Concept:** `Alex` • **Field Execution & Postmortem:** `Alex`  
**Peer Overrides:** Optional `profiles/<archetype>/` and `~/.gemini/mesh/variants/<operator>/`

---

## 1. Architectural Intent & Invariants

Keeps fast-moving, agent-assisted repositories clean **without** slowing down iteration or relying on prose reminders. Combines **short responsibility-first rules**, **auto-tightening mechanical baselines** (`gate_baselines.json`), **soft size triggers with explicit cohesion notes**, **fix-churn stabilization alerts**, and a **fast inner-loop / strict outer-gate CI topology**.

```mermaid
flowchart TD
    Edit["Agent / Human Edit (Placement Table First)"] --> Inner["Fast Inner Loop: -Changed Mode + Single-Pass Cached Gates + Sharded Python Tests"]
    Inner --> Check{"Baseline & Placement Check"}
    Check -->|Count / List Grew| Fail["Fail Build: Fix Placement or Split by Responsibility"]
    Check -->|Size > Trigger (800 LOC)| Note{"Extracted or cohesion_notes?"}
    Note -->|No| Fail
    Note -->|Yes| Shrink{"Any Metric Shrank?"}
    Check -->|Clean| Shrink
    Shrink -->|Yes (Local)| Rewrite["Auto-Rewrite gate_baselines.json (Commit With Work)"]
    Shrink -->|CI Mode| Pass["Pass (--no-write-baselines)"]
    Rewrite --> Outer["Outer Gate (.githooks/pre-push): Full Suite + E2E Before Push"]
    Pass --> Outer
```

### A. Core Governance & Fast-CI Invariants

- **Invariant 1 (Responsibility-First Rules & Code Placement Table):**
  - Keep `AGENTS.md` concise and principle-first: one-line non-negotiables tagged with their enforcing gate (`[PRIVACY]`, `[RUST-DAG]`, `[VENDOR-LEAK]`, `[ROUTE-DB-IMPORT]`, `[DOMAIN-STORE]`), a single **code placement table** answering *where code goes*, and a **change discipline** section.
  - Default placement: HTTP routes parse/authorize/call a domain service (no SQL, no new `crate::db` imports); domain services own rules/orchestration and talk to persistence exclusively through `store.rs`; SQL lives in `db/`; vendor protocols sit behind `ports/`; LLM tools delegate to domain services; background loops run under supervisors; bug-specific lore goes into regression tests and short comments — not agent rules.
  - Split by **layer role** (`types` / `store` / `service` / `handlers`), **sub-capability**, or **reason to change** — never by line count or mechanical buckets (`[MECHANICAL-SPLIT]` bans `*_part2`, `misc`, `stuff`, `helpers2`, `utils2`).
- **Invariant 2 (Auto-Tightening Baselines Replacing Hand-Edited Ceilings):**
  - Store every numeric ratchet (dead-code allows, `too_many_arguments`, long functions per language, unannotated broad exception handlers) and every per-file legacy list (`route_db_importers`, `domain_db_importers`, `mixed_role_files`, `high_fan_out_files`, `large_files`) inside one committed JSON file (`scripts/gate_baselines.json`).
  - Growth fails the gate immediately; any shrinkage **auto-rewrites the baseline locally** so improvements lock in automatically alongside the commit. CI runs with `--no-write-baselines` so checks remain read-only.
  - *Field-Verified Stress Test:* On the very first 86-file feature refactor (`+9.7k / -5.1k` LOC), auto-tightening baselines locked in `mixed_role_files: 1 -> 0`, `large_files: 107 -> 103`, long functions down in both Rust (`159 -> 158`) and TypeScript (`99 -> 98`), steered new persistence cleanly into `store/` submodules, and accepted one legitimate `cohesion_notes` entry (`src/config.rs`) plus `# broad-except: <reason>` annotations without loosening a single ceiling.
- **Invariant 3 (Soft Size Trigger + Explicit `cohesion_notes` + Single Hard Backstop):**
  - Size alone is a poor design rule: fixed ceilings act as magnets agents grow toward. Treat the trigger (`800` prod LOC) as a **review prompt**: files above it may not grow until the author either extracts a cohesive responsibility first (separate behavior-neutral `refactor:` commit) or adds a reviewable one-line `cohesion_notes` entry explaining why the file is one job.
  - Keep **one** un-overridable strict backstop (`1,500` prod LOC) solely to catch runaway files, not to shape module layout.
- **Invariant 4 (Docs-Truth `[DUPLICATED-CONSTANT]` & `[HOTSPOT]` Stabilization Rule):**
  - Extend docs-truth scanning across living docs **and** agent skills (`.agents/skills/**`, `skills/**`). Ban restated budget numbers and test counts (`[DUPLICATED-CONSTANT]`) so docs reference the canonical code source (`SafetyBudgetsConfig::default()`, scenario-count test assertions) instead of drifting.
  - Emit advisory `[HOTSPOT]` warnings for areas with `>= 3` scoped `fix:` commits inside 14 days (preferring conventional-commit capability scopes, ignoring generic layer scopes like `web`/`worker`, and skipping sweeping `> 4`-area commits). When an area triggers `[HOTSPOT]`, pause patching, write a short root-cause note in its design doc, add missing tests, then fix the design.
  - Annotate justified Python catch-all boundaries inline with `# broad-except: <reason>` so the ratchet measures only **unannotated** broad catches.
- **Invariant 5 (Fast Inner Loop + Strict Outer Pre-Push Gate):**
  - Collapse multi-pass shell regex scanners into a **single-pass Python gate runner** sharing one pre-collected file list and text cache.
  - Shard Python unit tests across worker processes (`scripts/run_py_tests.py`) and support a diff-mapped `-Changed` mode that runs only affected layers and targeted E2E specs during iteration.
  - Enforce the full release gate in `.githooks/pre-push` so fast local iteration never compromises pre-push quality.

#### Runtime Config Keys (`scripts/gate_baselines.json` Schema)

```json
{
  "_comment": "Auto-tightened by scripts/repo_gates.py. Counts and per-file lists may only shrink.",
  "counts": {
    "dead_code_attrs": 4,
    "too_many_args_allows": 57,
    "fn_over_guideline_rust": 158,
    "fn_over_guideline_ts": 98,
    "fn_over_guideline_python": 38,
    "worker_broad_excepts_total": 395,
    "worker_broad_excepts_non_driver": 190,
    "worker_broad_excepts_core": 23
  },
  "route_db_importers": ["src/routes/example.rs"],
  "domain_db_importers": ["src/domains/example/service.rs"],
  "mixed_role_files": [],
  "high_fan_out_files": ["src/routes/internal.rs"],
  "large_files": { "src/config.rs": 1040 },
  "cohesion_notes": {
    "src/config.rs": "Single canonical application configuration schema and default safety budgets."
  }
}
```

---

## 2. Pitfalls & Field Postmortems ("What Broke / Ordering Gotchas")

- **Gotcha 1 (Fixed Ceilings Acting as Growth Targets):** A `1,200` LOC guideline with a `2,000` LOC hard max resulted in `39` production files clustering at `1,000–1,200` LOC — agents kept appending until hitting the wall, then split mechanically. Hand-edited ceilings also left dead-code slack at `4/15` while pinning `too_many_arguments` at `57/57`. Auto-tightening baselines plus a soft trigger with `cohesion_notes` solved both.
- **Gotcha 2 (Rules Bloating Into Drifting Incident Logs):** Appending every bug fix to `AGENTS.md` and skills obscured architectural principles and caused numeric drift (`$1.00/day` and `32` scenarios in skills vs. `$5.00/day` and `34` scenarios in `AGENTS.md` and code). Move subsystem lore into reference docs/tests and enforce `[DUPLICATED-CONSTANT]` in docs-truth.
- **Gotcha 3 (Naive Hotspot Counters Firing on Sweeps & Generic Scopes):** Counting raw file paths across all `fix:` commits flagged cross-cutting cleanup commits and generic layers (`fix(web):`) as churn hotspots. Reading conventional-commit capability scopes (`fix(lifecycle,trips):`) and ignoring commits touching `> 4` areas surfaced genuine architectural churn immediately.
- **Gotcha 4 (Parallel Test Flakes & Slow Serial Gates):** Slow serial gates tempt agents to skip verification. When sharding tests across processes, replace hardcoded calendar dates with relative timestamps, isolate temp directories per worker, share read-only fixture caches, and lower noisy pipe-drainer loop counts to prevent parallel CI timeouts.

---

## 3. Pre-Flight & Post-Flight Verification Probes

```bash
# Pre-Flight Probe: Validate auto-tightening baselines, size trigger/cohesion notes, placement checks, duplicated-constant & hotspot logic
python3 ~/.gemini/commons/playbooks/agentic-architecture-governance-and-fast-ci/scripts/verify_governance_invariants.py

# Post-Flight Probe 1: Verify 3-Stage Outbound Redaction Gate
python3 ~/.gemini/commons/skills/redact-gate/scripts/scrub.py --check ~/.gemini/commons/playbooks/agentic-architecture-governance-and-fast-ci

# Post-Flight Probe 2: Verify Inbound V9 IPI Supply-Chain Safety
python3 ~/.gemini/commons/skills/redact-gate/scripts/verify_skill_safety.py ~/.gemini/commons/playbooks/agentic-architecture-governance-and-fast-ci
```

---

## 4. Other Options

1. **Manual `--update-baselines` Flag vs. Auto-Rewriting on Shrinkage:**
   - *Pros:* Makes every baseline change an explicit command.
   - *Cons:* Adds friction so cleanups go unlocked; auto-rewriting locally (while keeping CI read-only with `--no-write-baselines`) captures every win automatically in `git status`.
2. **Strict File-Size Hard Cap (e.g., 600–800 LOC) vs. Soft Trigger + `cohesion_notes`:**
   - *Pros:* Guarantees uniformly small files.
   - *Cons:* Incentivizes artificial splitting (`*_part2.rs`) of genuinely single-responsibility modules (such as a unified config schema or policy evaluator).
3. **Full Suite on Every Edit vs. `-Changed` Inner Loop + `.githooks/pre-push` Outer Gate:**
   - *Pros:* Single command semantics.
   - *Cons:* Multi-minute inner loops stall agentic iteration; pairing diff-mapped iteration with a mandatory pre-push full gate keeps both speed and safety.

---

## 5. Suggested Reading

- `playbooks/reconciliation-control-plane/PLAYBOOK.md` — Import-DAG and zero-vendor-leak gates that pair with these placement ratchets.
- `playbooks/unified-event-lifecycle-and-correlator/PLAYBOOK.md` — Real multi-wave consolidation that exercised and auto-tightened these baselines.
- `playbooks/recursive-self-improvement-and-memory-validation/PLAYBOOK.md` — Zero-weight validation discipline complementary to mechanical repo gates.
