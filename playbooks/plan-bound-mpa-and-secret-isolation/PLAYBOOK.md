# Playbook: Plan-Bound Multi-Party Authorization (`mpad`), Off-Loop 3-Plane RW Adjudication & Secret Isolation

**Category:** `Security / MCP Governance / Secret Isolation`  
**Commons Namespace:** `three-ring-agents/commons/playbooks/plan-bound-mpa-and-secret-isolation`  
**Peer Overrides:** Optional `profiles/<archetype>/ or ~/.gemini/mesh/profiles/<archetype>/`

---

## 1. Our Setup

### Architectural Intent & Staged Evolution

Eliminates three critical failure modes in multi-MCP personal and household agent environments:
1. **15-minute `unlock_rw` session windows** that leave write credentials exposed across unrelated tool calls or expire mid-execution.
2. **Approval fatigue** from repetitive modal UI prompts on routine, low-blast-radius mutations.
3. **Same-host trust collapse**, where running `mpad` validation purely inside local hooks on the agent planner host still lets a compromised LLM loop share an OS user account (`uid`) with read-write tokens, `/tmp` credential caches, master PKI private keys, and direct LAN reachability to hypervisors or routers.

Adopt this architecture in **two stages** — start with **Stage 1** on a single host, then harden to **Stage 2** by splitting adjudication and read-write execution cleanly off the planner host across three isolated planes while preserving `~90–95%` zero-touch local read-only autonomy:

#### Stage 1 — Single-Host Baseline (Plan-Bound AoD, IPI Quarantine & Turn-Boundary Taint Gate)
Enforces five deterministic invariants outside the LLM (`mpad` + `rag_guardrails.py` + `mpad_family_hold.py`):

- **Invariant 1 (Zero-Unlock Per-Call Access on Demand — AoD):** Timed `*_unlock_rw` and `*_lock_rw` ceremonies are retired. Every MCP tool and CLI verb routes through a 3-Tier capability matrix:
  - **Tier 1 (`readonly`, `validate`, `watch`, `sync`, `lock` — Green Zone / `TIER_A_READ`):** Executes automatically using scoped read-only credentials (`op://Agent-<User>/Vault-RO/...`).
  - **Tier 2 (`mutate` — Amber Zone / `TIER_B_STAGE`):** Hydrates and re-locks write credentials **per call** after capturing a `0600` pre-mutation JSON rollback snapshot (`~/.gemini/audit/rollback/<service>/`) and verifying a clean Turn-Boundary Taint Gate.
  - **Tier 3 (`destroy` / `elevate` — Red Zone / `TIER_C_COMMIT`):** Hard-denied (`UI-Silent Hard-Deny`) unless pre-authorized inside a Plan Artifact's cryptographic `mpa-plan` JSON manifest (`Proceed` / `"LG"`) or accompanied by a verified `KIT-APR-*` / `MPA-*` token on an untainted turn (with an automatic `$250.00` transaction ceiling).
- **Invariant 2 (Inbound IPI Quarantine & Out-of-Model Tag Stripper):** All external untrusted ingress (`PROVENANCE=EXTERNAL_UNTRUSTED` from HTML emails, ICS invites, SMS, web scrapes, and peer messages) is deterministically stripped of forged control/system tags (`<KIT_*>`, `<STEWARD_*>`, `<MPAD_*>`, `<SYSTEM_MESSAGE>`, `<USER_REQUEST>`), zero-width/homoglyph obfuscations, Unicode Tags block (`U+E0000..U+E007F`) smuggling, markdown-hidden `mpa-plan` blocks, and cross-domain `op://` secret references before reaching context.
- **Invariant 3 (Turn-Boundary Taint Lockout — `F-02`):** Reading any `EXTERNAL_UNTRUSTED` source stamps `last_untrusted_read_ts` into `.runtime_taint.json` (`0600`). Any Tier 2 (`mutate`) or Tier 3 (`destroy`) action is hard-locked on that turn (`DENY_UNTRUSTED_TAINT_LOCKOUT`) until a fresh interactive user turn boundary (`last_user_input_ts > last_untrusted_read_ts`) is recorded.
- **Invariant 4 (One-Way Family Comms Hold Diode — `ALVIN_HOLD_FAMILY_COMMS=1`):** When set via environment variable or the `0600` state file (`~/.gemini/state/family_comms_hold.json`), outbound external and family dispatches across all communications MCP surfaces (`comms`, `gchat`, `gmail`, `gvoice`, `voipms`) are hard-denied while `readonly`, `draft`, `stage_send`, and internal SRE (`#agent-backchannel`) alerts remain permitted.
- **Invariant 5 (1Password Service-Account Vault Split):** Live tokens and API keys never appear in CLI `argv` or plaintext `.env` files; they resolve in-memory via `op://Agent-<User>/<Item>/<Field>` across segmented domain vaults (`<Domain>-RO`, `<Domain>-RW`).

#### Stage 2 — Hardened Off-Loop 3-Plane RW Adjudication (`mpad-rw-exec`) & 4-UID Isolation
Moves RW credentials, adjudication, and execution physically off the untrusted planner host:

- **Invariant 6 (Hard 3-Plane Trust Separation & Physical RW Starvation on Planner):**
  - **Plane 1 — Untrusted Planner & RO Host (`<planner-host>`, Zero RW Creds & Zero Master PKI Keys):** Holds strictly upstream-enforced read-only tokens (proven to return `401/403` on write probes), zero RW Service Accounts, zero root hypervisor SSH keys, zero outbound-send OAuth scopes, and zero `/tmp` RW secret caches. Because shared stdio MCP server processes lack native `conversation_id` / `root_conv_id` visibility, a thin (`<= 400`-line) `PreInvocation`/`Stop`/`PreToolUse` PDP hook bridges Plane 1 and Plane 2 via a **2-Phase `PendingGrant` Correlation Seam**: `PreToolUse` calls `POST /v1/rw/authorize` with `(conv_id, root_conv_id, tool_use_id, server, tool, RFC-8785 JCS args_sha256)` to mint a **`15s` single-use `PendingGrant`**, which the local framework seam consumes atomically via `POST /v1/rw/execute` (replay fails closed with `403 PENDING_GRANT_MISSING_OR_EXPIRED`). Local UX hooks stay fail-open (`0ms` LAN dependency).
  - **Plane 2 — Adjudicator Quorum + Unified OOB Intent Analyzer (`<quorum-broker-lxc>` → `2-of-3` with `<quorum-pi-1>`/`<quorum-pi-2>` + Off-Planner Gateway UI):** Implemented as a small, zero-dependency static Go binary (`CGO_ENABLED=0`). Owns the Root-signed canonical tool taxonomy, `TurnGate` (a bounded rolling window of `<= 3` sanitized `USER_EXPLICIT` human turns — never untrusted transcripts), `<UNTRUSTED_ARG_DATA>`-framed OOB Intent Analyzer (cross-family escalation on network/auth/external-send mutations; deterministic Tier 0 + taint checks always run *before* the 30m cache), hash-chained JSONL Flight Recorder, and off-planner Gateway UI (`<gateway-slot-a>` / `<gateway-slot-b>`) gated by edge Access JWT + hardware WebAuthn Passkeys. Once `N >= 3` quorum peers are enrolled in `cluster_epoch`, `mpad` enforces **strict anti-downgrade** (never collapsing `2-of-3` back to `1-of-1` on peer loss).
  - **Plane 3 — Dedicated RW Execution Engine (`<rw-slot-a>` / `<rw-slot-b>`, Single-Active Blue/Green with 4-UID Subprocess Isolation):** Firewall rules (`default DROP`) reject all direct traffic from `<planner-host>`, permitting mTLS connections **only** from `<quorum-broker>` (`CN=mpad-adjudicator`). Inside each RW execution slot, **4 dedicated non-root system UIDs** isolate trust boundaries:
    1. `uid=rwgate`: Verifies slot-bound quorum Ed25519 grants + raw Tier-B WebAuthn assertions + JCS `args_sha256` + nonce replay cache, and dynamically scrubs exact/base64/URL-encoded secrets from tool responses.
    2. `uid=opbroker`: Separate `op://Agent-<User>/...` RW Service Account (with Tier-B credentials isolated into a separate vault), verifying `SO_PEERCRED` over UNIX domain socket, independently checking quorum Ed25519 signatures, and enforcing a static `(server, tool) -> allowed_op_refs` allowlist.
    3. `uid=rwtool`: Ephemeral per-call worker child receiving **only** the single authorized secret via anonymous memory pipe (`fd 3`), with zero 1Password socket access and zero secrets in `argv` or disk.
    4. `uid=egressproxy`: Owns outbound WAN `:443` via `nftables` `meta skuid` through a domain-allowlisted proxy (blocking IPv6, raw IP literals, and RFC1918 DNS rebinding), while internal appliances enforce pinned TLS (zero `CERT_NONE` or `InsecureSkipVerify`).
- **Invariant 7 (Offline PKI Custody & Hardware-Signed Tag Deploy Wall):** Root CA keys, registry root signing keys, and release-signing SSH keys live strictly offline on `<operator-laptop>` (`MPAD_OFFLINE_CA_DIR`, backed up to a personal vault outside automation Service Accounts). RW execution slots deploy exclusively from SSH-signed git tags (`git verify-tag` + `verify-commit`) and SHA-256-verified dependency wheelhouses into read-only `/opt/<agent-root>/releases/<tag>` — never pulling mutable `main`.
- **Invariant 8 (Risk-Managed Autonomy Spectrum & Honest Hypervisor Boundary):**
  - **Tier 1 (`RO`):** Local `<0ms` execution on `<planner-host>` using upstream-restricted RO tokens (single-credential services route RO via Tier-0 fast-pass through Plane 3).
  - **Tier 2 (Safe Reversible `mutate`):** Zero-popup execution on untainted turns once aligned (`>= 0.85`) with polymorphic JSON/`_delete`/unsafe-flag escape hatches stripped from the taxonomy.
  - **Tier 2+ (Supervised Autonomy):** Bounded, reversible internal infra ops execute autonomously only when **4 stacked guardrails** hold: zero taint, non-TCB target exclusion, hourly blast-radius budget, and **Dual-Family OOB Quorum** (`>= 0.90`) + mandatory `pre_state` snapshot.
  - **Tier 3A (`Proceed` / `"LG"` + Cross-Family OOB) & Tier 3B (Irreducible Passkey Hard Floor / `2h` Sprint Leases):** External comms and fallback exceptions use Tier 3A; root-trust, secrets, physical locks/power, and firewall/ZBF boundaries require one mobile WebAuthn Passkey tap sealing a bounded Plan-Batch envelope or `2h` Scoped Sprint Lease, embedding the raw WebAuthn assertion for independent verification across quorum peers and `<rw-slot>`. Hosting `<rw-slot-a/b>` on the same hypervisor defeats compromised `<planner-host>` and single-container compromise immediately (`M0`), while closing hypervisor-root compromise (`H2`) requires moving authoritative `<rw-slot>` and quorum votes physically off the hypervisor.
- **Invariant 9 (Single-Active Slot-Bound Grants & Fail-Closed Compensating Undo):** Never blindly replay non-idempotent RW calls onto a standby slot after HTTP `502`/`504` timeouts; use explicit drain-before-promote Blue/Green cutover with `120s` end-to-end budgets. `pre_state` rollback payloads carry explicit `undo_tool` + `undo_args` contracts (never leaking arbitrary snapshot metadata keys into the tool runner), and non-invertible operations emit `undo_supported=false` rather than enabling a destructive `[Undo]` action.

#### Runtime Config Keys (`~/.gemini/state/config.json`)

```json
{
  "mpad": {
    "state_db": "~/.gemini/state/mpa_state.db",
    "taint_file": "~/.gemini/state/runtime_taint.json",
    "family_hold_file": "~/.gemini/state/family_comms_hold.json",
    "ipi_audit_log": "~/.gemini/audit/ipi_quarantine.jsonl",
    "rollback_dir": "~/.gemini/audit/rollback",
    "tier_c_spend_ceiling_usd": 250.0
  },
  "mpad_offloop": {
    "runtime_role": "planner_ro",
    "pdp_hook_enabled": true,
    "quorum_urls": ["https://{{MPAD_QUORUM_HOST}}:8443"],
    "rw_routing_map_path": "~/.gemini/state/rw_routing_map.json",
    "appliance_pins_path": "~/.gemini/state/appliance-pins.json",
    "offline_ca_dir_env": "MPAD_OFFLINE_CA_DIR",
    "soak_default_routing_mode": "local_legacy"
  },
  "secrets": {
    "planner_vault_ro": "op://Agent-<User>/Vault-RO/service_token",
    "rw_exec_vault": "op://Agent-<User>/Vault-RW/service_token",
    "tier_b_vault": "op://Agent-<User>/Vault-TierB/service_token"
  }
}
```

### Pitfalls & Field Postmortems ("What Broke / Ordering Gotchas")

- **Gotcha 1 (Timed 15-Minute Unlock Windows Leak Authority Across Turns):** Unlocking a 15-minute RW session for a single change lets subsequent untrusted email reads inherit active RW credentials. Switching to **Per-Call AoD + Plan-Bound `mpa-plan` manifests** scopes authority strictly to `{server, tool, args, max_calls}`.
- **Gotcha 2 (Sub-Millisecond Clock Coalescing & Unicode Homoglyph Smuggling):** Rapid tool calls can return identical `time.time()` floats (`record_user_input()` vs. `record_untrusted_read()`), and attackers can hide `<KIT_APPROVE>` via Unicode Tags (`U+E0000..U+E007F`), zero-width joiners, or Cyrillic lookalikes. Enforce monotonic turn-boundary timestamps (`max(time.time(), prev_ts + 0.002)`) and normalize/strip tag-block characters before regex inspection.
- **Gotcha 3 (Hypervisor `pveproxy-ssl.pem` vs. `pve-ssl.pem` Auto-Pin Mismatch):** When ACME or custom certificates are installed on Proxmox VE, `pveproxy` serves `/etc/pve/local/pveproxy-ssl.pem` and ignores the default `/etc/pve/local/pve-ssl.pem`. Check `[ -f /etc/pve/local/pveproxy-ssl.pem ]` first during baseline pin extraction, and pair a pinned appliance CA with constant-time SHA-256 leaf/SPKI checks for SAN-less appliance certificates.
- **Gotcha 4 (Container `net0` Drift, `nesting=1` Reboot & HTTPS/IPv4 `apt` Mirror Hygiene):** Reconciling LXC `net0` (`ip`, `gw`, `firewall=1`, preserving `hwaddr`) or adding `--features nesting=1` (needed for hardened `systemd` sandboxing) leaves live containers misconfigured until rebooted. Inside strict egress/IPv6-dropped enclaves, rewrite `/etc/apt/sources.list*` to `https://` and pass `-o Acquire::ForceIPv4=true -o Acquire::http::Timeout=15` while shipping SHA-256-pinned offline Python wheels.
- **Gotcha 5 (Bare `set -euo pipefail` Inside Interactive Copy-Paste Runbook Snippets):** Putting a bare `set -euo pipefail` in markdown cutover snippets intended for interactive copy-paste causes any subsequent non-zero probe (`grep`, `[ -f ... ]`) to immediately exit the operator's SSH session. Keep `set -euo pipefail` strictly inside standalone scripts or subshells (`( set -euo pipefail; ... )` / `bash -s -- ... <<'EOF'`).
- **Gotcha 6 (Shared Stdio Process Blindness, Cross-Tab Taint Wipes & Parameter Drift):** FastMCP stdio servers share processes across tabs without `conversation_id` or taint (`0/2,909` live audit entries carried `conversation_id`). Bridge per-turn identity at `PreToolUse`, never wipe taint across conversations, propagate parent taint to subagents, enforce `DisallowUnknownFields()`, and test Go static allowlists against real Python `inspect.signature` parameter names.
- **Gotcha 7 (`__UNSET__` Sentinel for SSH Positional Args & Stage A Dual-Mode Soak):** Passing empty `""` positional args into `ssh ... bash -s --` shifts optional parameters under `set -u`, and non-interactive SSH omits `/opt/homebrew/bin`. Use explicit `__UNSET__` sentinels and pinned binary paths, and run a `48–72h` Stage A dual-mode soak (`"local_legacy"` → `"rw_exec"`, `< 2%` OOB false-positive exit gate) before rotating upstream planner credentials in Stage B.
- **Gotcha 8 (Earned-Trust TTL Bounds, RFC 8601 Sender Auth, F-02 Recipient Anti-Smuggling & Pre-Push Integrity Gates):**
  1. **Bounded Earned-Trust Auto-Approval:** Any learned/graduated `GREEN` allowlist must enforce a hard `90-day` TTL anchored to `graduated_at`, a bounded active-rule ceiling (e.g. `500` rules, evicting oldest first), and permanent exclusion of camelCase and snake_case destructive verbs (`trash`, `delete`, `destroy`, `purge`, `wipe`, `revoke`, `reboot`, `shutdown`, `kill`).
  2. **RFC 8601 Sender Auth & F-02 Recipient Anti-Smuggling:** Naive substring checks on `From:`/`To:` headers are bypassed by display-name spoofing, RFC 5322 group syntax, or comma-smuggled extra recipients. Parse recipients strictly as ASCII bare mailboxes (`email.utils.getaddresses`), and verify sender authenticity strictly against the topmost `Authentication-Results` header (`spf=pass`, `dkim=pass`, `dmarc=pass` from a trusted authserv domain) after stripping nested RFC 5322 comments.
  3. **Deterministic Pre-Push Test & Secret Gates:** Wire pre-push checks that fail closed if a commit weakens/deletes test assertions without justification or contains leaked secrets across any unpushed commit in the push range (not just the working tree).

### Pre-Flight & Post-Flight Verification Probes

```bash
# Stage 1 Probe (Self-Contained): Verify Plan-Bound MPA & Turn-Boundary Taint Gate invariants
python3 ~/.gemini/commons/playbooks/plan-bound-mpa-and-secret-isolation/scripts/verify_mpa_gate.py

# Stage 2 Pre-Flight Probes (Operator-Local References): PKI custody, Go CGO_ENABLED=0 race suite & self-tests
python3 <workspace>/daemon/security/rotate_mpad_pki_off_mac_mini.py --verify-only --skip-live-probe
(cd <workspace>/mcp/mpad && CGO_ENABLED=0 go test -race ./...)
python3 <workspace>/mcp/tests/verify_vv_rw_00.py --self-test --json
python3 <workspace>/mcp/tests/verify_vv_rw_all.py --self-test --json

# Post-Flight Probe 1: Verify 3-Stage Outbound Redaction Gate & V9 Supply-Chain Safety
python3 ~/.gemini/commons/skills/redact-gate/scripts/scrub.py --check ~/.gemini/commons/playbooks/plan-bound-mpa-and-secret-isolation
python3 ~/.gemini/commons/skills/redact-gate/scripts/verify_skill_safety.py ~/.gemini/commons/playbooks/plan-bound-mpa-and-secret-isolation
python3 ~/.gemini/commons/skills/sync-commons/scripts/redact_check.py scan
```

---

## 2. Other Options

When adapting this architecture to different household topologies or threat models (`profiles/<archetype>/`), compare these alternatives:

1. **Interactive Per-Call Modal Prompts (`ask` / `force_ask` on Every Write):**
   - *Pros:* Zero state database (`mpa_state.db`) or plan-manifest parser required.
   - *Cons:* Severe approval fatigue during multi-step migrations and trains operators to click "Approve" reflexively.
2. **Remote PDP Only (Keep MCP Runtimes & RW Credentials on Planner Host):**
   - *Pros:* Smallest migration; closes local MPA SQLite tampering quickly.
   - *Cons:* Fails physical credential starvation — any compromised planner process or unsandboxed shell call can still read local secrets and hit hypervisor/router/SaaS APIs directly.
3. **Monolithic Adjudicator + Executor in One Container:**
   - *Pros:* Eliminates one container pair and one mTLS hop (`~2–5ms`).
   - *Cons:* Bloats the tiny `CGO_ENABLED=0` Go TCB with dozens of Python MCP runtimes and OAuth tokens, breaks quorum peer homogeneity across small witness nodes, and gives any MCP parser exploit direct access to quorum signing keys.
4. **Dual-LLM CaMeL / Quarantined Reader Subagent Pattern:**
   - *Pros:* Separates the privileged orchestrator LLM (which never sees raw untrusted text) from an unprivileged reader LLM.
   - *Cons:* Doubles token latency and interactive quota burn for routine reads; best paired as an optional layer alongside deterministic out-of-model `.runtime_taint.json` and Plane 2/3 enforcement.
5. **Single-Stage Big-Bang Cutover (Immediate Token Rotation Without Stage A Soak):**
   - *Pros:* Shorter migration calendar.
   - *Cons:* Violates "no burn bridges" — any adapter schema mismatch or OOB intent false positive causes an immediate workflow outage instead of a `< 15s` per-server leaf rollback.

---

## 3. Suggested Reading

- **Foundational Agent Security, Cryptography & Benchmarks:**
  - Yao et al., *$\tau$-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains*.
  - Debenedetti et al., *Defending AI Agents Against Prompt Injection (CaMeL / Control- & Data-Flow Separation)*.
  - Greshake et al., *Not What You've Signed Up For: Compromising Real-World LLM-Integrated Applications with Indirect Prompt Injection*.
  - RFC 8785 (*JSON Canonicalization Scheme — JCS*), W3C WebAuthn Level 2 / FIDO2, and Linux `SO_PEERCRED` (`getsockopt`) UNIX socket peer authentication.
- **Related Commons Playbooks & Skills:**
  - `playbooks/browser-enclaves/PLAYBOOK.md` — `browser_cdp` enclave integration with context-verified blind secret injection.
  - `playbooks/chief-of-staff/PLAYBOOK.md` — Sovereign Personal Agent (`Kitt` / `Steward`) 4-Invariant Architecture.
  - `playbooks/zero-clutter-daemon-iac/PLAYBOOK.md` — Blue/Green externalized-state daemon deployment and `sqlite` `0600` WAL invariants.
  - `templates/supervised-intent-gatekeeper/PLAYBOOK.md` — `<18` Supervised Family Intent Gatekeeper & `ALVIN_HOLD_FAMILY_COMMS=1` blueprint.
  - `skills/redact-gate/SKILL.md` — Three-Stage Outbound Redaction Gate & V9 IPI supply-chain check.
