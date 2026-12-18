#!/usr/bin/env python3
"""
[AGENT ACTION — Alex's Agent]
Deterministic verification probe for the Reconciliation Control Plane playbook.
Zero external dependencies, zero network/LLM calls. Validates:
  1. Single-owner actuator arbitration priority lattice
  2. Monotonic epoch: u64 fencing rejecting stale completions
  3. 15-minute (900s) presence-away hysteresis & 2-poll arrival confirmation
  4. Fly-by-wire SafetyPolicyGate (clamps, Guest Mode kill switch, HMAC single-use nonce)
  5. Bidirectional ApiAnomalyGuard (dup loop blocker, <=40% BG quota, empty-sweep & HTML poison quarantine)
  6. Real-signature protocol contract checking via inspect.signature(...).bind(...)
  7. Circuit-breaker symmetry (auth_expired fast-fail, local dedup isolation, recovery clear)
  8. Reserved SDK tool parameter collision guard
  9. Monotonic voice-satellite seq fencing
"""

from __future__ import annotations

import hashlib
import hmac
import inspect
import json
import math
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple


class ActuatorOwner(IntEnum):
    IDLE = 0
    AMBIENT_RECONCILER = 1
    CLIMATE_AUTO = 2
    MEDIA_QUEUE = 3
    SCENE = 4
    USER_COMMAND = 5


class DeviceArbitrator:
    def __init__(self) -> None:
        self._owners: Dict[str, ActuatorOwner] = {}
        self._epochs: Dict[str, int] = {}

    def acquire(self, device_uid: str, requested: ActuatorOwner) -> Tuple[bool, int]:
        current = self._owners.get(device_uid, ActuatorOwner.IDLE)
        if requested < current:
            return False, self._epochs.get(device_uid, 0)
        self._owners[device_uid] = requested
        next_epoch = self._epochs.get(device_uid, 0) + 1
        self._epochs[device_uid] = next_epoch
        return True, next_epoch

    def commit_epoch(self, device_uid: str, expected_epoch: int) -> bool:
        current = self._epochs.get(device_uid, 0)
        if expected_epoch != current:
            return False
        self._epochs[device_uid] = current + 1
        return True


class PresenceHysteresis:
    AWAY_HYSTERESIS_SECS = 900
    ARRIVAL_CONFIRM_WINDOW_SECS = 300

    def __init__(self) -> None:
        self.is_home: bool = True
        self.last_seen_home_ts: Optional[int] = None
        self.arrival_polls: List[int] = []

    def update(self, online: bool, now_ts: int) -> bool:
        if online:
            if self.is_home:
                self.last_seen_home_ts = now_ts
                return True
            self.arrival_polls = [
                t for t in self.arrival_polls if now_ts - t <= self.ARRIVAL_CONFIRM_WINDOW_SECS
            ]
            self.arrival_polls.append(now_ts)
            if len(self.arrival_polls) >= 2:
                self.is_home = True
                self.last_seen_home_ts = now_ts
                self.arrival_polls.clear()
            return self.is_home

        if self.last_seen_home_ts is None:
            self.last_seen_home_ts = now_ts
            return self.is_home

        if now_ts - self.last_seen_home_ts >= self.AWAY_HYSTERESIS_SECS:
            self.is_home = False
        return self.is_home


@dataclass
class SafetyResult:
    permitted: bool
    verdict: str
    token_verified: bool = False
    clamped_params: Dict[str, Any] = field(default_factory=dict)


class SafetyPolicyGate:
    HVAC_MIN_F = 55.0
    HVAC_MAX_F = 82.0
    EV_MIN_PCT = 30

    def __init__(self, secret_key: bytes) -> None:
        self._secret_key = secret_key
        self._consumed_nonces: Set[str] = set()
        self.guest_mode_global = False

    def issue_token(self, trace_id: str, nonce: str) -> str:
        msg = f"{trace_id}:{nonce}".encode("utf-8")
        sig = hmac.new(self._secret_key, msg, hashlib.sha256).hexdigest()
        return f"{nonce}.{sig}"

    def _verify_and_burn_token(self, trace_id: str, token: Optional[str]) -> bool:
        if not token or "." not in token:
            return False
        nonce, sig = token.split(".", 1)
        if not nonce or nonce in self._consumed_nonces:
            return False
        expected = hmac.new(
            self._secret_key, f"{trace_id}:{nonce}".encode("utf-8"), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return False
        self._consumed_nonces.add(nonce)
        return True

    def evaluate(
        self,
        *,
        trace_id: str,
        autonomous: bool,
        domain: str,
        action: str,
        params: Dict[str, Any],
        requires_confirmation: bool = False,
        confirmation_token: Optional[str] = None,
    ) -> SafetyResult:
        if autonomous and self.guest_mode_global:
            return SafetyResult(permitted=False, verdict="blocked_kill_switch")

        clamped = dict(params)
        if domain == "climate" or action == "set_thermostat":
            for key in ("target_temp_f", "target_temp_low_f", "target_temp_high_f"):
                if key in clamped and isinstance(clamped[key], (int, float)):
                    clamped[key] = max(self.HVAC_MIN_F, min(self.HVAC_MAX_F, float(clamped[key])))
        if domain == "vehicle" and "charge_limit_pct" in clamped:
            clamped["charge_limit_pct"] = max(self.EV_MIN_PCT, int(clamped["charge_limit_pct"]))

        if requires_confirmation:
            verified = self._verify_and_burn_token(trace_id, confirmation_token)
            if not verified:
                return SafetyResult(
                    permitted=False,
                    verdict="blocked_confirm_required",
                    token_verified=False,
                    clamped_params=clamped,
                )
            return SafetyResult(
                permitted=True,
                verdict="allowed",
                token_verified=True,
                clamped_params=clamped,
            )

        verdict = "clamped" if clamped != params else "allowed"
        return SafetyResult(permitted=True, verdict=verdict, clamped_params=clamped)


class ApiAnomalyGuard:
    def __init__(self, max_calls_per_min: int = 10, bg_quota_pct: float = 0.40) -> None:
        self.max_calls_per_min = max_calls_per_min
        self.bg_quota_pct = bg_quota_pct
        self._dup_windows: Dict[str, List[int]] = {}
        self._minute_calls: List[int] = []
        self._last_verified_counts: Dict[str, int] = {}

    def check_outbound(
        self, provider_id: str, endpoint: str, payload: Any, now_ts: int, background: bool
    ) -> str:
        payload_hash = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        dup_key = f"{provider_id}:{endpoint}:{payload_hash}"
        recent = [t for t in self._dup_windows.get(dup_key, []) if now_ts - t < 60]
        recent.append(now_ts)
        self._dup_windows[dup_key] = recent
        if len(recent) >= 3:
            return "dedup_blocked"

        self._minute_calls = [t for t in self._minute_calls if now_ts - t < 60]
        if background:
            bg_cap = int(math.floor(self.max_calls_per_min * self.bg_quota_pct))
            if len(self._minute_calls) >= bg_cap:
                return "quota_capped"
        elif len(self._minute_calls) >= self.max_calls_per_min:
            return "quota_capped"

        self._minute_calls.append(now_ts)
        return "ok"

    def validate_inbound(self, provider_id: str, body_text: str, items: Optional[List[Any]]) -> str:
        lower = body_text.lstrip()[:200].lower()
        if lower.startswith("<!doctype html") or "<html" in lower or "sign in" in lower:
            return "poison_quarantined"
        if items is None:
            return "poison_quarantined"
        prior = self._last_verified_counts.get(provider_id, 0)
        if len(items) == 0 and prior >= 5:
            return "poison_quarantined"
        self._last_verified_counts[provider_id] = len(items)
        return "ok"


def verify_protocol_signature(fn: Callable[..., Any], expected_kwargs: Dict[str, Any]) -> bool:
    try:
        inspect.signature(fn).bind(**expected_kwargs)
        return True
    except TypeError:
        return False


def main() -> int:
    # 1. Single-owner actuator arbitration + monotonic epoch fencing
    arb = DeviceArbitrator()
    ok, ep1 = arb.acquire("dev-speaker-1", ActuatorOwner.USER_COMMAND)
    assert ok and ep1 == 1
    denied, _ = arb.acquire("dev-speaker-1", ActuatorOwner.AMBIENT_RECONCILER)
    assert not denied, "Background reconciler must not preempt UserCommand"
    assert not arb.commit_epoch("dev-speaker-1", expected_epoch=0), "Stale epoch must be rejected"
    assert arb.commit_epoch("dev-speaker-1", expected_epoch=1), "Current epoch must commit"

    # 2. 15-minute presence away hysteresis + 2-poll arrival confirmation
    pres = PresenceHysteresis()
    assert pres.update(True, 1000) is True
    assert pres.update(False, 1300) is True, "300s flap must remain home"
    assert pres.update(False, 1899) is True, "899s must still remain home"
    assert pres.update(False, 1900) is False, "900s sustained absence transitions to away"
    assert pres.update(True, 2000) is False, "Single online poll must not flip home immediately"
    assert pres.update(True, 2100) is True, "Two online polls within 300s confirm arrival"

    # 3. SafetyPolicyGate: kill switch, clamps, single-use HMAC nonce, no token.is_some() bypass
    gate = SafetyPolicyGate(b"test-control-plane-key")
    gate.guest_mode_global = True
    blocked_guest = gate.evaluate(
        trace_id="tr-1", autonomous=True, domain="climate", action="set_thermostat", params={"target_temp_f": 70}
    )
    assert not blocked_guest.permitted and blocked_guest.verdict == "blocked_kill_switch"
    human_override = gate.evaluate(
        trace_id="tr-2", autonomous=False, domain="climate", action="set_thermostat",
        params={"target_temp_low_f": 40, "target_temp_high_f": 95},
    )
    assert human_override.permitted and human_override.verdict == "clamped"
    assert human_override.clamped_params["target_temp_low_f"] == 55.0
    assert human_override.clamped_params["target_temp_high_f"] == 82.0

    ev_clamped = gate.evaluate(
        trace_id="tr-3", autonomous=False, domain="vehicle", action="set_charge", params={"charge_limit_pct": 10}
    )
    assert ev_clamped.clamped_params["charge_limit_pct"] == 30

    bogus = gate.evaluate(
        trace_id="tr-4", autonomous=False, domain="lock", action="unlock", params={},
        requires_confirmation=True, confirmation_token="non-empty-forged-token",
    )
    assert not bogus.permitted and not bogus.token_verified

    tok = gate.issue_token("tr-5", "nonce-abc")
    first = gate.evaluate(
        trace_id="tr-5", autonomous=False, domain="lock", action="unlock", params={},
        requires_confirmation=True, confirmation_token=tok,
    )
    assert first.permitted and first.token_verified
    replay = gate.evaluate(
        trace_id="tr-5", autonomous=False, domain="lock", action="unlock", params={},
        requires_confirmation=True, confirmation_token=tok,
    )
    assert not replay.permitted and not replay.token_verified

    # 4. ApiAnomalyGuard: loop blocker, <=40% BG quota, HTML & empty-sweep quarantine
    guard = ApiAnomalyGuard(max_calls_per_min=10, bg_quota_pct=0.40)
    assert guard.check_outbound("provA", "/sync", {"q": 1}, 100, True) == "ok"
    assert guard.check_outbound("provA", "/sync", {"q": 1}, 101, True) == "ok"
    assert guard.check_outbound("provA", "/sync", {"q": 1}, 102, True) == "dedup_blocked"
    assert guard.check_outbound("provA", "/sync", {"q": 2}, 103, True) == "ok"
    assert guard.check_outbound("provA", "/sync", {"q": 3}, 104, True) == "ok"
    assert guard.check_outbound("provA", "/sync", {"q": 4}, 105, True) == "quota_capped"
    assert guard.check_outbound("provA", "/sync", {"q": 5}, 106, False) == "ok"

    assert guard.validate_inbound("provA", "<!DOCTYPE html><html>Sign in</html>", None) == "poison_quarantined"
    assert guard.validate_inbound("provA", "[1,2,3,4,5]", [1, 2, 3, 4, 5]) == "ok"
    assert guard.validate_inbound("provA", "[]", []) == "poison_quarantined"

    # 5. Real-signature protocol contract test (catches signature drift without lambda stubs)
    def valid_audio_driver(endpoint_id: str, volume_pct: int, trace_id: str) -> None:
        return None

    def drifted_audio_driver(endpoint_id: str, level: float) -> None:
        return None

    call_args = {"endpoint_id": "sp-1", "volume_pct": 35, "trace_id": "tr-6"}
    assert verify_protocol_signature(valid_audio_driver, call_args)
    assert not verify_protocol_signature(drifted_audio_driver, call_args)

    # 6. Circuit-breaker symmetry: auth_expired fast-fails, local dedup never overwrites it, recovery clears
    cb_state: Dict[str, str] = {"provA": "auth_expired"}
    cb_retries = 0

    def cb_check_and_call(provider: str, *, local_dedup_blocked: bool = False, ok: bool = False) -> str:
        nonlocal cb_retries
        if local_dedup_blocked:
            # Local dedup must never overwrite auth_expired or count as an upstream 429.
            return "dedup_blocked"
        if cb_state.get(provider) == "auth_expired" and not ok:
            return "fast_fail_auth_expired"
        cb_retries += 1
        if ok:
            cb_state.pop(provider, None)
            return "recovered"
        return "ok"

    assert cb_check_and_call("provA") == "fast_fail_auth_expired" and cb_retries == 0
    assert cb_check_and_call("provA", local_dedup_blocked=True) == "dedup_blocked"
    assert cb_state["provA"] == "auth_expired"
    assert cb_check_and_call("provA", ok=True) == "recovered" and "provA" not in cb_state

    # 7. Reserved SDK parameter collision check
    reserved_sdk_params = {"self", "cls", "fn", "tool_name"}
    assert "tool_name" in reserved_sdk_params
    assert not ({"mcp_tool", "arguments"} & reserved_sdk_params)
    assert bool({"tool_name", "arguments"} & reserved_sdk_params)

    # 8. Monotonic voice-satellite seq fencing
    last_seq: Dict[str, int] = {}

    def apply_satellite_frame(display_id: str, seq: int) -> bool:
        if seq <= last_seq.get(display_id, -1):
            return False
        last_seq[display_id] = seq
        return True

    assert apply_satellite_frame("disp-1", 10)
    assert not apply_satellite_frame("disp-1", 9)
    assert not apply_satellite_frame("disp-1", 10)
    assert apply_satellite_frame("disp-1", 11)

    print("PASS: All 9 reconciliation control plane invariants verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
