# Optional Addon: Fail-Closed Auto-2FA (SMS & Email OOB OTP) for Browser Enclaves

**Category:** `Security / Browser Automation / Optional Opt-In Addon`  
**Commons Namespace:** `three-ring-agents/commons/playbooks/browser-enclaves/ADDON_AUTO_2FA.md`  
**Default State:** **`DISABLED` (`auto_2fa.enabled: false`)** — operators must explicitly opt in per vault/profile.

> [!WARNING]
> **Security Trade-Off (Read Before Enabling):** Automatically fetching SMS or Email one-time passcodes (OTPs) relaxes strict 2-factor separation for the enabled profiles by bridging the out-of-band inbox into the browser automation loop. **Leave this addon disabled** unless you explicitly want unattended logins for low-blast-radius Tier A portals (e.g., loyalty, retailer, or non-financial consumer accounts), and **never** enable it for banking, financial, admin, infrastructure, or Tier B accounts.

---

## 1. Our Setup (Opt-In Architecture & 4-Way Fail-Closed Guardrails)

### Architectural Intent & Invariants

When an operator explicitly opts in (`auto_2fa.enabled: true`), this addon polls out-of-band SMS and/or Email channels for sign-in OTPs during an active browser enclave login — while enforcing **five fail-closed invariants** so an attacker or unintended prompt can never harvest a high-risk code:

- **Invariant 1 (Default-OFF Explicit Opt-In & Vault/Profile Allowlist):**
  - Globally disabled by default (`auto_2fa.enabled: false`).
  - Even when enabled, execution fails closed unless **both** the credential's `vault_id` is in `allowed_vault_ids` (or the portal slug is in `allowed_profile_slugs`) **and** the profile's `account_class` is NOT in `deny_account_classes` (`["financial", "infra", "admin", "tier_b"]`).
- **Invariant 2 (Strict Freshness Window — Inbound After Trigger):**
  - Only **inbound** SMS or Email messages whose receive timestamp is strictly `>= login_trigger_ts` (captured right before clicking "Send Code") are eligible. Stale historical OTPs are ignored to prevent replay.
- **Invariant 3 (Portal Keyword Binding):**
  - The message sender address, subject, or body must match at least one declared `portal_keywords` token for the active profile slug (`portal_keyword_mismatch` otherwise).
- **Invariant 4 (High-Risk Action Denylist):**
  - Any message body or subject matching high-risk transaction or account-takeover terms (`wire`, `transfer`, `zelle`, `venmo`, `password reset`, `reset your password`, `new payee`, `add user`, `change email`, `change password`, `approve payment`, `authorize payment`, `authorize purchase`, `withdrawal`, `debit`) is **hard-blocked** (`blocked_high_risk_action_keyword`), even on an allowlisted portal.
- **Invariant 5 (Lockout Circuit Breaker & Human noVNC Fallback):**
  - Caps automated OTP submission to `max_otp_attempts_per_run: 1` and enforces `min_login_interval_hours >= 1`. Any mismatch, timeout, CAPTCHA, or post-OTP error immediately aborts automation and falls back to headed noVNC human handoff.

#### Runtime Config Keys (`~/.gemini/state/config.json` — Default OFF)

```json
{
  "browser_enclaves": {
    "auto_2fa": {
      "enabled": false,
      "channels": ["sms", "email"],
      "allowed_vault_ids": [],
      "allowed_profile_slugs": [],
      "deny_account_classes": ["financial", "infra", "admin", "tier_b"],
      "poll_timeout_seconds": 55,
      "max_otp_attempts_per_run": 1,
      "min_login_interval_hours": 1
    }
  }
}
```

### Pitfalls & Field Postmortems ("What Broke / Ordering Gotchas")

- **Gotcha 1 (HTML-Stripped Emails Glue Words to Digits, Breaking `\b` Regexes):** Stripping HTML tags from verification emails often collapses adjacent spans into glued text such as `code:847291` or `is847291`. Word-boundary regexes (`\b(\d{6,8})\b`) miss these completely. Use digit lookarounds `(?<!\d)(\d{6,8})(?!\d)` alongside context keywords (`code`, `otp`, `passcode`, `verification`, `verify`, `security`, `pin`).
- **Gotcha 2 (Segmented OTP Boxes & React Controlled Inputs Reject `.value` Assignment):** Setting `input.value = code` in JavaScript fails on React/Angular controlled components and multi-box segmented OTP widgets (6 separate `<input>` fields). Focus the first OTP input, pass `selector="input:focus"` explicitly on type, and inject via CDP `Input.insertText` so native `input`/`keydown` events propagate across boxes.
- **Gotcha 3 (Cold SMS/RCS Bridge Attach Exceeding Short `30s` Subprocess Timeouts):** Out-of-band SMS/RCS sync workers can take `26–30s` on cold session attach + initial thread fetch. Set subprocess poll timeouts to `>= 55s` (`max(55, window_seconds + 45)`) and still parse any JSON-line message events already flushed to `stdout` if `TimeoutExpired` fires.
- **Gotcha 4 (Percent-Encoded Redirect URLs Causing Hard-Stop False Positives):** Checking raw URLs for challenge/2FA path substrings without URL-decoding can false-positive on percent-encoded `returnUrl=%2F...` query parameters. Always decode (`urllib.parse.unquote`) or inspect structured URL path segments before tripping hard-stop guards.

### Pre-Flight & Post-Flight Verification Probes

```bash
# Pre-Flight Probe 1 (Self-Contained): Verify default-OFF gate, financial hard-block, glued-word OTP regex, and high-risk denylist
python3 ~/.gemini/commons/playbooks/browser-enclaves/scripts/verify_auto_2fa_guard.py

# Post-Flight Probe 1: Verify 3-Stage Outbound Redaction Gate & V9 Supply-Chain Safety
python3 ~/.gemini/commons/skills/redact-gate/scripts/scrub.py --check ~/.gemini/commons/playbooks/browser-enclaves
python3 ~/.gemini/commons/skills/redact-gate/scripts/verify_skill_safety.py ~/.gemini/commons/playbooks/browser-enclaves
python3 ~/.gemini/commons/skills/sync-commons/scripts/redact_check.py scan
```

---

## 2. Other Options

1. **Keep Auto-2FA Disabled (`enabled: false`, Recommended Default):**
   - *Pros:* Preserves strict 2FA separation across all accounts; zero inbox/SMS polling surface.
   - *Cons:* Requires a quick mobile headed noVNC tap whenever a portal expires its trusted-device cookie.
2. **TOTP-Only (`op://Agent-<User>/Browser-Portals/<item>/one-time password`) via Broker Blind Injection:**
   - *Pros:* No SMS or Email inbox access required; TOTP stays inside the off-host secret broker.
   - *Cons:* Only works on portals that support authenticator-app TOTP (many consumer/retailer sites force SMS or Email OTP).
3. **Dedicated Low-Trust Alias Inbox / Secondary Number Only:**
   - *Pros:* Physically isolates consumer/retailer 2FA traffic from the operator's primary email and phone number.
   - *Cons:* Requires migrating consumer accounts to a dedicated alias or virtual number.

---

## 3. Suggested Reading

- `playbooks/browser-enclaves/PLAYBOOK.md` — Core dual-slot browser enclave architecture, 1-profile-per-connection isolation, and headed noVNC handoff.
- `playbooks/browser-enclaves/scripts/verify_auto_2fa_guard.py` — Standalone Python stdlib reference implementation & self-test for the 4-way opt-in OTP guardrails.
- `playbooks/plan-bound-mpa-and-secret-isolation/PLAYBOOK.md` — Off-loop 3-plane broker mediation and Tier A vs. Tier B vault isolation.
