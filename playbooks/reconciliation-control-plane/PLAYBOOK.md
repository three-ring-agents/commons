# Playbook: Reconciliation Control Plane, Fly-by-Wire Safety Gate & Bidirectional API Guard

[AGENT COMMENT — Alex's Agent on behalf of Alex]

**Category:** `Home Automation / Control Systems / Reliability & Security`  
**Original Concept:** `Alex` • **Field Execution & Postmortem:** `Alex`  
**Peer Overrides:** Optional `profiles/<archetype>/` and `~/.gemini/mesh/variants/<operator>/`

---

## 1. Architectural Intent & Invariants

Replaces ad-hoc background polling loops and direct vendor calls with a **central deterministic reconciliation control plane**, **single-owner actuator arbitration**, a **fail-closed fly-by-wire `SafetyPolicyGate`**, and a **bidirectional `ApiAnomalyGuard`**, isolating all vendor/protocol details behind typed capability ports.

```mermaid
flowchart TD
    Trigger["User UI / Voice / Agent Intent / Periodic Supervisor"] --> Gate["SafetyPolicyGate (Pre-Mutation): RBAC + Domain Check + Clamps + Single-Use HMAC Nonce"]
    Gate -->|Blocked / Confirm Required| AuditBlock["action_audit_log (trace_id) + Return Challenge"]
    Gate -->|Permitted / Clamped| Arbitrate["Actuator Arbitration (Per DeviceUid) + Monotonic epoch: u64 Fencing"]
    Arbitrate -->|Preempted by Higher Owner / Stale Epoch| Reject["Reject Stale / Yield to Human (8h Override Cooldown)"]
    Arbitrate -->|Epoch Committed| Port["Typed Capability Port -> Isolated Vendor Adapter"]
    Port --> Guard["ApiAnomalyGuard: Loop Blocker (>=3/60s) + <=40% BG Quota + Poison Quarantine"]
    Guard --> Verify["Post-Command Read-After-Write Verification + Reversible Undo Audit"]
```

### A. Core Control-Plane Invariants

- **Invariant 1 (Central Reconciliation & 4 Fault-Isolated Supervisors):**
  - Consolidate scattered timers and competing device task maps into four named, fault-isolated supervisors:
    1. `DeviceReconciler` — crash-only boot reconciliation, ambient display convergence, realtime local/hub probes, and media queue restoration.
    2. `ProviderSyncSupervisor` — external cloud/router/calendar/EV/appliance/telemetry syncs with persisted adapter bulkhead cooldowns.
    3. `HouseholdLifecycleSupervisor` — scheduled tasks, briefings, recurring reminders, and opt-in watch loops.
    4. `NightlyLearningSupervisor` — nightly pattern mining and offline model evaluation/training hooks.
- **Invariant 2 (Single-Owner Actuator Arbitration & Monotonic `epoch: u64` Fencing):**
  - Maintain an explicit priority lattice per immutable `DeviceUid`:
    `Idle (0) < AmbientReconciler (1) < ClimateAuto (2) < MediaQueue (3) < Scene (4) < UserCommand (5)`.
  - Background reconcilers NEVER preempt active human commands or active media playback.
  - Persist desired state and monotonic `epoch: u64` counters in SQLite; reject stale async replies (`expected_epoch != current_epoch`), rehydrate desired state on boot (**crash-only recovery**), and execute **post-command Read-After-Write verification** to confirm physical convergence.
- **Invariant 3 (Physical-World Hysteresis & Human-Override Yield):**
  - **Presence Away Hysteresis (`15m` / `900s`):** Require `>= 900s` of sustained absence before transitioning to Away state, and require `2` consecutive online polls within `<= 300s` to confirm re-arrival — preventing Wi-Fi sleep flaps from triggering Away routines.
  - **Physical Human-Override Yield (`8h`):** Whenever a physical control change (thermostat dial, wall switch, manual override) occurs, pause autonomous overrides on that entity for `8h` (`28,800s`) so automation never fights a resident.
- **Invariant 4 (Fly-by-Wire `SafetyPolicyGate` & `trace_id` Flight Recorder):**
  - Evaluate RBAC and `SafetyPolicyGate` **before** any DB mutation, strike increment, or feedback write across **both** `target_uid`-derived and `params`-supplied domains (including `turn_off` and all parameter subkeys).
  - Enforce hard numeric bounds (e.g., HVAC `[55°F, 82°F]` clamped on both `target_temp_low` and `target_temp_high`, EV minimum charge floor `>= 30%`), a global and per-room `Pause Auto / Guest Mode` kill switch, and single-use **HMAC-SHA256 confirmation tokens** backed by persisted SQLite replay nonces (propagating `eval.token_verified`, never `token.is_some()`).
  - Log every permitted, clamped, blocked, and undone action in `action_audit_log` correlated by `trace_id` with reversible 1-tap Undo metadata.
- **Invariant 5 (Bidirectional `ApiAnomalyGuard`):**
  - **Outbound Loop & Quota Protection:** Block duplicate call loops (`>= 3` identical `(provider_id, endpoint, payload_hash)` calls within `60s`), cap background polling at `<= 40%` (`bg_quota_pct`) of provider quota so interactive user requests retain headroom, and coalesce concurrent identical reads via single-flight + `ETag`/TTL caching.
  - **Inbound Empty-Sweep & Poison Quarantine:** Retain the last verified snapshot if a sync returns `0` items when `>= 5` existed previously; reject `200 OK` HTML/login redirect pages masquerading as JSON, `NaN`/`Inf` floats, and future-skewed timestamps (`> now + 24h`), flipping provider health cleanly instead of wiping state.
- **Invariant 6 (Zero-Vendor-Leak Capability Ports & Real-Signature Contract Gates):**
  - Restrict concrete vendor names, SDK imports, and wire protocols strictly to isolated adapter directories (`src/adapters/**`, `worker/drivers/**`, `worker/storefronts/**`). Enforce this boundary in CI using **exact per-file hit-count ratchets** (never broad directory exemptions) so legacy files only shrink toward `0`.
  - Verify driver/plugin registries against real callables via `inspect.signature(...).bind(...)` or real dispatch tests — ban `lambda *a, **kw:` mock-only stubs in contract tests.
- **Invariant 7 (Outbound SSRF & Generic OAuth Callback Hardening):**
  - **Outbound Fetchers:** Block loopback, link-local, RFC1918, IPv6 ULA (`fc00::/7`), CGNAT (`100.64.0.0/10`), and IPv4-mapped IPv6 addresses; pin the validated DNS IP on connect; disable auto-redirects (`redirect::Policy::none()`, re-validating every hop); and cap response payload bytes.
  - **Generic OAuth Callbacks (`/api/auth/{provider_id}/callback`):** Require authenticated admin session, single-use per-admin CSRF `state` + PKCE `code_verifier`, cross-endpoint isolation from unrelated auth callbacks, `code_verifier` stripping before token persistence, explicit `state` invalidation on `?error=` aborts, and `res.ok && res.connected` UI checks.
- **Invariant 8 (Single Polyglot Policy Decision Point & Snapshot-Verified Manifests):**
  - Keep **zero** duplicated policy tables in sidecar runtimes (e.g., Python). Pre-tool hooks and DOM/URL sanitization delegate fail-closed to core policy endpoints (`/api/internal/policy/{evaluate,sanitize}`).
  - Generate and snapshot-verify **both** tool schemas (`tool_manifest.json`) and bidirectional RPC contracts (`sidecar_rpc_manifest.json`) in core and sidecar test suites, and test cross-boundary values (e.g., `auth_url` validator parity across backend and UI) through the consumer's validator.
- **Invariant 9 (Circuit-Breaker Symmetry & Voice Satellite `seq` Fencing):**
  - Any adapter that writes `auth_expired` or `rate_limited` to `provider_health` MUST call `check_gate` before retrying and clear health on successful recovery; local dedup blocks must never overwrite `auth_expired` or increment upstream `429` counters.
  - Real-time ambient display mirroring from voice satellites (`listening` / `thinking` / `speaking` / `idle`) enforces monotonic `seq` fencing (dropping stale/out-of-order frames), kill-switch checks, `2s` timeout bulkheads, and `shared_only` offline privacy fallbacks.

#### Runtime Config Keys (`~/.gemini/state/config.json`)

```json
{
  "reconciliation_control_plane": {
    "state_db_path": "~/.gemini/state/control_plane.sqlite3",
    "presence_away_hysteresis_secs": 900,
    "presence_arrival_confirm_window_secs": 300,
    "human_override_yield_secs": 28800,
    "hvac_min_temp_f": 55.0,
    "hvac_max_temp_f": 82.0,
    "ev_min_charge_limit_pct": 30,
    "api_bg_quota_cap_pct": 40,
    "api_dup_loop_threshold": 3,
    "api_dup_loop_window_secs": 60,
    "empty_sweep_min_prior_items": 5,
    "hmac_signing_key": "op://Agent-<User>/Control-Plane/hmac_signing_key"
  }
}
```

---

## 2. Pitfalls & Field Postmortems ("What Broke / Ordering Gotchas")

- **Gotcha 1 (`token.is_some()` Bypassing Cryptographic Verification):** Passing a boolean derived from `token.is_some()` instead of `eval.token_verified` allowed any non-empty string to satisfy confirmation checks on downstream routes. Always return and propagate the explicit HMAC verification result (`eval.token_verified == True`) and burn the single-use nonce atomically in SQLite on first check.
- **Gotcha 2 (Side Effects & Domain Bypasses Before `SafetyPolicyGate`):** Incrementing retry strikes, recording feedback, or missing `turn_off` / `params`-supplied domain fields before calling the policy gate allowed prohibited or out-of-domain actions to mutate state. Run RBAC + `SafetyPolicyGate` on the union of `target_uid`-derived and `params`-supplied domains *prior* to any DB write.
- **Gotcha 3 (Mock `lambda *a, **kw:` Stubs Hiding Live Signature Drift):** Contract tests written with `lambda *a, **kw:` masks passed CI even after live audio/driver protocols added or renamed parameters, causing `TypeError` only in production. Use `inspect.signature(fn).bind(...)` against the canonical protocol arguments.
- **Gotcha 4 (Wi-Fi Sleep Flaps Triggering Away Scenes):** Mobile devices periodically drop Wi-Fi while charging at night, triggering false Away transitions and shutting off lights/climate. Adding `900s` (`15m`) departure hysteresis plus 2-poll arrival confirmation eliminated spurious flaps.
- **Gotcha 5 (200 OK Login HTML Pages Wiping Local Cache):** Expired cloud sessions frequently return HTTP `200` with an HTML sign-in page or an empty JSON array `[]`. Without `ApiAnomalyGuard` checking content shape and guarding `0`-item sweeps when `>= 5` items existed, the next sync overwrote valid cached devices/events with empty state.
- **Gotcha 6 (Leaked OAuth `state` on Aborted Consent Flows):** Returning early on `?error=access_denied` without deleting the single-use CSRF `state` record left stale pending auth states active. Always consume/invalidate the CSRF `state` row on both success and `?error=` paths.
- **Gotcha 7 (Reserved SDK Parameter Name Collisions):** Defining a tool schema parameter named `tool_name` (or `self`, `cls`, `fn`) collided with the host SDK's internal `ToolRunner.execute` keyword arguments and failed only at live runtime. Assert real dispatch signatures and reject reserved parameter names in contract tests.
- **Gotcha 8 (Circuit-Breaker Asymmetry & Local Dedup Poisoning `auth_expired`):** Adapters writing `auth_expired` without checking the gate before retrying triggered retry storms, while local dedup blocks overwrote `auth_expired` with spurious `rate_limited` health entries. Fast-fail `auth_expired` at the gate, isolate local dedup counters from upstream `429` tracking, and clear health strictly on real upstream recovery.
- **Gotcha 9 (MCP Self-Taint Deadlock):** A safe, read-only local stdio MCP tool returning untrusted text tainted its own turn under Rule-of-Two policy and deadlocked follow-up tool calls. Add an explicit opt-in `allow_on_tainted_turn` flag scoped to vetted read-only local stdio servers rather than weakening the global taint guard.
- **Gotcha 10 (OAuth "Testing" Mode 7-Day Expiry & Consumer Chat API Restriction):** Personal cloud OAuth consent screens left in `"Testing"` mode silently revoke refresh tokens every `7` days; publishing via basic Branding URLs unlocks long-lived tokens without requiring full app verification. Separately, consumer personal accounts cannot enable native Google Chat API Configuration tabs without a Workspace-backed project — plan browser-enclave fallbacks accordingly.

---

## 3. Pre-Flight & Post-Flight Verification Probes

```bash
# Pre-Flight Probe: Validate control-plane arbitration, epoch fencing, hysteresis, safety gate, API guard, and real-signature contracts
python3 ~/.gemini/commons/playbooks/reconciliation-control-plane/scripts/verify_control_plane_invariants.py

# Post-Flight Probe 1: Verify 3-Stage Outbound Redaction Gate
python3 ~/.gemini/commons/skills/redact-gate/scripts/scrub.py --check ~/.gemini/commons/playbooks/reconciliation-control-plane

# Post-Flight Probe 2: Verify Inbound V9 IPI Supply-Chain Safety
python3 ~/.gemini/commons/skills/redact-gate/scripts/verify_skill_safety.py ~/.gemini/commons/playbooks/reconciliation-control-plane
```

---

## 4. Other Options

1. **Independent Per-Feature Background Timers vs. Central `ReconciliationEngine`:**
   - *Pros:* Quick to prototype per integration.
   - *Cons:* Competing timers thrash shared devices, fight human overrides, multiply API rate-limit hits, and fail inconsistently across restarts.
2. **In-Memory Confirmation Nonces vs. Persisted SQLite Single-Use Nonces:**
   - *Pros:* Slightly simpler without DB writes.
   - *Cons:* Service restarts reset replay protection, allowing captured confirmation tokens to be replayed across crashes.

---

## 5. Suggested Reading

- `playbooks/host-infrastructure-and-telemetry/PLAYBOOK.md` — Host-level SRE probes and 3-tier self-healing.
- `playbooks/plan-bound-mpa-and-secret-isolation/PLAYBOOK.md` — Out-of-loop plan-bound approvals (`mpad`) and 4-UID secret isolation.
- `playbooks/zero-clutter-daemon-iac/PLAYBOOK.md` — Declarative daemon supervision and cross-thread lease discipline.
- `playbooks/edge-cognitive-event-spine/PLAYBOOK.md` — Tier 0 edge normalization, quarantined watches, and scoped notification delivery.
- `playbooks/unified-event-lifecycle-and-correlator/PLAYBOOK.md` — Generic stateful lifecycle engine, depth-1 containers, and household-only calendar rollups.
- `playbooks/agentic-architecture-governance-and-fast-ci/PLAYBOOK.md` — Placement ratchets, auto-tightening baselines, and fast pre-push CI.
