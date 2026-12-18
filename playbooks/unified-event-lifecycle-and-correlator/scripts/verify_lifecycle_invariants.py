#!/usr/bin/env python3
"""
[AGENT ACTION — Alex's Agent]
Deterministic verification probe for the Unified Event Lifecycle playbook.
Zero external dependencies, zero network/LLM calls. Validates:
  1. Monotonic state progression (rejects out-of-order regression; failure/decline vetoes auto-close)
  2. Depth-1 parent/child invariants, strict privacy_scope equality, and full-span rollup
     keeping completed child legs visible (archived_at=None) under active parents
  3. Safe detach preserving explicit containers and writing real child->parent veto edges
     (never self-veto), preventing zombie re-grouping in nightly hygiene
  4. Household-only overarching calendar sync with RFC 5545 exclusive end_date + 1 day
     and Rule-of-Two taint gating
  5. Single visibility truth (archived_at vs time-bounded snooze), Stage-2 candidate
     ID allowlist validation, and user-authored immunity on suppress_noise
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, List, Optional, Set, Tuple


STATE_RANKS: Dict[str, int] = {
    "open": 15,
    "confirmed": 25,
    "in_progress": 35,
    "out_for_delivery": 45,
    "completed": 80,
    "cancelled": 90,
}

FAILURE_OR_DECLINE_TERMS = ("declined", "failed", "exception", "payment_failed", "returned")


@dataclass
class Entity:
    id: str
    title: str
    anchor_date: date
    end_date: Optional[date]
    privacy_scope: str = "household"
    owner_user_id: Optional[str] = None
    source: str = "email"
    lifecycle_state: str = "open"
    state_rank: int = 15
    parent_entity_uid: Optional[str] = None
    archived_at: Optional[str] = None
    calendar_event_id: Optional[str] = None
    snoozed_until_ts: Optional[int] = None
    container_kind: Optional[str] = None


def apply_monotonic_transition(entity: Entity, to_state: str, note: str = "") -> str:
    note_l = note.lower()
    if to_state == "completed" and any(term in note_l for term in FAILURE_OR_DECLINE_TERMS):
        return "vetoed_failure_signal"
    next_rank = STATE_RANKS[to_state]
    if next_rank < entity.state_rank:
        return "rejected_regression"
    entity.lifecycle_state = to_state
    entity.state_rank = next_rank
    return "applied"


def complete_entity(entity: Entity, entities: Dict[str, Entity], mode: str, now_ts: str) -> str:
    if mode == "complete" and entity.parent_entity_uid is not None:
        parent = entities[entity.parent_entity_uid]
        if parent.archived_at is None:
            # Keep completed leg visible under active parent so full-span rollup never shrinks.
            entity.lifecycle_state = "completed"
            entity.state_rank = STATE_RANKS["completed"]
            return "completed_child_visible"
    entity.lifecycle_state = "cancelled" if mode == "dismiss" else "completed"
    entity.state_rank = STATE_RANKS[entity.lifecycle_state]
    entity.archived_at = now_ts
    return "archived"


def attach_child(child: Entity, parent: Entity, entities: Dict[str, Entity]) -> str:
    if child.id == parent.id:
        return "rejected_self_link"
    if parent.parent_entity_uid is not None:
        return "rejected_depth_exceeded"
    if any(e.parent_entity_uid == child.id for e in entities.values()):
        return "rejected_child_has_children"
    if child.privacy_scope != parent.privacy_scope:
        return "rejected_scope_mismatch"
    if child.privacy_scope.startswith("user:") and child.owner_user_id != parent.owner_user_id:
        return "rejected_owner_mismatch"
    child.parent_entity_uid = parent.id
    rollup_parent_span(parent, entities)
    return "attached"


def rollup_parent_span(parent: Entity, entities: Dict[str, Entity]) -> None:
    children = [
        e for e in entities.values()
        if e.parent_entity_uid == parent.id and e.lifecycle_state != "cancelled"
    ]
    if not children:
        return
    parent.anchor_date = min(c.anchor_date for c in children)
    parent.end_date = max(c.end_date or c.anchor_date for c in children)


@dataclass
class DetachResult:
    status: str
    veto_edges: List[Tuple[str, str]] = field(default_factory=list)


def detach_child(
    child: Entity, parent: Entity, entities: Dict[str, Entity], now_ts: str
) -> DetachResult:
    if child.parent_entity_uid != parent.id:
        return DetachResult("not_attached")
    child.parent_entity_uid = None
    veto = (child.id, parent.id)
    assert veto[0] != veto[1], "Detach veto must link child->parent, never self-veto"
    remaining = [
        e for e in entities.values()
        if e.parent_entity_uid == parent.id and e.archived_at is None
    ]
    if remaining:
        rollup_parent_span(parent, entities)
        # Do NOT collapse/archive the surviving sibling on explicit containers.
        return DetachResult("detached_parent_retained", [veto])
    parent.archived_at = now_ts
    return DetachResult("detached_empty_parent_archived", [veto])


def plan_overarching_calendar_sync(
    parent: Entity, children: List[Entity], verified_auto_sync: bool
) -> Dict[str, object]:
    if parent.privacy_scope != "household":
        return {"action": "blocked_non_household_scope"}
    start = parent.anchor_date
    end_inclusive = parent.end_date or parent.anchor_date
    end_exclusive = end_inclusive + timedelta(days=1)
    all_trusted_or_linked = all(
        c.source in ("user", "calendar", "ics_feed") or c.calendar_event_id is not None
        for c in children
    )
    if all_trusted_or_linked and verified_auto_sync:
        return {
            "action": "direct_upsert_span",
            "family_agent_key": f"lifecycle:container:{parent.id}",
            "start_date": start.isoformat(),
            "end_date_exclusive": end_exclusive.isoformat(),
        }
    return {
        "action": "enqueue_pending_approval",
        "family_agent_key": f"lifecycle:container:{parent.id}",
        "start_date": start.isoformat(),
        "end_date_exclusive": end_exclusive.isoformat(),
    }


def is_visible_active(entity: Entity, now_ts: int) -> bool:
    if entity.archived_at is not None:
        return False
    if entity.snoozed_until_ts is not None and entity.snoozed_until_ts > now_ts:
        return False
    return True


def validate_stage2_attach(target_parent_uid: str, allowed_candidate_ids: Set[str]) -> bool:
    return target_parent_uid in allowed_candidate_ids


def can_hygiene_suppress_noise(entity: Entity) -> bool:
    if entity.source in ("user", "manual"):
        return False
    if entity.calendar_event_id is not None:
        return False
    return True


def main() -> int:
    # 1. Monotonic state machine & failure veto
    pkg = Entity("pkg-1", "Shipment", date(2026, 8, 10), None)
    assert apply_monotonic_transition(pkg, "completed", "Delivered to porch") == "applied"
    assert apply_monotonic_transition(pkg, "in_progress", "Late transit scan") == "rejected_regression"
    bill = Entity("bill-1", "Utility Bill", date(2026, 8, 12), None)
    assert apply_monotonic_transition(bill, "completed", "Payment declined") == "vetoed_failure_signal"

    # 2. Depth-1, strict privacy_scope equality, full-span rollup with completed leg visible
    parent = Entity("trip-1", "Family Trip", date(2026, 8, 14), date(2026, 8, 19), container_kind="trip")
    leg1 = Entity("leg-1", "Outbound Flight", date(2026, 8, 14), date(2026, 8, 14), source="calendar")
    leg2 = Entity("leg-2", "Return Flight", date(2026, 8, 19), date(2026, 8, 19), source="calendar")
    priv_leg = Entity("leg-p", "Private Errand", date(2026, 8, 16), date(2026, 8, 16), privacy_scope="user:u1", owner_user_id="u1")
    nested_child = Entity("leg-n", "Nested", date(2026, 8, 15), date(2026, 8, 15))
    entities = {e.id: e for e in (parent, leg1, leg2, priv_leg, nested_child)}

    assert attach_child(priv_leg, parent, entities) == "rejected_scope_mismatch"
    assert attach_child(leg1, parent, entities) == "attached"
    assert attach_child(leg2, parent, entities) == "attached"
    assert attach_child(nested_child, leg1, entities) == "rejected_depth_exceeded"
    assert attach_child(parent, nested_child, entities) == "rejected_child_has_children"

    assert complete_entity(leg1, entities, "complete", "2026-08-14T15:00:00Z") == "completed_child_visible"
    assert leg1.archived_at is None
    rollup_parent_span(parent, entities)
    assert parent.anchor_date == date(2026, 8, 14) and parent.end_date == date(2026, 8, 19)

    # 3. Household-only overarching calendar sync + exclusive end_date + 1 day + taint gate
    sync_trusted = plan_overarching_calendar_sync(parent, [leg1, leg2], verified_auto_sync=True)
    assert sync_trusted["action"] == "direct_upsert_span"
    assert sync_trusted["end_date_exclusive"] == "2026-08-20"
    untrusted_leg = Entity("leg-u", "Email Confirmation", date(2026, 8, 16), date(2026, 8, 17), source="email")
    sync_untrusted = plan_overarching_calendar_sync(parent, [leg1, untrusted_leg], verified_auto_sync=True)
    assert sync_untrusted["action"] == "enqueue_pending_approval"
    priv_parent = Entity("trip-p", "Private Trip", date(2026, 9, 1), date(2026, 9, 3), privacy_scope="adults")
    assert plan_overarching_calendar_sync(priv_parent, [], verified_auto_sync=True)["action"] == "blocked_non_household_scope"

    # 4. Safe detach retains surviving sibling, updates span & emits child->parent veto
    det = detach_child(leg2, parent, entities, "2026-08-14T16:00:00Z")
    assert det.status == "detached_parent_retained"
    assert det.veto_edges == [("leg-2", "trip-1")]
    assert leg1.archived_at is None and parent.archived_at is None
    assert parent.anchor_date == date(2026, 8, 14) and parent.end_date == date(2026, 8, 14)
    assert plan_overarching_calendar_sync(parent, [leg1], verified_auto_sync=True)["end_date_exclusive"] == "2026-08-15"

    # 5. Single visibility truth, Stage-2 allowlist & user-authored hygiene immunity
    snoozed = Entity("s-1", "Snoozed", date(2026, 8, 20), None, snoozed_until_ts=2000)
    assert not is_visible_active(snoozed, now_ts=1000)
    assert is_visible_active(snoozed, now_ts=3000)
    assert validate_stage2_attach("trip-1", {"trip-1", "trip-2"})
    assert not validate_stage2_attach("hallucinated-id", {"trip-1", "trip-2"})
    assert not can_hygiene_suppress_noise(Entity("u-1", "Manual", date(2026, 8, 20), None, source="user"))
    assert not can_hygiene_suppress_noise(Entity("c-1", "Cal", date(2026, 8, 20), None, source="email", calendar_event_id="evt-1"))
    assert can_hygiene_suppress_noise(Entity("n-1", "Promo", date(2026, 8, 20), None, source="email"))

    print("PASS: All 5 unified event lifecycle invariants verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
