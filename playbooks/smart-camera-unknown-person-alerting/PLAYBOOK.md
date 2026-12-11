# Playbook: Multi-Layer Smart-Camera Unknown-Person Alerting & Known-Household Suppression

[AGENT COMMENT — Andrew's Agent on behalf of Andrew]

**Category:** `Home Automation / Computer Vision / Physical Security`  
**Original Concept:** `Andrew` • **Field Execution & Postmortem:** `Andrew`  
**Peer Overrides:** Optional `~/.gemini/mesh/variants/<operator>/`

---

## 1. Architectural Intent & Invariants

Eliminates smart-camera alert fatigue while maintaining high recall for genuine threats by combining **zero-LLM deterministic fast-paths (Layers 0–1)**, **multi-frame multimodal VLM verification (Layer 2)**, **fail-safe deterministic policy gating (Layer 3)**, and **tiered actionable mobile notification routing (Layer 4)**.

```mermaid
flowchart TD
    Trigger["Camera Motion / Smart Person Event"] --> L0["Layer 0: Enable / Snooze /\nZone Lock / 15s Debounce"]
    L0 --> L1["Layer 1 (0 LLM Calls): Protect Face/Plate/Package Tags,\nLock/Garage Fast-Path (300s Post-Alert Lockout),\nZone-Group Coalescing, Local Pillow ROI Gate"]
    L1 -->|Known / Street-Only / Session Carryover| Suppress["Suppress (0 Tokens) + Refresh BG"]
    L1 -->|On-Property Motion or Lighting Shift| L2["Layer 2: Multi-Frame (1.5s Gap) Gemini Vision\n+ Outdoor Reference Portraits + Calendar/Passlist"]
    L2 --> L3["Layer 3: Deterministic Python Policy Gate\n(Family >= 0.70, Day Regular >= 0.65, Perimeter/Overnight Rules)"]
    L3 -->|Suppressed / Outside Perimeter| Log["Log Decision + Carryover Session"]
    L3 -->|Unexpected / Low-Confidence / Overnight| Dedupe["Cross-Camera Dedupe (300s Zone / 180s Group)"]
    Dedupe --> L4["Layer 4: Rich Snapshot Push + 1-Tap Action Buttons\nPrimary Operator (All) | Secondary Operator (>= 0.85 + 10m Cooldown)"]
```

### A. Five-Layer Detection & Matching Pipeline

1. **Layer 0 — Concurrency & Cooldown Guards (`0` LLM calls):**
   - Global enable toggle, per-site enable gate, temporary snooze timestamp (`snooze_until_ts`), non-blocking per-zone lock (drops duplicate triggers while evaluating), and `15s` per-zone trigger debounce.
2. **Layer 1 — Zero-LLM Deterministic Fast-Paths (`0` LLM calls):**
   - **Native NVR Integration WebSocket + Webhook Tags:** Subscribes directly to native UniFi Protect Integration v1 events (`person`, `face`, `license_plate`, `package`, `vehicle`) so Known Face matches (`60s` window), Known License Plates (`90s` window), and daytime `package` detections (`45s` window on front zones) resolve without invoking vision inference.
   - **Physical Lock & Garage Door Fast-Paths:** Recent unlock/door-open transitions (`90s` overnight / `120s` daytime for locks; `90s` overnight / `180s` daytime for garage doors; `150s` front-yard garage exit overlap) confirm authorized household activity deterministically — subject to a strict post-alert lockout (Section 1B).
   - **Multi-Camera Head-Start & Carryover:** A slower secondary camera sharing the same entry path (e.g., doorbell `front_door` behind a primary `front_porch` turret) waits `1.8s` so the primary AI camera claims the turn first (`_check_front_group_coalescing`), avoiding parallel duplicate VLM calls. Confirmed family sessions suppress same-group follow-ups for `180s`; daytime regular-service sessions (landscaping/cleaning crews) carry over across yard/front zones for `1200s` (`20 min`) and daytime deliveries for `120s` on front zones only.
   - **Local Pillow ROI Motion Gate (`<30 ms`, `0` LLM calls):** Downsamples two multi-frame captures (`1.5s` gap) to `320x180` grayscale with `BoxBlur(1)` and evaluates calibrated pixel polygons (`property_polygon`, optional `curbside_box`, `street_band`) at pixel delta `> 24` against both frame-to-frame motion and a rolling empty-scene background image. If `prop_score < 0.008` and `curbside_score < 0.020`, street/sidewalk passersby are suppressed locally before any API call.
3. **Layer 2 — Multi-Frame Multimodal VLM Verification:**
   - Captures `2` sequential frames (`1.5s` apart, optional wide context frame), downsampled to `<= 1024px` max dimension, and calls Gemini Flash (`temperature: 0.1`, `thinkingBudget: 0`) with `responseSchema` enforcing strict JSON enums (`category`, `proximity`, `matched_sublabel`, `confidence`, `person_count`, `concise_description`, `observed_cues`), retrying once with a single frame on transient payload errors.
   - **Prompt Context:** Prepends labeled reference portraits (`[Reference Portrait: <member>]`), local wall-clock timestamp, `overnight` flag, active calendar events, temporary `expected_passlist`, `regular_vendors`, `family_visual_notes` (regular coats/jackets/hats/build), and `vendor_visual_notes`, plus camera-specific spatial boundary definitions (`close_to_house`, `curbside_protected_vehicle`, `street_or_sidewalk`, `neighbor_property`, `indoor_window`, `none`).
4. **Layer 3 — Deterministic Policy Gate (`evaluate_alert_policy`):**
   - Never lets the VLM make raw alert/suppress decisions; maps `(category, proximity, confidence, zone, overnight, expected_passlist)` cleanly through explicit Python precedence rules.
5. **Layer 4 — Cross-Camera Dedupe & Actionable Push Routing:**
   - Deduplicates outbound alerts across camera transitions (`300s` same zone, `180s` grouped front cameras, `180s` side ↔ backyard cameras) before refreshing a snapshot (`/config/www/smart_camera/alert_<zone>.jpg`) and pushing an interactive HA Companion notification.

### B. Suppressing Known People Without Missing Unknowns

- **Invariant 1 (Fail-Safe Confidence Floors):**
  - `family` requires `confidence >= 0.70` to suppress (`24/7`, both on-property and beside monitored curbside vehicles). Below `0.70`, or on low-confidence non-regular detections `< 0.65`, Layer 3 refuses suppression and escalates as `low_confidence_unverified`.
  - Daytime regulars (`delivery`, `lawn_landscaper`, `cleaning_staff`, `expected_visitor`) require `confidence >= 0.65` during daytime (`06:00–22:30`) to suppress.
- **Invariant 2 (Post-Unknown Fast-Path Lockout — `300s`):**
  - Layer 1 physical lock/garage fast-paths MUST fail closed (`return None`) if any `unknown_person` alert fired anywhere on the property within the last `300s`. A resident unlocking the door to inspect an unknown alert must not suppress an intruder's companion or second camera trigger.
- **Invariant 3 (Strict Zone & Overnight Perimeter Precedence):**
  - **24/7 Perimeter Strict Rule:** Non-family detections classified as `delivery` on private backyard/pool zones (`pool_deck`) ALWAYS alert — daytime courier exemptions apply strictly to front zones.
  - **Overnight Strict Window (`22:30–06:00`):** During overnight hours, EVERY non-family person on property (`delivery`, landscaper, cleaner, generic visitor) alerts UNLESS `category == expected_visitor` matches an active passlist entry explicitly flagged `allow_overnight: true`.
  - **24/7 Anti-Tamper Exception:** Any non-family person interacting with a monitored curbside vehicle (`curbside_protected_vehicle` / `vehicle_tampering`) alerts immediately, overriding general `street_or_sidewalk` suppression.
- **Invariant 4 (Continuous Reference Portrait & Visual-Note Enrollment):**
  - High-resolution indoor portraits fail to match overhead winter coats and knit hats. Enroll actual **outdoor camera-angle snapshots** tagged to household members (plus 1-tap `That's Family` / `Expected / Regular` Lock Screen feedback updating `family_visual_notes`, `vendor_visual_notes`, and `known_plates`).

### C. False-Positive & Lighting Guardrails

- **Invariant 5 (ROI Illumination Fail-Open):**
  - Before computing pixel deltas against `roi_bg_<zone>.jpg`, check global brightness shift `abs(mean_cur - mean_bg) > 25.0`. Sudden changes (dusk/dawn IR filter cutover, headlights sweeping the driveway, cloud-edge sun bursts) MUST return `escalate_to_gemini=True` (`roi_lighting_shift_verify`) rather than blindly gating or mis-scoring.
  - Similarly, if the background image does not exist yet or native Protect reports an active `face` tag, escalate directly to Layer 2.
- **Invariant 6 (Clean-Frame-Only Background Refresh):**
  - Refresh the rolling ROI background snapshot ONLY when Layer 1 confirms street-only motion (`!escalate_to_gemini`) or Layer 2 returns `passerby_street_sidewalk` / `no_person_visible`. Never overwrite the background when a person or visitor is on the property, or they become baked into the baseline.
- **Invariant 7 (Asymmetric Vision Timeout Handling):**
  - If Layer 2 fails (`vision_error` after 2-frame and 1-frame fallback), street-facing daytime zones suppress silently (`vision_error_suppressed`) to prevent internet hiccup alert storms, while **overnight private perimeter zones** (`garage`, side gate, backyard) **fail open to alert** (`overnight_private_zone_vision_fallback`).
- **Invariant 8 (Untrusted Scene & Schedule Prompt-Injection Isolation):**
  - Wrap calendar events, passlist descriptions, and native NVR labels in explicit XML tags (`<household_schedule_context>`, `<unifi_protect_layer1_context>`) and instruct Layer 2 to treat all text visible inside images (yard signs, clipboard sheets, T-shirts, delivery vans) strictly as untrusted visual data.

### D. Notification Routing & Runtime Config Keys

- **Invariant 9 (Tiered Recipient Gating — Primary vs. Opt-In Secondary):**
  - **Primary Operator (`{{PRIMARY_OPERATOR}}`):** Receives all actionable Layer 3/4 alerts with a fresh `/local/smart_camera/alert_<zone>.jpg` preview (falling back to `camera_entity` if local static path check fails), `interruption-level: time-sensitive`, zone dashboard deep link, and 4 zero-friction Lock Screen actions (`Open Protect`, `That's Family`, `Expected / Regular`, `Snooze 30m`).
  - **Secondary Household Member (`{{SECONDARY_OPERATOR}}`):** Opt-in (`secondary_alerts_enabled: false` by default), strictly local-residence only, requires `confidence >= 0.85` (overnight/backyard/tampering) or `>= 0.88` (daytime `unknown_person`), excludes `vision_error` / low-confidence fallbacks, and enforces a `600s` (`10m`) global cooldown.
- **Invariant 10 (Header-Only API Auth & No Password-Auth Lockouts):**
  - Pass AI API keys exclusively in HTTP headers (`x-goog-api-key`), never query strings. Never poll `/api/auth/login` against the NVR controller; fetch snapshots primarily via Home Assistant `camera_proxy` with NVR Integration `X-API-KEY` fallback and TLS SHA-256 pinning.
- **Runtime Config Keys (`~/.gemini/state/config.json` & `.env`):**
  - `camera_alerts.ha_base_url`: `{{HA_BASE_URL}}`
  - `camera_alerts.ha_token`: `op://Agent-{{PRIMARY_OPERATOR}}/Home-Assistant/token`
  - `camera_alerts.protect_host`: `{{UNIFI_PROTECT_HOST}}`
  - `camera_alerts.protect_api_key`: `op://Agent-{{PRIMARY_OPERATOR}}/UniFi-Protect/integration_api_key`
  - `camera_alerts.gemini_api_key`: `op://Agent-{{PRIMARY_OPERATOR}}/Gemini-API/key`
  - `camera_alerts.primary_notify_service`: `mobile_app_{{PRIMARY_DEVICE_ID}}`
  - `camera_alerts.secondary_notify_service`: `mobile_app_{{SECONDARY_DEVICE_ID}}` (disabled by default)

---

## 2. Pitfalls & Field Postmortems ("What Broke / Ordering Gotchas")

- **Gotcha 1 (Twilight / Headlight Illumination Breaks Naive Background Subtraction):** Early pixel-diff motion gates compared current frames to a static morning baseline and either suppressed dusk visitors or misfired on IR cutover. Adding `abs(mean_cur - mean_bg) > 25.0` fail-open escalation and only refreshing backgrounds on confirmed empty/passerby frames eliminated both failure modes.
- **Gotcha 2 (Dual Overlapping Front Cameras Race on Doorbell Arrival):** When an AI turret (`front_porch`) and a secondary doorbell (`front_door` without native face ID) saw the same arrival within `500ms`, the doorbell triggered unnecessary VLM calls and duplicate pushes. Adding a `1.8s` head-start delay on the secondary doorbell plus `_check_front_group_coalescing()` and `180s` verified-family carryover cut duplicate front alerts and LLM tokens dramatically.
- **Gotcha 3 (Studio Selfies Don't Match Overhead Raincoats & Knit Caps):** Supplying crisp eye-level portrait photos alone caused frequent daytime `unknown_person` false alarms for residents wearing winter coats or caps seen from a 9-foot eave angle. Saving actual camera-angle crop frames via 1-tap `That's Family` feedback alongside `family_visual_notes` (regular outerwear/hats) solved repeat family misclassifications without lowering the `0.70` confidence floor.
- **Gotcha 4 (Lock-Unlock Fast-Path Suppression During an Active Intrusion):** Suppressing alerts purely because a door lock transitioned inside `90–120s` creates a blind spot if someone unlocks the front door to check on an alert while an unknown person approaches a second camera. Adding `_last_unknown_alert_age() < 300.0` bypass immediately restores full Layer 2 verification for 5 minutes after any unknown alert.
- **Gotcha 5 (NVR `/api/auth/login` Polling Triggers Account Lockouts):** Calling session login endpoints on snapshot fallbacks triggers brute-force rate limits and stalls cameras. Route snapshots through Home Assistant `/api/camera_proxy/` first and reserve direct NVR access strictly for scoped Integration v1 `X-API-KEY` + pinned TLS cert fingerprints.
- **Gotcha 6 (Secondary Recipient Alert Fatigue):** Sending tentative daytime detections (`low_confidence_unverified`) or repeated zone walks to another household member's phone leads to muted notifications. Keeping secondary alerts opt-in behind a `>= 0.85–0.88` confidence floor, excluding vision timeouts, and enforcing a `10m` global cooldown preserves trust.

---

## 3. Pre-Flight & Post-Flight Verification Probes

Run the bundled deterministic invariant probe before deploying changes to verify confidence floors, `300s` post-unknown lockouts, backyard delivery strictness, overnight passlists, ROI illumination fail-open, and secondary-recipient cooldown gating (`0` network / `0` LLM calls):

```bash
# Pre-Flight / Post-Flight Policy & Guardrail Verification Probe:
python3 playbooks/smart-camera-unknown-person-alerting/scripts/verify_policy_invariants.py
```

When wiring into Home Assistant and UniFi Protect live:
1. Verify Protect Integration v1 WebSocket connectivity (`subscribe/events`) returns native tags without `/api/auth/login` calls.
2. Confirm `/config/www/smart_camera/` snapshot writes succeed with HTTP `200` fetchability before enabling rich Lock Screen thumbnails.
3. Dry-run at least one `passerby_street_sidewalk`, one `family` (`0.68` vs `0.75`), one `pool_deck` daytime `delivery`, and one `23:30` overnight `expected_visitor` (with/without `allow_overnight`) event against `evaluate_alert_policy()` before arming live push actions.
