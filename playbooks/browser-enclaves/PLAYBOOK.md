# Playbook: Stateless Dual-Slot Browser Enclaves, 1-Profile-Per-Connection Isolation & Headed VNC Handoff

**Category:** `Security / Browser Automation / Identity Isolation`  
**Commons Namespace:** `three-ring-agents/commons/playbooks/browser-enclaves`  
**Peer Overrides:** Optional `profiles/<archetype>/ or ~/.gemini/mesh/profiles/<archetype>/`

---

## 1. Our Setup

### Architectural Intent & Invariants

Eliminates three recurring failure modes of authenticated browser automation on an operator's primary desktop workstation:
1. **Cross-account & cross-site session collisions** (e.g., `/u/0` account mixing inside a shared browser profile).
2. **OS keyring modal prompts and host RAM pressure** (e.g., macOS `"Chrome Safe Storage"` Keychain popups or heavyweight Chromium processes sharing desktop memory).
3. **Stateful coupling inside compute containers** where rebuilding or bouncing a browser container destroys cookies, IndexedDB, or Device Bound Session Credentials (DBSC).

Our production setup enforces five deterministic invariants across `<browser-slot-a>` and `<browser-slot-b>` (`browser_ssot.py` + `browser_session_keeper.py` + `enclave_profile_ctl.py` + `enclave_https_proxy.py`):

- **Invariant 1 (Strict 1-Profile-Per-Connection Isolation — `DE-BROWSER-01`):** Shared multi-account or multi-site profiles are rejected (`shared_profile=false`). Every portal gets a dedicated `--user-data-dir=<browser_data_root>/profiles/<app>-<account>` directory (`0700`, validated slug `^[a-z0-9]+(?:-[a-z0-9]+)+$`, `<= 64` chars, traversal-checked) launched with `--password-store=basic` so Chromium persists cookies in its own profile SQLite DB without triggering OS keyring prompts. Raw Chromium profile directories live exclusively on Linux enclave storage and are never rsynced across OS boundaries (Linux ↔ macOS).
- **Invariant 2 (4-Layer Decoupled Blue/Green Compute & Externalized Data Plane):** Stateless container slots (`<browser-slot-a>`, `<browser-slot-b>`) bind-mount shared persistent storage at `<browser_data_root>` (`profiles/`, `registry/services/*.json`, `state/*.db` `0600` WAL, `spool/tokens/`). Slots perform rolling restarts or failover using `active_slot.json` without losing browser identity, while cross-slot accesses to the same profile serialize via advisory `fcntl.flock` (`<profile>/.enclave.lock` and global `.chromium.lock`) backed by `QueuedFileLock` holder heartbeats.
- **Invariant 3 (3-Tier Zero-Idle-RAM Session Keeper & Loopback CDP Harvesting):**
  - **Tier 1 (Pure-HTTP Keepalive — `0 MB` Chromium RAM):** Non-redirecting HTTP probes check required cookie expiration windows (`near_expiry_s`) and `expiration_url_substrings` (`ServiceLogin`, `/challenge/`, etc.). Explicitly skipped (`SKIPPED_POLICY`) whenever `auth_safety_policy.keepalive_prohibited=true`.
  - **Tier 2 (Ephemeral Loopback CDP Renewal):** Serialized (`max_concurrency=1`) Chromium ticks launch `--headless=new` (or on a hidden background `Xvfb :1`, never `:0`) bound strictly to `127.0.0.1` (`--remote-debugging-pipe` over fd 3/4 or loopback CDP ports `9231..9249`). Ticks call `Storage.getCookies` / `Network.getAllCookies`, issue graceful `Browser.close` so SQLite WAL flushes cleanly, prune bloat caches (`Cache`, `Code Cache`, `GPUCache`, `ShaderCache`, `GrShaderCache`, `Service Worker/CacheStorage`), and atomically write (`os.replace`, `0600`) harvested token jars to `<browser_data_root>/spool/tokens/<service_id>.tokens.json`.
  - **Tier 3 (On-Demand Headed noVNC Bootstrap):** Interactive human login or MFA handoff starts `Xvfb :0` + `x11vnc -listen 127.0.0.1` + `websockify` behind a TLS 1.2/1.3 proxy (`enclave_https_proxy.py`) and edge auth. Interactive sessions preempt background keeper runs via atomic `state/preempt/<slug>.json` sentinels so background and human/broker sessions never race on the same profile.
- **Invariant 4 (Untrusted-DOM Taint Isolation, Cross-Origin Iframe Guard & AG1 Anti-Bot Hard-Stop):**
  - Page DOM text (`dom_text`, `text_snippet`, active inputs with `<input type="password">` values redacted) is classified `PROVENANCE=EXTERNAL_UNTRUSTED` — stamping per-conversation taint so untrusted page content cannot drive unapproved mutations on the same turn, while context-isolated VLM/crosshair verification never receives raw agent chat transcripts.
  - Before injecting any opaque `op://Agent-<User>/...` credential via CDP `Input.insertText` (only over `type_secret` on an interactively verified slot, scrubbing secrets from all error/response strings), `inspect-active-element` walks shadow DOMs and same-origin iframes (rejecting sandboxed iframes lacking `allow-same-origin` or any `top_origin != active_frame_origin`), and Go `BrowserCDPAdapter` enforces `url.Origin ∈ (lease.allowed_origins ∩ secret.registered_websites)` plus `<input type="password">` match.
  - **AG1 Anti-Bot Hard-Stop:** Detecting CAPTCHA/challenge URLs (`recaptcha`, `turnstile`, `hcaptcha`, `/challenge/`, `arkoselabs`), visible challenge iframes, or challenge text immediately aborts automation (`blocked_by_ag1_captcha_guard`) and stages `NEEDS_MOBILE_KASMVNC_AUTH` (the legacy noVNC handoff state enum) for human noVNC resolution — zero automated bypass attempts.
- **Invariant 5 (SSOT Manifests & Financial Safety Constraints):** One declarative `<app>-<account>` JSON manifest serves both UI rendering, `mpad` target registry generation, and session keeper scheduling (`browser_ssot.py`). Financial profiles (`account_class: "financial"`) fail CI validation unless `keepalive_prohibited=true`, `interval_minutes=0`, `max_auth_attempts_per_run=1`, `min_login_interval_hours >= 1`, `max_logins_per_24h <= 6`, and `fail_closed_on_mfa_or_captcha=true`. Subprocesses never use `shell=True` or pass secrets in `argv`.

#### Runtime Config Keys (`~/.gemini/state/config.json`)

```json
{
  "browser_enclaves": {
    "data_root": "/mnt/browser-data",
    "services_dir": "~/.gemini/state/browser_services",
    "active_slot_host": "{{BROWSER_ENCLAVE_HOST}}",
    "cdp_bind_host": "127.0.0.1",
    "cdp_port_range": [9231, 9249],
    "novnc_upstream_bind": "127.0.0.1:6081",
    "lock_wait_seconds": 60.0
  },
  "secrets": {
    "enclave_ctl_token_file": "/mnt/browser-data/state/enclave_ctl_token",
    "portal_credentials_prefix": "op://Agent-<User>/Browser-Portals/"
  }
}
```

### Pitfalls & Field Postmortems ("What Broke / Ordering Gotchas")

- **Gotcha 1 (Chromium `AccountReconcilor` / DICE Wiping Web Auth Cookies Across Restarts):** Leaving browser-level Chrome sign-in enabled (`signin.allowed` unset) or killing Chromium with `SIGKILL` causes Chromium's `AccountReconcilor` (DICE) or crash-recovery prompt (`"Restore pages?"`) to invalidate or clear web session cookies on next launch. Always write `"signin": {"allowed": false, "allowed_on_next_startup": false}` and `"profile": {"exit_type": "Normal", "exited_cleanly": true}` atomically into `Default/Preferences` before launch, pass `--disable-session-crashed-bubble --hide-crash-restore-bubble`, and close via CDP `Browser.close` before `SIGTERM`.
- **Gotcha 2 (Headed `:0` vs. Background `:1` Display Collisions & Stale X11 Sockets):** Running automated background scrapes on `DISPLAY=:0` leaks them into the interactive noVNC viewport and collides with human MFA logins; meanwhile, a crashed `Xvfb` leaves stale `/tmp/.X1-lock` and `/tmp/.X11-unix/X1` files that block restart. Dedicate `:0` exclusively to interactive human noVNC handoffs and `:1` to hidden background `Xvfb`, and verify live Unix socket connectability (`_is_x11_socket_live`) before removing stale locks/sockets.
- **Gotcha 3 (Shared Storage Split-Brain Across Blue/Green Compute Slots):** Two container slots mounting the same `/mnt/browser-data` volume will corrupt `Default/Cookies` SQLite WAL if both launch Chromium against the same `<app>-<account>` directory. Acquire `.enclave.lock` (`fcntl.flock`) *before* sweeping `SingletonLock`/`SingletonSocket`/`SingletonCookie` or killing orphan processes, track active slot ownership via `GET /profiles` (`orderedSlotsForSlug`), and stop any sibling-slot headless session before starting a headed handoff.
- **Gotcha 4 (User-Agent vs. `Sec-CH-UA` Version Drift & Container Sandbox Probes):** Hardcoding a stale Chrome major version in `--user-agent` mismatches Chromium's native `Sec-CH-UA` Client Hints headers and triggers anti-bot challenges; blindly passing `--no-sandbox` weakens defense-in-depth when unprivileged user namespaces work. Dynamically parse `chromium --version` at startup to align `--user-agent` with `Sec-CH-UA`, and probe `unshare -r true` before falling back to `--no-sandbox`.
- **Gotcha 5 (TLS 1.3 `SSLSocket.pending()` Stalls, Short `io_timeout` Drops & Upgrade Framing in Python noVNC Proxies):** Three subtle bugs break headed noVNC WebSockets behind custom Python TLS 1.3 relays (`enclave_https_proxy.py` / edge reverse proxies):
  1. `select.select()` wakes only on unread kernel socket bytes, stalling bidirectional WebSocket/RFB frames buffered inside OpenSSL on *either* the client or upstream `ssl.SSLSocket`. Before calling `select()`, check `[s for s in sockets if isinstance(s, ssl.SSLSocket) and s.pending() > 0]`, and drain `while isinstance(s, ssl.SSLSocket) and s.pending() > 0: chunk += s.recv(s.pending())` after each `recv(65536)`.
  2. Inheriting a short HTTP handler socket timeout (e.g., `30s`) drops idle live noVNC sessions; raise both relay sockets to `settimeout(3600.0)` with a `300s` `select()` idle timeout.
  3. Appending `"\r\n"` to an HTTP/1.1 Upgrade header list before `"\r\n".join(...)` emits a malformed `\r\n\r\n\r\n` terminator that injects a stray newline into the WebSocket byte stream; always terminate with `"\r\n".join(req_lines) + "\r\n\r\n"` (and use `MSG_PEEK` `0x16` on the first byte to `302`-redirect accidental plain-HTTP visits to `https://`).
- **Gotcha 6 (Background Keepalive Loops Locking Out Financial Portals):** Periodic background keepalives or retry loops on banking/financial sites trigger fraud lockouts or MFA challenges. Enforce `validate_ssot()` CI assertions requiring `keepalive_prohibited=true`, `interval_minutes=0`, and `max_auth_attempts_per_run=1` on financial manifests, and honor interactive preemption sentinels (`state/preempt/<slug>.json`).
- **Gotcha 7 (Mobile/LAN Headed Handoff Auth Gaps & Raw `401` Dead Ends):** Relying solely on remote edge-tunnel JWT headers breaks headed noVNC handoffs when an operator's phone or laptop is on the local LAN, while returning raw JSON `401` on browser form POSTs or new-tab handoffs strands mobile users. Verify the signed session cookie (`HttpOnly`, `Secure`, `SameSite=Lax`) on LAN browser-handoff routes as well, render a mobile-friendly loading/fallback screen in the new tab while the headed slot boots, and redirect `401` browser navigations to the interactive HTML unlock page.
- **Gotcha 8 (Unprivileged Enclave IaC Enforcement & Shared Worker Client):** Enforce `unprivileged: true` across all browser-enclave and gateway container specs in automated IaC audits so privileged containers never enter the fleet, and centralize lease handling, slot failover, and retry logic in one shared broker client helper instead of duplicating ad-hoc retry loops across individual portal workers.
- **Gotcha 9 (Fail-Closed Per-Profile MV3 Chrome Extension Loading & Read-Only Mounts):** Purpose-built Manifest V3 extensions can replace brittle DOM/CDP loops (e.g., in-page SPA JSON capture on anti-bot portals or fast bulk offer sweeps), but loading extensions globally widens blast radius across financial profiles. Default all unconfigured profiles to `--disable-extensions`, opt in selectively via an SSOT `"extensions": ["<ext-name>"]` list validated against `^[a-z0-9][a-z0-9_-]{0,63}$` (rejecting path traversal and missing `manifest.json`), and launch opted-in profiles with `--disable-extensions-except=<paths>` + `--load-extension=<paths>`. Sync unpacked extensions once to `<browser_data_root>/extensions/` (`0755`/`0644`, root-owned read-only to the unprivileged browser UID) so both Blue/Green slots see updates immediately; keep 1Password/credential custody strictly in `mpad`/CDP (never in extensions) and tag all extension-ingested payloads `PROVENANCE=EXTERNAL_UNTRUSTED`.
- **Gotcha 10 (Playwright CDP `407` Proxy-Auth Deadlock, Broken `3xx` `route.fulfill` & Local Headed Window Focus Traps):** Passing proxy `username`/`password` through Playwright triggers CDP `Fetch.authRequired` deadlocks on multi-hop OAuth domains (`accounts.*` and web chat portals), while intercepting navigations with `route.fetch(max_redirects=0)` followed by `route.fulfill(response=resp)` breaks Chromium `302` navigation commits (`ERR_HTTP_RESPONSE_CODE_FAILURE`). Enforce zero-TOCTOU DNS-pinned SSRF checks at the TCP socket layer inside the loopback proxy on every hop instead of fulfilling `3xx` navigations in Playwright routes. On local headed hosts, pass `passive_if_headed=True` on window-focus return checks so active human sign-in windows are never navigated mid-MFA, and abort stale profile-lock cleanup whenever OS PID enumeration returns `None`.

### Pre-Flight & Post-Flight Verification Probes

```bash
# Pre-Flight Probe 1 (Operator-Local Reference): Validate SSOT browser service manifests
python3 <workspace>/daemon/browser_ssot.py --validate

# Pre-Flight Probe 2: Verify enclave control API is bound to loopback or TLS 1.3 mTLS and inspect profile health
curl -sf --max-time 3 http://127.0.0.1:9230/health || echo "Check TLS 1.3 mTLS endpoint on active slot"
ss -ltn | grep -E ':(6081|5900|923[0-9])\b' || true

# Post-Flight Probe 1: Verify 3-Stage Outbound Redaction Gate & V9 Supply-Chain Safety on Commons playbooks
python3 ~/.gemini/commons/skills/redact-gate/scripts/scrub.py --check ~/.gemini/commons/playbooks/browser-enclaves
python3 ~/.gemini/commons/skills/redact-gate/scripts/verify_skill_safety.py ~/.gemini/commons/playbooks/browser-enclaves
python3 ~/.gemini/commons/skills/sync-commons/scripts/redact_check.py scan
```

---

## 2. Other Options

When choosing a browser automation and session-isolation architecture (`profiles/<archetype>/`), consider these alternatives:

1. **Primary Workstation Desktop Browser (`--headless=new` on Operator Host):**
   - *Pros:* Zero container provisioning; direct access to local filesystem downloads.
   - *Cons:* Competes with desktop RAM, triggers OS Keychain `"Chrome Safe Storage"` modal prompts on encrypted SQLite cookies, and places untrusted web DOM rendering inside the primary workstation's trust domain.
2. **Single Shared Browser Profile (`Default`) for All Services:**
   - *Pros:* One-time login per SSO provider.
   - *Cons:* Breaks immediately on multi-account services (`/u/0` vs. `/u/1` collisions), collapses blast radius across financial and low-trust sites, and prevents per-portal preemption or clean rollback.
3. **Stateless Ephemeral Browser Container Per Task (No Profile Persistence):**
   - *Pros:* Maximum cleanliness between runs with zero shared state.
   - *Cons:* Forces human MFA/CAPTCHA login on every single invocation, making recurring portal polling or multi-day automation unusable.
4. **Pure OS-Level VNC / Hardware KVM Automation (No CDP):**
   - *Pros:* Requires zero Chromium debugging ports and works across non-browser native apps.
   - *Cons:* Cannot inspect DOM `activeElement` origin/iframe boundaries (`top_origin != active_frame_origin`) prior to credential injection or harvest structured `Storage.getCookies` jars cleanly without visual scraping brittleness.
5. **Optional Opt-In Auto-2FA Addon (`ADDON_AUTO_2FA.md`, Default OFF):**
   - *Pros:* Enables unattended SMS/Email OTP sign-in for explicitly allowlisted low-blast-radius Tier A consumer portals with 4-way fail-closed guardrails (vault/slug allowlist, freshness window, portal keyword match, high-risk action denylist).
   - *Cons:* Relaxes strict 2FA separation on enabled portals; kept **disabled by default** (`auto_2fa.enabled: false`) and hard-blocked on financial/admin/infra/Tier B profiles so each operator chooses whether to opt in.

---

## 3. Suggested Reading

- **Browser Isolation & Protocol References:**
  - Chrome DevTools Protocol (`Storage.getCookies`, `Network.getAllCookies`, `Browser.close`, `--remote-debugging-pipe`) and Chromium `--password-store=basic` / `AccountReconcilor` design notes.
  - RFC 6454 (*The Web Origin Concept*) — same-origin iframe containment for pre-injection DOM checks.
- **Related Commons Playbooks & Skills:**
  - `playbooks/browser-enclaves/ADDON_AUTO_2FA.md` — Optional opt-in (`default: disabled`) fail-closed SMS/Email Auto-2FA addon & `scripts/verify_auto_2fa_guard.py` probe.
  - `playbooks/plan-bound-mpa-and-secret-isolation/PLAYBOOK.md` — Turn-Boundary Taint Lockout, Plan-Bound MPA, and off-loop 3-plane broker mediation for `browser:*` interactive leases and `Crosshair VLM` verification.
  - `playbooks/zero-clutter-daemon-iac/PLAYBOOK.md` — Externalized-state Blue/Green compute slots and `systemd` timer IaC.
  - `skills/redact-gate/SKILL.md` — Three-Stage Outbound Redaction Gate & V9 IPI verifier.
