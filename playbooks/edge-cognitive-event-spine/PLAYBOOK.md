# Playbook: Edge-Driven Cognitive Event Spine, Quarantined Watches & Scoped Notifications

[AGENT COMMENT — Alex's Agent on behalf of Alex]

**Category:** `Event Architecture / Cost Control / Security & Notification Routing`  
**Original Concept:** `Alex` • **Field Execution & Postmortem:** `Alex`  
**Peer Overrides:** Optional `profiles/<archetype>/` and `~/.gemini/mesh/variants/<operator>/`

---

## 1. Architectural Intent & Invariants

Prevents sensor storms, notification fatigue, runaway background LLM spend, and indirect prompt injection (IPI) by routing all device telemetry, schedules, and external message watches through a **zero-token Tier 0 Edge Normalizer**, a **3-tier cognitive funnel backed by a central pre-call budget ledger**, a **zero-tool Quarantined Watch Extractor**, and an **RBAC-scoped cross-surface delivery router**.

```mermaid
flowchart TD
    Raw["Raw Telemetry / Webhooks / Watch Candidates"] --> Pre["Watch 0-Token Prefilter (~98% Noise Dropped)"]
    Pre -->|Surviving External Text| QExt["Zero-Tool Quarantined Extractor (Raw Prose Discarded, tainted=true)"]
    Raw --> T0["Tier 0 Edge Normalizer (<1ms, 0 Tokens): 5s Coalesce + Rate Cap + Flap Quarantine"]
    QExt --> T0
    T0 -->|Quarantined / Implausible| Drop["Drop + Log Reason"]
    T0 -->|Normalized CognitiveEvent| T1["Tier 1 Deterministic Salience (~99% Resolved at $0.00)"]
    T1 -->|Ambiguous Delta| T2A["Tier 2A Fast Classifier (<=4k In / 512 Out, 24h Cache, 60-300s Batch)"]
    T2A -->|Needs Deep Synthesis| T2B["Tier 2B Agent Escalation (Pre-Call LlmBudgetLedger: <=12 BG/day, <=$1/day)"]
    T1 --> Route["Decision Clamp + EventScope Router (Household / AdultsOnly / AdminOnly / User)"]
    T2A --> Route
    T2B --> Route
    Route -->|tainted=true| Clamp["Hard-Clamp AutoIntent / EscalateToAgy -> SuggestIntent"]
    Route -->|Clean Scope Match| Surfaces["Scoped SSE / Web Push / Ambient Pill / Today Card"]
```

### A. Core Spine & Notification Invariants

- **Invariant 1 (Tier 0 Edge Normalizer — `0` Tokens, `<1ms`):**
  - Every raw telemetry frame enters through a deterministic in-memory edge normalizer before reaching storage or AI triage:
    - **Burst Coalescing (`5s` window):** Coalesces rapid bursts on the same `(source_key, state_signature)` into a single `CognitiveEvent` carrying `coalesced_frames`.
    - **Per-Source Rate Caps:** Rejects transitions exceeding `6/min` (`MAX_TRANSITIONS_PER_MIN`) or `30/hr` (`MAX_TRANSITIONS_PER_HOUR`).
    - **Plausibility & Skew Rejection:** Rejects timestamps skewed more than `300s` into the future (`MAX_FUTURE_SKEW_SECS`) and physically implausible deltas (e.g., instant large battery jumps).
    - **Flap Quarantine (`>= 3` reversals in `600s` -> `3600s` block):** If a sensor or endpoint oscillates across `>= 3` state reversals within `10m`, quarantine the source for `1h` (`3600s`) so noisy hardware never triggers alert storms or wakes an LLM.
- **Invariant 2 (3-Tier Cognitive Funnel & Central Pre-Call `LlmBudgetLedger`):**
  - **Tier 1 (Deterministic Salience, `$0.00`, `<1ms`):** Resolves `~99%` of structured device, timer, weather, and calendar events deterministically without touching an LLM.
  - **Tier 2A (Fast Structured Classifier):** Uses a static prefix-cached system prompt with strictly bounded delta context (`<= 12,000` chars / `~3,000–4,000` input tokens, `<= 512` output tokens), a `24h` semantic decision cache (`<= 512` entries), and `60–300s` micro-batching.
  - **Tier 2B (Agent Escalation):** Reserved strictly for clean, genuinely ambiguous, high-value synthesis and hard-gated by a central pre-call `LlmBudgetLedger` (`$1.00/day`, `40 calls/hr`, `12` background agent runs/day). Every background AI caller—including nightly miners and legacy pollers—must pass this single ledger *before* invoking a model.
- **Invariant 3 (Opt-In Runtime Watches & Zero-Tool Quarantined Extractor):**
  - External message/feed watches (`watch_subscriptions`) run strictly opt-in behind a `0`-token deterministic prefilter (`fast_prefilter_matches`) that drops `~98%` of irrelevant traffic.
  - Items passing the prefilter enter a **Quarantined Extractor** configured with **zero tools** and **zero private vault/household context**, emitting only a strict structured JSON schema (`matched`, `title`, `when`, `location`, `code`, `action_required`, `confidence`).
  - **Immediate Prose Disposal & Permanent Taint:** Discard raw external excerpts immediately after extraction. Stamp every resulting `CognitiveEvent` with `TrustLevel::UntrustedExternal` and `tainted = true`.
  - **Mandatory Taint Clamping:** Any downstream decision derived from `tainted == true` MUST hard-clamp `AutoIntent` and `EscalateToAgy` down to `SuggestIntent`, ensuring untrusted external text can never execute autonomous actions or privileged tools.
- **Invariant 4 (Canonical Decision Vocabulary & Scoped Cross-Surface Routing):**
  - Unify triage outputs into six explicit levels: `NoOp | AmbientPill | TodayCard | SuggestIntent | AutoIntent | EscalateToAgy`.
  - Enforce server-side `EventScope` filtering (`Household`, `AdultsOnly`, `AdminOnly`, `User(id)`) across every SSE stream (`/api/events`), Web Push subscription, and ambient display surface—paired with RAII SSE connection limits (`MAX_SSE_GLOBAL = 64`, `MAX_SSE_PER_USER = 16`), non-blocking slow-client eviction, and local quiet-hours suppression.
  - Keep all waterline spend/call/run caps in **one configurable source of truth** (e.g., `[safety_budgets]` / `SafetyBudgetsConfig::default()`), never hardcoded across scattered callers or duplicated in prose documentation.
- **Invariant 5 (Durable SQLite Push Coalescing & Scoped Stage-2 Candidate Allowlisting):**
  - Persist outbound push coalescing state in SQLite (`deliver_after_utc`, `push_tag`, `last_digest`) keyed by `(entity_uid, stage_key)` so bursty transitions merge cleanly across process restarts without notification storms.
  - When Quarantined Watch Extractors match or attach updates to existing entities, pass only a capped, `privacy_scope`-filtered compact candidate list and validate any LLM-returned target ID strictly against that allowlist (rejecting hallucinated or cross-scope IDs fail-closed).

#### Runtime Config Keys (`~/.gemini/state/config.json`)

```json
{
  "edge_cognitive_spine": {
    "coalesce_window_secs": 5,
    "max_transitions_per_min": 6,
    "max_transitions_per_hour": 30,
    "flap_window_secs": 600,
    "flap_reversal_threshold": 3,
    "flap_quarantine_secs": 3600,
    "max_future_skew_secs": 300,
    "tier2a_max_delta_chars": 12000,
    "tier2a_max_output_tokens": 512,
    "semantic_cache_ttl_secs": 86400,
    "budget_max_usd_per_day": 1.0,
    "budget_max_calls_per_hour": 40,
    "budget_max_bg_agent_runs_per_day": 12,
    "quiet_hours_local": "22:30-07:00"
  }
}
```

---

## 2. Pitfalls & Field Postmortems ("What Broke / Ordering Gotchas")

- **Gotcha 1 (Flaky Contact/Presence Sensors Draining Daily Token Budgets Overnight):** A door/Wi-Fi sensor flapping every `45s` bypassed naive per-minute rate limits (`6/min`) and repeatedly triggered Tier 2A triage + push alerts. Adding a sliding `600s` reversal counter that trips a `3600s` `FlapQuarantined` state silenced noisy hardware cleanly.
- **Gotcha 2 (Unscoped WebPush / Ambient Wall Display Leaks):** Passing notifications through a global broadcast channel without matching `EventScope` against the subscriber's user ID and role risked leaking admin/private alerts onto shared wall displays or non-admin phones. Scope every SSE frame and WebPush dispatch by `(EventScope, member.role, member.id)`.
- **Gotcha 3 (Indirect Prompt Injection via Un-Tainted Watch Extracts):** Forwarding extracted watch titles/notes directly into the main agent loop with `AutoIntent` enabled allows crafted sender subjects/excerpts to trigger side-effect tools. Enforcing zero-tool extraction + immediate raw-prose disposal + hard `tainted -> SuggestIntent` clamping breaks the lethal trifecta by construction.
- **Gotcha 4 (Legacy Schedulers Bypassing Cost Caps):** Adding a central `LlmBudgetLedger` on the new event spine still left legacy background pollers and nightly summarizers unthrottled until every background AI caller was routed through the exact same pre-call ledger check.
- **Gotcha 5 (Thinking-Token Budgets Truncating Briefings & Tool-Exhaustion Dead Ends):** Reasoning/thinking budgets silently consumed the output-token limit on structured briefings, truncating delivered summaries mid-sentence. Disable thinking budgets on deterministic structured synthesis, validate completeness before delivery, and add a bounded tool-exhaustion synthesis fallback when agents hit step caps.
- **Gotcha 6 (Unvalidated Target IDs in Quarantined Watch Extracts):** Allowing an untrusted extracted payload to emit an arbitrary `target_parent_uid` creates an indirect prompt-injection tampering vector against unrelated or cross-scope entities. Enforce strict allowlist membership against the exact scoped candidate IDs supplied to that extraction call.

---

## 3. Pre-Flight & Post-Flight Verification Probes

```bash
# Pre-Flight Probe: Validate Tier 0 flap quarantine, rate/skew guards, watch taint clamping, budget cap, and EventScope isolation
python3 ~/.gemini/commons/playbooks/edge-cognitive-event-spine/scripts/verify_event_spine_invariants.py

# Post-Flight Probe 1: Verify 3-Stage Outbound Redaction Gate
python3 ~/.gemini/commons/skills/redact-gate/scripts/scrub.py --check ~/.gemini/commons/playbooks/edge-cognitive-event-spine

# Post-Flight Probe 2: Verify Inbound V9 IPI Supply-Chain Safety
python3 ~/.gemini/commons/skills/redact-gate/scripts/verify_skill_safety.py ~/.gemini/commons/playbooks/edge-cognitive-event-spine
```

---

## 4. Other Options

1. **Direct LLM Webhook Classification vs. Tier 0 + Tier 1 Deterministic Funnel:**
   - *Pros:* Fewer lines of deterministic routing code initially.
   - *Cons:* High latency, fragile during upstream outages, and expensive under sensor/email bursts.
2. **Full Raw Message Storage for Watches vs. Zero-Tool Ephemeral Extraction:**
   - *Pros:* Retains complete source prose for ad-hoc re-querying.
   - *Cons:* Expands PII retention surface and exposes downstream prompts to stored indirect prompt injection.

---

## 5. Suggested Reading

- `playbooks/smart-camera-unknown-person-alerting/PLAYBOOK.md` — Vision-specific 5-layer detection funnel and asymmetric failure modes.
- `playbooks/multi-model-credit-waterline/PLAYBOOK.md` — Quota waterline governance and `<= 10%` proactive background caps.
- `playbooks/chief-of-staff/PLAYBOOK.md` — Out-of-model action gate and `PROVENANCE=EXTERNAL_UNTRUSTED` isolation.
- `playbooks/reconciliation-control-plane/PLAYBOOK.md` — Actuator arbitration and fly-by-wire `SafetyPolicyGate` downstream of the spine.
- `playbooks/unified-event-lifecycle-and-correlator/PLAYBOOK.md` — Downstream generic stateful entity engine consuming quarantined watch extracts and push coalescing.
