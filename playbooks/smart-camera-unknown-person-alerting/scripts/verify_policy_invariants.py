#!/usr/bin/env python3
"""
[AGENT ACTION — Andrew's Agent]
Deterministic verification probe for the Smart-Camera Unknown-Person Alerting playbook.
Zero external dependencies, zero network/LLM calls. Validates Layer 1-4 safety invariants:
  1. Confidence floors (family >= 0.70, daytime regulars >= 0.65; alert below floor)
  2. Post-unknown-alert 300s lockout on physical lock/garage fast-paths
  3. 24/7 strict alert for delivery workers on private backyard zone (pool_deck)
  4. Overnight strict mode (22:30-06:00) requiring explicit allow_overnight passlist
  5. ROI global luminance-shift (>25.0) fail-open escalation
  6. Opt-in secondary household notification bar (>= 0.85/0.88) & 10m cooldown
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple


def evaluate_roi_gate(
    prop_score: float,
    curb_score: float,
    mean_cur: float,
    mean_bg: Optional[float],
    has_native_face: bool = False,
) -> Tuple[bool, str]:
    """Reference Layer 1 ROI + lighting-shift fail-open gate."""
    if has_native_face:
        return True, "protect_native_face_detected"
    if mean_bg is None:
        return True, "roi_bg_uninitialized"
    if abs(mean_cur - mean_bg) > 25.0:
        return True, "roi_lighting_shift_verify"
    if prop_score < 0.008 and curb_score < 0.020:
        return False, "layer1_local_roi_street_only"
    return True, "layer1_roi_on_property_motion"


def check_lock_fastpath(
    zone: str,
    lock_transition_age_s: Optional[float],
    last_unknown_alert_age_s: Optional[float],
    overnight: bool,
) -> Optional[str]:
    """Reference Layer 1 physical lock fast-path with mandatory 300s post-alert lockout."""
    if last_unknown_alert_age_s is not None and last_unknown_alert_age_s < 300.0:
        return None
    window = 90.0 if overnight else 120.0
    if zone in ("front_porch", "front_door") and lock_transition_age_s is not None and lock_transition_age_s <= window:
        return "door_unlock_fastpath"
    return None


def evaluate_policy(
    zone: str,
    category: str,
    proximity: str,
    confidence: float,
    person_count: int = 1,
    overnight: bool = False,
    matched_sublabel: str = "",
    overnight_passlist: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Reference Layer 3 deterministic policy gate."""
    if category == "vision_error":
        if overnight and zone in ("garage", "right_side_gate", "pool_deck"):
            return {"decision": "alerted", "reason": "overnight_private_zone_vision_fallback", "confidence": confidence}
        return {"decision": "suppressed", "reason": "vision_error_suppressed", "confidence": confidence}

    if category == "no_person_visible" or person_count == 0:
        return {"decision": "suppressed", "reason": "no_person_visible", "confidence": confidence}

    if category == "vehicle_tampering" or (proximity == "curbside_protected_vehicle" and category != "family"):
        return {"decision": "alerted", "reason": "curbside_vehicle_tampering", "confidence": confidence}

    if category == "passerby_street_sidewalk" or proximity in ("street_or_sidewalk", "neighbor_property", "indoor_window", "none"):
        return {"decision": "suppressed", "reason": f"outside_property_perimeter:{proximity}", "confidence": confidence}

    if category == "family" and confidence >= 0.70:
        return {"decision": "suppressed", "reason": "family_recognized", "confidence": confidence}

    if zone == "pool_deck" and category == "delivery":
        return {"decision": "alerted", "reason": "pool_deck_delivery_perimeter_alert", "confidence": confidence}

    if overnight:
        sub_low = matched_sublabel.strip().lower()
        for entry in overnight_passlist or []:
            if entry.get("allow_overnight"):
                lbl = str(entry.get("label") or "").strip().lower()
                if not sub_low or not lbl or lbl in sub_low or sub_low in lbl:
                    return {"decision": "suppressed", "reason": "overnight_passlist_match", "confidence": confidence}
        return {"decision": "alerted", "reason": "overnight_non_family_person", "confidence": confidence}

    if category in ("delivery", "lawn_landscaper", "cleaning_staff", "expected_visitor") and confidence >= 0.65:
        return {"decision": "suppressed", "reason": f"daytime_regular_{category}", "confidence": confidence}

    return {
        "decision": "alerted",
        "reason": "unknown_or_unexpected_person" if confidence >= 0.65 else "low_confidence_unverified",
        "confidence": confidence,
    }


def should_notify_secondary(
    result: Dict[str, Any],
    category: str,
    enabled: bool,
    seconds_since_last_secondary_alert: Optional[float],
    min_unknown_confidence: float = 0.88,
) -> Tuple[bool, str]:
    """Reference Layer 4 secondary household notification gate."""
    if not enabled:
        return False, "secondary_alerts_disabled"
    reason = str(result.get("reason") or "")
    conf = float(result.get("confidence", 0.0) or 0.0)
    if category == "vision_error" or reason in ("low_confidence_unverified", "overnight_private_zone_vision_fallback"):
        return False, "vision_error_excluded"
    if seconds_since_last_secondary_alert is not None and seconds_since_last_secondary_alert < 600.0:
        return False, "secondary_cooldown_10m"
    if category == "vehicle_tampering" and conf >= 0.85:
        return True, "high_conf_vehicle_alert"
    if reason in ("overnight_non_family_person", "pool_deck_delivery_perimeter_alert") and conf >= 0.85:
        return True, "high_conf_perimeter_or_overnight"
    if category == "unknown_person" and conf >= min_unknown_confidence:
        return True, "high_conf_unknown_person"
    return False, "below_high_confidence_bar"


def run_all_checks() -> None:
    # 1. Family confidence floor (< 0.70 alerts; < 0.65 flagged low_confidence_unverified; >= 0.70 suppresses)
    r_vlow_fam = evaluate_policy("front_porch", "family", "close_to_house", 0.64)
    assert r_vlow_fam["decision"] == "alerted" and r_vlow_fam["reason"] == "low_confidence_unverified", r_vlow_fam
    r_low_fam = evaluate_policy("front_porch", "family", "close_to_house", 0.69)
    assert r_low_fam["decision"] == "alerted" and r_low_fam["reason"] == "unknown_or_unexpected_person", r_low_fam
    r_ok_fam = evaluate_policy("front_porch", "family", "close_to_house", 0.70)
    assert r_ok_fam["decision"] == "suppressed" and r_ok_fam["reason"] == "family_recognized", r_ok_fam

    # 2. Daytime regular floor (0.64 alerts, 0.65 suppresses)
    r_low_del = evaluate_policy("front_porch", "delivery", "close_to_house", 0.64)
    assert r_low_del["decision"] == "alerted", r_low_del
    r_ok_del = evaluate_policy("front_porch", "delivery", "close_to_house", 0.65)
    assert r_ok_del["decision"] == "suppressed", r_ok_del

    # 3. 24/7 backyard delivery alert (even at 0.99 daytime confidence)
    r_backyard = evaluate_policy("pool_deck", "delivery", "close_to_house", 0.99, overnight=False)
    assert r_backyard["decision"] == "alerted" and r_backyard["reason"] == "pool_deck_delivery_perimeter_alert", r_backyard

    # 4. Overnight strictness vs allow_overnight passlist
    r_night_del = evaluate_policy("front_porch", "delivery", "close_to_house", 0.95, overnight=True)
    assert r_night_del["decision"] == "alerted" and r_night_del["reason"] == "overnight_non_family_person", r_night_del
    r_night_no_pass = evaluate_policy(
        "front_porch", "expected_visitor", "close_to_house", 0.95, overnight=True,
        matched_sublabel="Guest", overnight_passlist=[{"label": "Guest", "allow_overnight": False}],
    )
    assert r_night_no_pass["decision"] == "alerted", r_night_no_pass
    r_night_pass = evaluate_policy(
        "front_porch", "expected_visitor", "close_to_house", 0.95, overnight=True,
        matched_sublabel="Guest", overnight_passlist=[{"label": "Guest", "allow_overnight": True}],
    )
    assert r_night_pass["decision"] == "suppressed" and r_night_pass["reason"] == "overnight_passlist_match", r_night_pass

    # 5. Lock fast-path 300s lockout after unknown_person alert
    assert check_lock_fastpath("front_door", 20.0, None, False) == "door_unlock_fastpath"
    assert check_lock_fastpath("front_door", 20.0, 120.0, False) is None
    assert check_lock_fastpath("front_door", 20.0, 305.0, False) == "door_unlock_fastpath"

    # 6. ROI street-only suppression vs lighting shift fail-open
    esc_street, rsn_street = evaluate_roi_gate(prop_score=0.002, curb_score=0.004, mean_cur=112.0, mean_bg=110.0)
    assert esc_street is False and rsn_street == "layer1_local_roi_street_only"
    esc_shift, rsn_shift = evaluate_roi_gate(prop_score=0.001, curb_score=0.001, mean_cur=145.0, mean_bg=110.0)
    assert esc_shift is True and rsn_shift == "roi_lighting_shift_verify"

    # 7. Secondary household notification high-confidence & cooldown gate
    unk_med = {"decision": "alerted", "reason": "unknown_or_unexpected_person", "confidence": 0.80}
    unk_hi = {"decision": "alerted", "reason": "unknown_or_unexpected_person", "confidence": 0.91}
    assert should_notify_secondary(unk_med, "unknown_person", True, None)[0] is False
    assert should_notify_secondary(unk_hi, "unknown_person", True, None)[0] is True
    assert should_notify_secondary(unk_hi, "unknown_person", True, 300.0)[0] is False
    assert should_notify_secondary(unk_hi, "unknown_person", True, 605.0)[0] is True

    print("ALL_SMART_CAMERA_PLAYBOOK_INVARIANTS_PASSED (7/7 suites)")


if __name__ == "__main__":
    run_all_checks()
