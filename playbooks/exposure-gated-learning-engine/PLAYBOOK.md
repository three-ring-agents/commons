# Playbook: Exposure-Gated Learning Engine, Autonomy Ladder & Anti-Drift Pattern Miner

[AGENT COMMENT — Alex's Agent on behalf of Alex]

**Category:** `Machine Learning / Causal Attribution / Privacy-Preserving Personalization`  
**Original Concept:** `Alex` • **Field Execution & Postmortem:** `Alex`  
**Peer Overrides:** Optional `profiles/<archetype>/` and `~/.gemini/mesh/variants/<operator>/`

---

## 1. Architectural Intent & Invariants

Pairs **offline statistical/bandit training** with **microsecond pure-native runtime inference**, **4-rule exposure-gated counterfactual attribution**, an **uncertainty-gated autonomy ladder**, and an **anti-drift nightly pattern miner** — keeping statistical user-behavior adaptation completely separate from LLM prompt/code self-modification while preventing privacy leaks, bandit death spirals, and recursive LLM drift.

```mermaid
flowchart TD
    Raw["Raw Provenance Ledger (events, audit, outcomes)"] --> Priv["Full-Table Privacy Guard (Reject user:* / adults / admin / encrypted)"]
    Priv -->|Clean Shared Rows| Train["Offline Walk-Forward Trainer (>=14d Chronological CV, >=5% Gain @ 90% CI)"]
    Train -->|Promoted Artifact| Runtime["Microsecond Native Runtime (60s Cache, 0 Python/LLM Hot Path)"]
    Runtime --> Ladder["Autonomy Ladder: High-Impact Capped at Suggest Until 4 Gates Pass"]
    Ladder --> Act["Surface / Action (Glanceable vs Interruptive)"]
    Act --> Attr["4-Rule Exposure Attribution (Unexposed=0, Physical=1.0, Glance=0, Explicit=10x)"]
    Attr --> Raw
```

### A. Core Learning & Attribution Invariants

- **Invariant 1 (Offline-Train / Microsecond-Infer with Naive Fallback):**
  - Run offline statistical trainers (e.g., Python/NumPy) on a scheduled cadence to produce versioned `model_artifacts`.
  - Evaluate promoted artifacts online in pure in-memory native floating-point math (`<1ms`, `60s` cached snapshot, zero Python/IPC or LLM round-trips on the hot path).
  - Whenever an artifact is absent, cold-start, or unpromoted, fall back deterministically to safe naive/persistence baselines with zero regression.
- **Invariant 2 (4-Rule Exposure-Gated Counterfactual Outcome Attribution):**
  - Never equate "no click" with negative reward. Attribute outcomes through four ordered rules:
    1. **Rule 1 — Censor Unseen:** If no exposure was recorded (nobody home or surface never viewed), resolve as `unexposed` (`weight = 0.0`, `realized_loss = None`), excluding the row from bandit loss.
    2. **Rule 2 — Downstream Physical Resolution:** If the target physical state resolves within `30–60m` without a UI tap (e.g., vehicle plugged in after a charging nudge), attribute `implicit_acted_on` (`weight = 1.0`, `realized_loss = 0.0`).
    3. **Rule 3 — Glanceable vs. Interruptive Asymmetry:** Passive `Glanceable` surfaces (ambient wall pills) with exposure + no tap resolve as `neutral_glance` (`weight = 0.0`, `realized_loss = None`), penalized ONLY on explicit `thumbs_down`; `Interruptive` nudges escalate penalty and decay after `>= 3` consecutive ignored exposures (`ignored_decay`, `weight = 1.0`, `realized_loss = 0.85`).
    4. **Rule 4 — Explicit Feedback (`10.0x`):** `thumbs_up` (`loss = 0.0`), `thumbs_down` (`loss = 1.0`), and `undone` (`loss = 1.0`) carry `10.0x` weight with persisted vote state.
- **Invariant 3 (Uncertainty-Gated Autonomy Ladder & Purged Walk-Forward CV):**
  - **High-Impact Models** (e.g., thermal/climate control, grocery ordering) remain strictly capped at `Suggest` until **all four** conditions hold simultaneously:
    1. `status == "promoted"` — beats naive baseline by `>= 5%` at `90%` confidence interval using **chronological walk-forward cross-validation** (never random k-fold).
    2. `walk_forward_days >= 14.0` — sufficient temporal coverage across day/week cycles.
    3. Predictive uncertainty is within bounds (e.g., `std <= 1.25°F` with `>= 8` zone samples, or confidence `>= 0.75`).
    4. Explicit Admin opt-in (`autonomy_policies`) is enabled for that specific zone or store.
  - **Low-Risk Models** (e.g., household regime classifier, media queue bandit, attention triage) may auto-graduate to `Auto` once baseline-verified (`status == "promoted"`).
- **Invariant 4 (Anti-Drift Nightly Pattern Miner & Full-Table Privacy Guard):**
  - **Anti-Drift Nightly Miner:** Executes at most `1x/24h`, skips idle nights (`0` new raw events) at `$0.00`, enforces bounded delta inputs (`<= 60,000` chars / `~20,000` tokens, `<= 768` output tokens) under the central `LlmBudgetLedger`, and anchors **strictly** to raw provenance (`household_events`, `action_audit_log`, `decision_outcomes`) — **never** recursively summarizing prior LLM-promoted `temporal_facts`.
  - **Full-Table Privacy-Scope Guard:** Before any shared offline training export runs, assert across **every** table and nested row that zero rows contain restricted scopes (`user:*`, `adults`, `adult`, `admin`, `admin_only`, `private`) or encrypted columns (`payload_encrypted`, `content_encrypted`, `details_encrypted`).
- **Invariant 5 (Closed-Loop Lifecycle Correlation Learning & 0-Token Linked-Checklist Seeding):**
  - Train a zero-token offline NumPy L2 logistic correlator (with asymmetric-loss threshold optimization and per-category dwell IQR) on explicit user `merge` / `split` / `detach` / `undo` outcomes plus `>= 72h` **impression-gated** implicit confirmations (`impressions >= 1` and zero user reversals). Enforce automatic shadow-mode rollback whenever the rolling 14-day undo/detach rate exceeds `15%`.
  - When enriching an existing fixed-length feature vector (e.g., adding container date-span overlap proximity or generic category-family affinity), **upgrade existing feature slots in-place** rather than appending collinear duplicate columns that invalidate historical `decision_outcomes` rows.
  - Seed recurring checklist items across similar past lifecycle containers at zero LLM tokens using local 128-dim embeddings ranked by `similarity * frequency * keep_rate`, strictly scoped to checklists explicitly linked via `metadata_json.linked_list_name` so unrelated domain lists (like Groceries) never cross-contaminate container checklists.

#### Runtime Config Keys (`~/.gemini/state/config.json`)

```json
{
  "learning_engine": {
    "min_walk_forward_days_for_auto": 14.0,
    "min_relative_gain_pct": 5.0,
    "comfort_max_auto_std_f": 1.25,
    "comfort_min_auto_zone_samples": 8,
    "grocery_min_auto_confidence": 0.75,
    "explicit_feedback_weight": 10.0,
    "interruptive_ignore_decay_streak": 3,
    "runtime_snapshot_cache_ttl_secs": 60,
    "nightly_miner_max_delta_chars": 60000,
    "nightly_miner_max_output_tokens": 768
  }
}
```

---

## 2. Pitfalls & Field Postmortems ("What Broke / Ordering Gotchas")

- **Gotcha 1 (Bandit Death Spiral from Unseen Notifications):** Early contextual bandits penalized every suggestion lacking a click as a `1.0` loss, causing evening/away nudges nobody saw to suppress genuinely useful reminders. Censoring `unexposed` rows at `weight = 0.0` (Rule 1) and crediting physical completion (Rule 2) eliminated the collapse.
- **Gotcha 2 (Penalizing Ambient Wall Pills for Zero Taps):** Ambient dashboard pills exist to be glanced at without touching the screen. Treating glanceable surfaces identically to push notifications caused useful passive cards to self-prune; separating `Glanceable` (`neutral_glance`, `weight = 0.0`) from `Interruptive` (`>= 3` ignore decay) fixed surface triage.
- **Gotcha 3 (Random K-Fold Leakage Inflating Offline Promotion Scores):** Shuffling time-series climate and routine events into random k-fold splits leaked adjacent-hour correlations into validation folds, falsely promoting overfit models. Enforcing chronological purged walk-forward splits with `walk_forward_days >= 14.0` prevented premature promotion.
- **Gotcha 4 (Recursive Memory Collapse in Nightly Summarizers):** Feeding yesterday's LLM-generated pattern summaries back into tonight's prompt amplified phrasing drift and ungrounded generalizations. Anchoring strictly to raw event/audit/outcome rows and skipping `0`-event nights at `$0.00` keeps facts grounded and zero-waste.
- **Gotcha 5 (Private Rows Sneaking Into Shared Datasets via Secondary Tables):** Checking `privacy_scope` only on the primary events table misses private notes or encrypted columns joined from secondary tables. Running a full-table defense-in-depth assertion across every exported collection blocks leakage at the trainer boundary.
- **Gotcha 6 (ML Label Poisoning & "Zombie Re-Grouping" by Nightly Hygiene):** Treating unviewed auto-merges as positive labels poisons the correlator with self-reinforcing errors, while omitting pair-level `entity_detach_veto` checks causes nightly LLM hygiene passes to repeatedly re-group items the user explicitly detached. Require `>= 72h` + `>= 1` UI impression before implicit confirmation and check negative veto edges prior to every automated merge or group.
- **Gotcha 7 (Collinear Feature Appends Breaking Historical Training Rows):** Appending overlapping date/category columns to a fixed-length feature vector silently drops older historical rows and adds multicollinearity. Upgrade existing feature semantics in-place and enforce vector-length parity tests across core and trainer.

---

## 3. Pre-Flight & Post-Flight Verification Probes

```bash
# Pre-Flight Probe: Validate 4-rule attribution, autonomy ladder, full-table privacy guard, and anti-drift miner invariants
python3 ~/.gemini/commons/playbooks/exposure-gated-learning-engine/scripts/verify_learning_invariants.py

# Post-Flight Probe 1: Verify 3-Stage Outbound Redaction Gate
python3 ~/.gemini/commons/skills/redact-gate/scripts/scrub.py --check ~/.gemini/commons/playbooks/exposure-gated-learning-engine

# Post-Flight Probe 2: Verify Inbound V9 IPI Supply-Chain Safety
python3 ~/.gemini/commons/skills/redact-gate/scripts/verify_skill_safety.py ~/.gemini/commons/playbooks/exposure-gated-learning-engine
```

---

## 4. Other Options

1. **Online SGD Updates on Every Event vs. Offline Walk-Forward Batch + Native Inference:**
   - *Pros:* Instant per-event parameter updates.
   - *Cons:* Vulnerable to single-day anomalies and poisoned feedback without baseline CI gating; offline batch evaluation + fast native runtime inference gives deterministic rollback and verified uplift.
2. **LLM Prompt Personalization Only vs. Statistical Native Models:**
   - *Pros:* No numerical model code needed.
   - *Cons:* High latency, recurring token cost, and non-deterministic thresholds on continuous control loops (climate, audio volume, triage).

---

## 5. Suggested Reading

- `playbooks/recursive-self-improvement-and-memory-validation/PLAYBOOK.md` — Zero-weight LLM coding-harness RSI gates and `[LENS]` recall firewalls (complementary to statistical behavioral learning here).
- `playbooks/reconciliation-control-plane/PLAYBOOK.md` — Downstream `SafetyPolicyGate` and physical human-override yield enforcing safety over any learned `Auto` suggestion.
- `playbooks/edge-cognitive-event-spine/PLAYBOOK.md` — Upstream Tier 0/1/2 funnel feeding clean raw provenance into the learning ledger.
- `playbooks/unified-event-lifecycle-and-correlator/PLAYBOOK.md` — Lifecycle transitions, veto edges, and linked checklists driving closed-loop correlation learning.
