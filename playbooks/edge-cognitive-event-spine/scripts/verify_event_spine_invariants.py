#!/usr/bin/env python3
"""
[AGENT ACTION — Alex's Agent]
Deterministic verification probe for the Edge-Driven Cognitive Event Spine playbook.
Zero external dependencies, zero network/LLM calls. Validates:
  1. Tier 0 Edge Normalizer: future-skew rejection (>300s), rate caps (>6/min),
     5s burst coalescing, and flap quarantine (>=3 reversals in 600s -> 3600s block)
  2. Quarantined Watch 0-token prefilter + mandatory taint clamping (tainted=True
     clamps AutoIntent / EscalateToAgy down to SuggestIntent)
  3. Central pre-call LlmBudgetLedger caps ($1.00/day, 12 BG agent runs/day)
  4. Strict EventScope visibility matrix across Household, AdultsOnly, AdminOnly, User(id)
  5. Durable push coalescing (merges rapid transitions until deliver_after_utc, deduplicates digests)
  6. Scoped candidate ID allowlist on quarantined watch extracts
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, List, Optional, Tuple


class Tier0EdgeNormalizer:
    COALESCE_WINDOW_SECS = 5
    MAX_PER_MIN = 6
    FLAP_WINDOW_SECS = 600
    FLAP_REVERSAL_THRESHOLD = 3
    FLAP_QUARANTINE_SECS = 3600
    MAX_FUTURE_SKEW_SECS = 300

    def __init__(self) -> None:
        self._last_emit_ts: Dict[Tuple[str, str], int] = {}
        self._source_ts: Dict[str, Deque[int]] = {}
        self._state_hist: Dict[str, Deque[Tuple[int, str]]] = {}
        self._quarantined_until: Dict[str, int] = {}

    def ingest(self, source_key: str, state_sig: str, occurred_at: int, now_ts: int) -> str:
        if occurred_at - now_ts > self.MAX_FUTURE_SKEW_SECS:
            return "rejected_future_skew"

        if now_ts < self._quarantined_until.get(source_key, 0):
            return "rejected_flap_quarantined"

        ts_q = self._source_ts.setdefault(source_key, deque())
        while ts_q and now_ts - ts_q[0] >= 60:
            ts_q.popleft()
        if len(ts_q) >= self.MAX_PER_MIN:
            return "rejected_rate_limited"
        ts_q.append(now_ts)

        hist = self._state_hist.setdefault(source_key, deque())
        while hist and now_ts - hist[0][0] > self.FLAP_WINDOW_SECS:
            hist.popleft()
        hist.append((now_ts, state_sig))
        reversals = 0
        prev: Optional[str] = None
        for _, sig in hist:
            if prev is not None and sig != prev:
                reversals += 1
            prev = sig
        if reversals >= self.FLAP_REVERSAL_THRESHOLD:
            self._quarantined_until[source_key] = now_ts + self.FLAP_QUARANTINE_SECS
            return "rejected_flap_quarantined"

        burst_key = (source_key, state_sig)
        last_ts = self._last_emit_ts.get(burst_key)
        if last_ts is not None and (now_ts - last_ts) <= self.COALESCE_WINDOW_SECS:
            return "buffered_coalesce"

        self._last_emit_ts[burst_key] = now_ts
        return "emitted"


def watch_prefilter_matches(keywords: List[str], sender: str, subject: str, excerpt: str) -> bool:
    hay = f"{sender} {subject} {excerpt}".lower()
    return any(kw.lower() in hay for kw in keywords)


def route_decision(proposed: str, tainted: bool) -> str:
    if tainted and proposed in ("AutoIntent", "EscalateToAgy"):
        return "SuggestIntent"
    return proposed


class LlmBudgetLedger:
    def __init__(self, max_usd_day: float = 1.0, max_bg_runs_day: int = 12) -> None:
        self.max_usd_day = max_usd_day
        self.max_bg_runs_day = max_bg_runs_day
        self.spent_usd_day = 0.0
        self.bg_runs_day = 0

    def try_consume(self, est_cost_usd: float, is_bg_agent: bool) -> bool:
        if self.spent_usd_day + est_cost_usd > self.max_usd_day:
            return False
        if is_bg_agent and self.bg_runs_day >= self.max_bg_runs_day:
            return False
        self.spent_usd_day += est_cost_usd
        if is_bg_agent:
            self.bg_runs_day += 1
        return True


@dataclass(frozen=True)
class Viewer:
    user_id: str
    role: str  # "admin" | "adult" | "child" | "voice_bridge"


def scope_visible(scope: str, viewer: Viewer) -> bool:
    if scope == "Household":
        return True
    if scope == "AdultsOnly":
        return viewer.role in ("admin", "adult")
    if scope == "AdminOnly":
        return viewer.role == "admin"
    if scope.startswith("User:"):
        target = scope.split(":", 1)[1]
        return viewer.role != "voice_bridge" and viewer.user_id == target
    return False


def main() -> int:
    # 1. Tier 0 Edge Normalizer invariants
    t0 = Tier0EdgeNormalizer()
    assert t0.ingest("sensor-a", "open", occurred_at=2000, now_ts=1000) == "rejected_future_skew"
    assert t0.ingest("sensor-a", "open", occurred_at=1000, now_ts=1000) == "emitted"
    assert t0.ingest("sensor-a", "open", occurred_at=1003, now_ts=1003) == "buffered_coalesce"

    # Flap quarantine on 3 reversals within 600s
    assert t0.ingest("sensor-b", "on", 1000, 1000) == "emitted"
    assert t0.ingest("sensor-b", "off", 1010, 1010) == "emitted"
    assert t0.ingest("sensor-b", "on", 1020, 1020) == "emitted"
    assert t0.ingest("sensor-b", "off", 1030, 1030) == "rejected_flap_quarantined"
    assert t0.ingest("sensor-b", "on", 2000, 2000) == "rejected_flap_quarantined"

    # Rate limit (>6/min)
    for i in range(6):
        res = t0.ingest("sensor-c", "steady", 3000 + i, 3000 + i)
        assert res in ("emitted", "buffered_coalesce")
    assert t0.ingest("sensor-c", "steady", 3006, 3006) == "rejected_rate_limited"

    # 2. Watch prefilter + mandatory taint clamping
    assert not watch_prefilter_matches(["delivery", "code"], "newsletter@example.com", "Weekly Sale", "20% off")
    assert watch_prefilter_matches(["delivery", "code"], "notify@example.com", "Package Update", "Gate code 1234")
    assert route_decision("AutoIntent", tainted=True) == "SuggestIntent"
    assert route_decision("EscalateToAgy", tainted=True) == "SuggestIntent"
    assert route_decision("AutoIntent", tainted=False) == "AutoIntent"

    # 3. Central LlmBudgetLedger gate
    ledger = LlmBudgetLedger(max_usd_day=1.0, max_bg_runs_day=12)
    for _ in range(12):
        assert ledger.try_consume(0.02, is_bg_agent=True)
    assert not ledger.try_consume(0.02, is_bg_agent=True), "13th BG agent run must be blocked"
    assert not ledger.try_consume(0.80, is_bg_agent=False), "Over $1.00/day cap must be blocked"

    # 4. EventScope visibility matrix
    admin = Viewer("u1", "admin")
    adult = Viewer("u2", "adult")
    child = Viewer("u3", "child")
    kiosk = Viewer("u1", "voice_bridge")

    assert scope_visible("Household", child)
    assert not scope_visible("AdultsOnly", child)
    assert scope_visible("AdultsOnly", adult)
    assert not scope_visible("AdminOnly", adult)
    assert scope_visible("AdminOnly", admin)
    assert scope_visible("User:u1", admin)
    assert not scope_visible("User:u1", adult)
    assert not scope_visible("User:u1", kiosk), "Shared kiosk/voice_bridge must not expose private User scope"

    # 5. Durable push coalescing (entity_uid, stage_key) window + digest dedup
    coalesce_table: Dict[Tuple[str, str], Dict[str, object]] = {}

    def enqueue_push(entity_uid: str, stage_key: str, digest: str, now_ts: int, window_s: int = 300) -> str:
        key = (entity_uid, stage_key)
        existing = coalesce_table.get(key)
        if existing is not None:
            if existing["last_digest"] == digest:
                return "deduped_same_digest"
            if now_ts < int(existing["deliver_after"]):  # type: ignore[arg-type]
                existing["event_count"] = int(existing["event_count"]) + 1  # type: ignore[arg-type]
                existing["last_digest"] = digest
                return "coalesced"
        coalesce_table[key] = {"event_count": 1, "deliver_after": now_ts + window_s, "last_digest": digest}
        return "scheduled"

    assert enqueue_push("ent-1", "transit", "sig-a", 1000) == "scheduled"
    assert enqueue_push("ent-1", "transit", "sig-a", 1020) == "deduped_same_digest"
    assert enqueue_push("ent-1", "transit", "sig-b", 1050) == "coalesced"
    assert coalesce_table[("ent-1", "transit")]["event_count"] == 2
    assert enqueue_push("ent-1", "transit", "sig-c", 1400) == "scheduled"

    # 6. Scoped candidate ID allowlist on quarantined watch extracts
    def accept_watch_attach(target_parent_uid: str, allowed_ids: set[str]) -> bool:
        return target_parent_uid in allowed_ids

    assert accept_watch_attach("ent-1", {"ent-1", "ent-2"})
    assert not accept_watch_attach("cross-scope-or-hallucinated", {"ent-1", "ent-2"})

    print("PASS: All 6 edge cognitive event spine invariants verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
