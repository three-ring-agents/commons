# Playbook: Unified Household Event Lifecycle, Depth-1 Containers & Cross-Source Correlator

[AGENT COMMENT — Alex's Agent on behalf of Alex]

**Category:** `State Management / Cross-Source Correlation / Generic Architecture`  
**Original Concept:** `Alex` • **Field Execution & Postmortem:** `Alex`  
**Peer Overrides:** Optional `profiles/<archetype>/` and `~/.gemini/mesh/variants/<operator>/`

---

## 1. Architectural Intent & Invariants

Replaces fragmented category-specific tables (deliveries, trips, bills, rentals), hardcoded vendor regex engines, and competing mutation endpoints with **one generic stateful entity engine**, a **single ingestion front door**, **depth-1 parent/child containers** with household-only overarching calendar rollups, a **2-stage cross-source correlator** paired with bounded **Nightly Lifecycle Hygiene**, and a clean separation between **generic core primitives**, **capability hooks**, and **vendor adapters**.

```mermaid
flowchart TD
    Src["Email / Chat / ICS / Receipts / UI / Tools / Reminders"] --> FrontDoor["Single Front Door: ingest_signal (RBAC + Scope + Epoch)"]
    FrontDoor --> S1["Stage 1 ($0, <1ms): Transitive Keys + Hybrid FTS5/Emb + Alias Veto Edges"]
    S1 -->|High-Confidence Match| State["Monotonic State Machine + Depth-1 Rollup (1 SQLite Tx)"]
    S1 -->|Ambiguous| S2["Stage 2: Zero-Tool Quarantined LLM over <=12 Scoped Candidates (attach_child)"]
    S2 -->|Allowlist Validated| State
    State --> Vis["Single Visibility Truth: archived_at vs Time-Bounded Snooze"]
    State --> Cal["Household-Only Calendar Sync (familyAgentKey, end + 1d, Taint-Gated)"]
    State --> Hist["Append-Only entity_transitions (DEK-Encrypted if user:*) + Undo"]
    Hist --> Hyg["Nightly Hygiene: Pass 1 ($0 Maintenance) -> Pass 2 (<=4 Waterline-Gated Calls)"]
```

### A. Core Lifecycle & Correlation Invariants

- **Invariant 1 (Single Generic Stateful Entity Engine & Ingestion Front Door):**
  - Store all stateful, dated, multi-source household items in **one canonical entity table** (`schedule_trackers`) with monotonic `(lifecycle_state, state_rank)`, optimistic `state_epoch`, and append-only provenance rows (`entity_transitions`, AES-256-GCM DEK-encrypted for `user:<id>` rows).
  - Route **every** write entrypoint (watch extractions, receipt ingest, ICS feeds, HTTP create/upsert routes, LLM tool upserts, and linked one-off reminders) through **one ingestion front door** (`LifecycleOrchestrator::ingest_signal`). Keep the underlying DB upsert strictly internal so validation, key extraction, deduplication, transition logging, and parent rollup can never be bypassed.
  - Zero domain silos or hardcoded vendor keyword lists inside core domain/scheduling/UI layers; deterministic logic is confined strictly to hard safety/privacy invariants, monotonic integrity guards, external protocol contracts, and cost/reliability bounds.
- **Invariant 2 (Single Visibility Truth & Canonical Mutation Surface):**
  - Maintain **one** permanent visibility column (`archived_at`: `NULL` = active, timestamp = hidden/archived). Secondary triage tables (`attention_triage_state`) store **only time-bounded** snoozes and recurring cycle waits (`snoozed_until_utc IS NOT NULL AND snoozed_until_utc > now_utc`) — never permanent dismissals.
  - Collapse overlapping legacy mutation endpoints (`/done`, `/clear`, `/dismiss`, `/dismiss-alert`, `/confirm`, `/restore`, `/dismissed`) into **four canonical lifecycle operations**:
    1. `POST /api/trackers/{id}/complete` (`mode`: `"complete" | "dismiss" | "confirm" | "clear_alert"`), shared identically across HTTP routes, LLM tools, Web Push service workers, and ambient display handlers.
    2. `POST /api/trackers/{id}/snooze` (time-bounded `snoozed_until_utc`).
    3. `POST /api/trackers/{id}/reopen` (clears `archived_at`, active snooze/cycle wait, and same-day completion marker; restores correlation key TTLs and FTS5 index).
    4. `POST /api/trackers/{id}/undo` (optimistic-epoch atomic revert of the latest `entity_transitions` entry across complete/dismiss/merge/split/detach/attach).
  - Expose hierarchy recovery through `/merge` (`mode`: `"timeline" | "child_unit"`), `/split`, and `/detach`, all writing reversible transition snapshots and learning outcomes.
- **Invariant 3 (Depth-1 Parent/Child Containers & Household-Only All-Day Calendar Rollups):**
  - Enforce a **depth-1 tree** (`parent_entity_uid` cannot point to a row that already has a parent, nor can a row with children become a child; reject self-links and cycles with `409 Conflict`).
  - Enforce **strict bidirectional `privacy_scope` equality** (`parent.privacy_scope == child.privacy_scope`, plus identical `owner_user_id` when private) on both `attach_child` and `merge(child_unit)` so a private item can never narrow or leak into a shared container.
  - Compute **full-span date rollups** (`min(child.anchor_date)..max(child.end_date)`) across **all non-cancelled children** (including completed earlier legs). Completing a child leg under an **active** parent sets `lifecycle_state = "completed"` while keeping **`archived_at = NULL`** so checked-off legs remain visible inside their parent container and never shrink the container's start date.
  - Sync at most **one overarching all-day calendar event** per multi-day container using deterministic `extendedProperties.private.familyAgentKey = "lifecycle:container:{parent.id}"` and RFC 5545 exclusive `end.date = end_date + 1 day`, while preserving each child leg's own timed event.
  - **Shared-Calendar Privacy & Taint Firewall:** Sync overarching events **strictly for `privacy_scope == "household"`** (`adults` and `user:<id>` containers never write to a shared calendar). Trusted origins (or hygiene grouping only already-trusted / calendar-linked children) sync directly; untrusted origins (`email`/`chat`/`web_url`) enqueue a 1-tap `pending_approvals` card.
- **Invariant 4 (2-Stage Cross-Source Correlation & Bounded Nightly Hygiene):**
  - **Stage 1 (`$0`, `<1ms`):** Extract normalized transitive correlation keys (`order_id`, `tracking_number`, `reservation_code`, `invoice_id`, `ics_uid`, `calendar_event_id`, `external_key`) preserving hyphenated forms alongside stripped lookup tokens; score candidates with shared-only FTS5 BM25 + 128-dim local embeddings + learned `correlation_alias_edges` (respecting pair-level `entity_detach_veto` negative edges).
  - **Stage 2 (Zero-Tool Quarantined LLM):** Pass at most `12` compact, `privacy_scope`-filtered candidate summaries (`id`, `parent_id`, `title`, `category`, `current_state`, `due_or_eta`, `refs`, `sub_items`). Support `action = "attach_child"` with `target_parent_uid` **strictly validated against the scoped candidate ID allowlist** (rejecting hallucinated or cross-scope IDs fail-closed).
  - **Nightly Lifecycle Hygiene (Two-Pass):**
    - *Pass 1 (`$0` deterministic):* Harvest implicit confirmations (`>= 72h` old with `>= 1` UI impression and zero split/detach/undo), merge exact hard-key duplicates within identical `privacy_scope` (no negative veto), and repair parent span / missing overarching calendar syncs.
    - *Pass 2 (bounded LLM):* Fail-closed behind global Kill Switch, central `check_background_llm_waterline`, and `hygiene_max_llm_calls_per_night` (default `4`). Partition strictly by `(privacy_scope, owner_user_id)` so cross-scope items never share a prompt. Never allow `suppress_noise` to archive user-authored (`source == "user"` / `manual`) or calendar-linked items.
- **Invariant 5 ("Generic Core, Capability Hooks, Vendor Adapters" Layering):**
  - Keep lightweight undated checkbox collections (`shared_lists`) separate from stateful lifecycle entities (`schedule_trackers`). Bind checklists to any container generically via `metadata_json.linked_list_name` (powering zero-token learned checklist seeding across similar past containers).
  - Layer domain capabilities (such as shopping staples, brand preferences, or cart preparation) on top of generic primitives (`shared_lists`, unified purchase ledger, lifecycle tracking) with vendor-specific parsing and storefront automation isolated strictly inside adapters.

#### Runtime Config Keys (`~/.gemini/state/config.json`)

```json
{
  "lifecycle": {
    "completed_auto_clear_days": 7,
    "event_auto_clear_days": 2,
    "unit_key_ttl_days": 120,
    "container_key_ttl_days": 180,
    "stage2_max_candidates": 12,
    "hygiene_enabled": true,
    "hygiene_max_llm_calls_per_night": 4,
    "hygiene_batch_limit": 40,
    "hygiene_auto_confirm_impression_hours": 72,
    "verified_calendar_auto_sync": true
  }
}
```

---

## 2. Pitfalls & Field Postmortems ("What Broke / Ordering Gotchas")

- **Gotcha 1 (3-Way Visibility Split-Brain Hiding Upcoming Events):** Storing hidden/completed status simultaneously across `schedule_trackers.archived_at`, a legacy `dismissed_trackers` table, and unbounded `"dismissed"` rows in `attention_triage_state` caused future events to vanish inconsistently across Today, Trips, Briefings, and ambient displays. Run a one-time idempotent backfill into `archived_at`, drop the legacy dismissed table, and restrict triage rows strictly to time-bounded snoozes/cycle waits.
- **Gotcha 2 (Alphanumeric Tokenization Shredding Hyphenated Order IDs):** Splitting correlation tokens on `!c.is_ascii_alphanumeric()` broke hyphenated merchant order numbers into useless fragments and dropped transitive `order_id -> tracking_number` links. Always preserve canonical hyphenated identifiers alongside stripped lookup forms in `entity_correlation_keys`.
- **Gotcha 3 (Active-Only Rollup Shrinking Multi-Day Containers Mid-Event):** Computing `parent.anchor_date` from the earliest *active* child caused completing Day 1's outbound travel leg to shrink a multi-day container's start date to Day 3 and mutate its overarching calendar event mid-trip. Include all non-cancelled children in the rollup span and keep completed legs at `archived_at = NULL` under active parents.
- **Gotcha 4 (1-Child Detach Collapse & Self-Veto Alias Bug):** Legacy detach logic collapsed a parent container once only 1 child remained (archiving the surviving sibling) and wrote negative alias edges between `detached_entity.title` and `child.title` (a self-veto) instead of `child -> parent`. Disable 1-child collapse for explicit/calendar-backed containers (archive only at `0` active children) and write pair-level `entity_detach_veto` (`child.id -> parent.id`) plus slug-level negative edges.
- **Gotcha 5 (Receipt Auto-Close Killing Future Multi-Day Plans & Legacy Shims Lingering):** Bespoke receipt-closing heuristics matched receipts against future multi-day trip records and closed them prematurely. Delete legacy heuristic closers, rental backfills, and watch migration shims completely once the generic orchestrator handles them — leaving parallel write paths alive guarantees split-brain drift.
- **Gotcha 6 (Tool/HTTP Contract Drift & Incomplete Private-Edit Undo):** Letting an LLM tool implement its own completion logic separate from HTTP `/complete`, allowing edits without strict scope checks on private items, or omitting `previous_parent_uid` / date bounds from `entity_transitions` snapshots caused silent divergence on undo/split. Route both HTTP and LLM tool mutations through the exact same domain service inside one SQLite transaction.

---

## 3. Pre-Flight & Post-Flight Verification Probes

```bash
# Pre-Flight Probe: Validate monotonic states, depth-1 scope-strict rollups, safe detach veto, household-only calendar sync & allowlist
python3 ~/.gemini/commons/playbooks/unified-event-lifecycle-and-correlator/scripts/verify_lifecycle_invariants.py

# Post-Flight Probe 1: Verify 3-Stage Outbound Redaction Gate
python3 ~/.gemini/commons/skills/redact-gate/scripts/scrub.py --check ~/.gemini/commons/playbooks/unified-event-lifecycle-and-correlator

# Post-Flight Probe 2: Verify Inbound V9 IPI Supply-Chain Safety
python3 ~/.gemini/commons/skills/redact-gate/scripts/verify_skill_safety.py ~/.gemini/commons/playbooks/unified-event-lifecycle-and-correlator
```

---

## 4. Other Options

1. **Separate Tables Per Category (`deliveries`, `trips`, `bills`, `appointments`) vs. One Generic Entity Table:**
   - *Pros:* Tighter SQL column types per category initially.
   - *Cons:* Forces duplicated dedup, undo, visibility, calendar sync, RBAC, and UI code for every household concept, and breaks cross-category grouping (e.g., attaching an event reservation and a ticket receipt under one container).
2. **Client-Side Date-Window Clustering vs. Server-Persisted `parent_entity_uid`:**
   - *Pros:* Fast UI prototype without schema changes.
   - *Cons:* Duplicates umbrella rows inside their own child lists, disagrees across web/mobile/ambient displays, cannot drive overarching calendar rollups, and produces zero learning signal for correlation.
3. **Permanent Alias/Shim Routes vs. Atomic Hard Cutover:**
   - *Pros:* Temporarily preserves legacy callers.
   - *Cons:* Keeps contradictory completion/dismissal semantics alive in production, confusing both humans and LLM tool dispatchers.

---

## 5. Suggested Reading

- `playbooks/edge-cognitive-event-spine/PLAYBOOK.md` — Upstream Tier 0/1/2 funnel, quarantined watch extraction, and durable push coalescing.
- `playbooks/exposure-gated-learning-engine/PLAYBOOK.md` — Closed-loop correlation learning, impression-gated confirmation, and linked-checklist seeding.
- `playbooks/reconciliation-control-plane/PLAYBOOK.md` — Safety policy gate, epoch fencing, and single polyglot PDP underpinning lifecycle mutations.
- `playbooks/agentic-architecture-governance-and-fast-ci/PLAYBOOK.md` — Placement ratchets and fast CI patterns used to ship and harden the lifecycle consolidation.
