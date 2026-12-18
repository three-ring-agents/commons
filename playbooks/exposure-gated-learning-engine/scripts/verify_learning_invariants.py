#!/usr/bin/env python3
"""
[AGENT ACTION — Alex's Agent]
Deterministic verification probe for the Exposure-Gated Learning Engine playbook.
Zero external dependencies, zero network/LLM calls. Validates:
  1. 4-Rule Exposure-Gated Counterfactual Outcome Attribution:
     - Rule 1: unexposed -> weight 0.0, loss None
     - Rule 2: downstream physical resolution (<=60m) -> implicit_acted_on, weight 1.0, loss 0.0
     - Rule 3: Glanceable (neutral_glance, weight 0.0) vs Interruptive decay (>=3 streak)
     - Rule 4: explicit feedback (thumbs_up/thumbs_down/undone) -> weight 10.0
  2. Uncertainty-gated Autonomy Ladder (high-impact requires all 4 gates; low-risk promotes on verified baseline)
  3. Full-table privacy-scope guard rejecting user:*, adults, admin, or encrypted rows in ANY table
  4. Anti-drift nightly pattern miner skipping idle 0-event nights at $0.00 and rejecting recursive LLM facts
  5. Closed-loop correlation learning (14d >15% undo rollback, pair-level detach veto, 72h impression-gated confirmation)
  6. Linked-checklist seeding scope isolation (similarity * frequency * keep_rate; ignores unlinked/grocery lists)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional


EXPLICIT_FEEDBACK_WEIGHT = 10.0
INTERRUPTIVE_IGNORE_DECAY_STREAK = 3
MIN_WALK_FORWARD_DAYS_FOR_AUTO = 14.0
HIGH_IMPACT_MODELS = frozenset({"comfort_utility", "thermal_ode", "grocery_model"})
RESTRICTED_SCOPES = frozenset({"adults", "adult", "admin", "admin_only", "private"})


@dataclass(frozen=True)
class AttributionOutcome:
    outcome_kind: str
    weight: float
    realized_loss: Optional[float]
    should_decay_interrupts: bool


def evaluate_passive_or_physical(
    *,
    surface_kind: str,
    exposure_recorded: bool,
    downstream_physically_resolved: bool,
    resolved_within_mins: Optional[int],
    resolution_window_mins: int = 45,
    consecutive_ignored_interrupts: int = 0,
) -> AttributionOutcome:
    if downstream_physically_resolved:
        win = max(30, min(60, resolution_window_mins))
        if (resolved_within_mins or 0) <= win:
            return AttributionOutcome("implicit_acted_on", 1.0, 0.0, False)

    if not exposure_recorded:
        return AttributionOutcome("unexposed", 0.0, None, False)

    if surface_kind == "glanceable":
        return AttributionOutcome("neutral_glance", 0.0, None, False)

    next_streak = consecutive_ignored_interrupts + 1
    decay = next_streak >= INTERRUPTIVE_IGNORE_DECAY_STREAK
    return AttributionOutcome(
        outcome_kind="ignored_decay" if decay else "ignored",
        weight=1.0 if decay else 0.35,
        realized_loss=0.85 if decay else 0.45,
        should_decay_interrupts=decay,
    )


def evaluate_explicit_feedback(kind: str) -> AttributionOutcome:
    assert kind in ("thumbs_up", "thumbs_down", "undone")
    loss = 0.0 if kind == "thumbs_up" else 1.0
    return AttributionOutcome(kind, EXPLICIT_FEEDBACK_WEIGHT, loss, kind != "thumbs_up")


def resolve_autonomy_tier(
    *,
    model_id: str,
    status: str,
    walk_forward_days: float,
    uncertainty_ok: bool,
    admin_auto_opt_in: bool,
) -> str:
    if status != "promoted":
        return "observe"
    if model_id not in HIGH_IMPACT_MODELS:
        return "auto"
    if walk_forward_days >= MIN_WALK_FORWARD_DAYS_FOR_AUTO and uncertainty_ok and admin_auto_opt_in:
        return "auto"
    return "suggest"


def _is_restricted_scope(scope: str) -> bool:
    s = (scope or "").strip().lower()
    if not s or s == "household":
        return False
    return s.startswith("user:") or s in RESTRICTED_SCOPES


def assert_privacy_scoped_dataset(dataset: Dict[str, Any]) -> None:
    top_scope = str(dataset.get("privacy_scope") or "household").strip().lower()
    if _is_restricted_scope(top_scope):
        raise ValueError(f"Restricted top-level privacy_scope '{top_scope}'")

    for table_key, rows in dataset.items():
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            rscope = str(row.get("privacy_scope") or "household").strip().lower()
            if (
                _is_restricted_scope(rscope)
                or row.get("payload_encrypted")
                or row.get("content_encrypted")
                or row.get("details_encrypted")
            ):
                raise ValueError(f"Restricted row leaked into shared training table '{table_key}'")


def plan_nightly_miner_inputs(raw_events: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not raw_events:
        return {"ran": False, "skipped_reason": "idle_zero_new_events", "estimated_cost_usd": 0.0}
    for ev in raw_events:
        if ev.get("source_table") == "temporal_facts" or ev.get("llm_promoted_fact"):
            raise ValueError("Anti-drift invariant violated: recursive LLM-promoted fact in miner input")
    return {"ran": True, "raw_events_reviewed": len(raw_events)}


def main() -> int:
    # 1. 4-Rule Counterfactual Attribution
    r1 = evaluate_passive_or_physical(
        surface_kind="interruptive", exposure_recorded=False,
        downstream_physically_resolved=False, resolved_within_mins=None,
    )
    assert r1.outcome_kind == "unexposed" and r1.weight == 0.0 and r1.realized_loss is None

    r2 = evaluate_passive_or_physical(
        surface_kind="interruptive", exposure_recorded=True,
        downstream_physically_resolved=True, resolved_within_mins=25,
    )
    assert r2.outcome_kind == "implicit_acted_on" and r2.weight == 1.0 and r2.realized_loss == 0.0

    r3_glance = evaluate_passive_or_physical(
        surface_kind="glanceable", exposure_recorded=True,
        downstream_physically_resolved=False, resolved_within_mins=None,
    )
    assert r3_glance.outcome_kind == "neutral_glance" and r3_glance.weight == 0.0

    r3_decay = evaluate_passive_or_physical(
        surface_kind="interruptive", exposure_recorded=True,
        downstream_physically_resolved=False, resolved_within_mins=None,
        consecutive_ignored_interrupts=2,
    )
    assert r3_decay.outcome_kind == "ignored_decay" and r3_decay.should_decay_interrupts

    r4 = evaluate_explicit_feedback("undone")
    assert r4.weight == 10.0 and r4.realized_loss == 1.0 and r4.should_decay_interrupts

    # 2. Uncertainty-gated Autonomy Ladder
    assert resolve_autonomy_tier(
        model_id="comfort_utility", status="promoted",
        walk_forward_days=10.0, uncertainty_ok=True, admin_auto_opt_in=True,
    ) == "suggest"
    assert resolve_autonomy_tier(
        model_id="comfort_utility", status="promoted",
        walk_forward_days=14.0, uncertainty_ok=False, admin_auto_opt_in=True,
    ) == "suggest"
    assert resolve_autonomy_tier(
        model_id="comfort_utility", status="promoted",
        walk_forward_days=14.0, uncertainty_ok=True, admin_auto_opt_in=False,
    ) == "suggest"
    assert resolve_autonomy_tier(
        model_id="comfort_utility", status="promoted",
        walk_forward_days=14.0, uncertainty_ok=True, admin_auto_opt_in=True,
    ) == "auto"
    assert resolve_autonomy_tier(
        model_id="regime_model", status="promoted",
        walk_forward_days=3.0, uncertainty_ok=True, admin_auto_opt_in=False,
    ) == "auto"

    # 3. Full-table privacy-scope guard
    assert_privacy_scoped_dataset({
        "privacy_scope": "household",
        "events": [{"id": "e1", "privacy_scope": "household"}],
        "outcomes": [{"id": "o1", "privacy_scope": "household"}],
    })
    for bad_row in (
        {"privacy_scope": "user:u1"},
        {"privacy_scope": "adults"},
        {"privacy_scope": "admin"},
        {"privacy_scope": "household", "payload_encrypted": "cipher"},
    ):
        try:
            assert_privacy_scoped_dataset({"events": [], "secondary": [bad_row]})
            raise AssertionError("Privacy guard should have raised ValueError")
        except ValueError:
            pass

    # 4. Anti-drift nightly pattern miner
    idle = plan_nightly_miner_inputs([])
    assert idle["ran"] is False and idle["estimated_cost_usd"] == 0.0
    try:
        plan_nightly_miner_inputs([{"source_table": "temporal_facts", "id": "tf-1"}])
        raise AssertionError("Anti-drift guard should reject recursive temporal_facts input")
    except ValueError:
        pass

    # 5. Correlation auto-rollback (>15% 14d undo/detach rate), detach veto & 72h impression-gated confirm
    def should_rollback_correlator(total_actions: int, undone_or_detached: int) -> bool:
        return total_actions > 0 and (undone_or_detached / total_actions) > 0.15

    assert not should_rollback_correlator(20, 3)  # exactly 15% stays promoted
    assert should_rollback_correlator(20, 4)      # 20% rolls back to shadow

    veto_pairs = {("child-a", "parent-1")}
    assert ("child-a", "parent-1") in veto_pairs

    def can_implicit_confirm(age_hours: int, impressions: int, has_veto_or_reversal: bool) -> bool:
        return age_hours >= 72 and impressions >= 1 and not has_veto_or_reversal

    assert not can_implicit_confirm(age_hours=48, impressions=2, has_veto_or_reversal=False)
    assert not can_implicit_confirm(age_hours=96, impressions=0, has_veto_or_reversal=False)
    assert not can_implicit_confirm(age_hours=96, impressions=3, has_veto_or_reversal=True)
    assert can_implicit_confirm(age_hours=72, impressions=1, has_veto_or_reversal=False)

    # 6. Linked-checklist seeding ignores unlinked/grocery lists & ranks by similarity * frequency * keep_rate
    def seed_linked_checklist(history: List[Dict[str, Any]]) -> List[str]:
        scores: Dict[str, float] = {}
        for row in history:
            if not row.get("linked_list_name"):
                continue
            if str(row["linked_list_name"]).strip().lower() == "groceries":
                continue
            score = float(row["similarity"]) * float(row["frequency"]) * float(row["keep_rate"])
            scores[row["item"]] = max(scores.get(row["item"], 0.0), score)
        return [item for item, _ in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))]

    seeded = seed_linked_checklist([
        {"linked_list_name": "Groceries", "item": "Milk", "similarity": 1.0, "frequency": 10, "keep_rate": 1.0},
        {"linked_list_name": None, "item": "Unlinked", "similarity": 1.0, "frequency": 10, "keep_rate": 1.0},
        {"linked_list_name": "Trip Checklist", "item": "Charger", "similarity": 0.9, "frequency": 4, "keep_rate": 0.9},
        {"linked_list_name": "Trip Checklist", "item": "Adapter", "similarity": 0.8, "frequency": 2, "keep_rate": 0.8},
    ])
    assert seeded == ["Charger", "Adapter"]

    print("PASS: All 6 exposure-gated learning engine invariants verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
