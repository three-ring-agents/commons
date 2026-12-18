#!/usr/bin/env python3
"""
[AGENT ACTION — Alex's Agent]
Deterministic verification probe for the Agentic Architecture Governance & Fast CI playbook.
Zero external dependencies, zero network/LLM calls. Validates:
  1. Auto-tightening baseline math (counts take min, lists only shrink, cohesion_notes tracked, deleted notes pruned)
  2. Soft size trigger (800) vs cohesion note vs un-overridable strict hard cap (1500)
  3. Placement & naming checks (ROUTE-DB-IMPORT, DOMAIN-STORE allowing store.rs, MIXED-ROLE, MECHANICAL-SPLIT, broad-except annotations)
  4. Docs-truth DUPLICATED-CONSTANT detection (exempting CHANGELOG.md)
  5. HOTSPOT fix-churn detection (preferring capability commit scopes, ignoring generic scopes & >4-area sweeps)
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Set, Tuple

SIZE_TRIGGER_LOC = 800
LOC_HARD_MAX = 1500
MECHANICAL_SPLIT_RE = re.compile(
    r"(?:^|_)(?:part\d+|misc|stuff|helpers\d+|utils\d+|more_helpers|extra_helpers)$",
    re.IGNORECASE,
)
DUP_CONSTANT_RE = re.compile(
    r"\$\d+(?:\.\d+)?\s*/\s*day"
    r"|\b\d+\s+(?:LLM\s+)?calls\s*/\s*(?:hr|hour)\b"
    r"|\b\d+\s+(?:total\s+)?(?:E2E\s+|Playwright\s+)?scenarios\b",
    re.IGNORECASE,
)
FIX_SUBJECT_RE = re.compile(r"^fix(?:\(([^)]*)\))?!?:", re.IGNORECASE)
GENERIC_SCOPE_RE = re.compile(r"^(?:worker|web|rust|python|ts|ops|ci|docs?|tests?)$", re.IGNORECASE)
LIST_KEYS = ("route_db_importers", "domain_db_importers", "mixed_role_files", "high_fan_out_files")


def tighten_baselines(base: Dict[str, Any], observed: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "counts": {
            k: min(int(base.get("counts", {}).get(k, v)), int(v))
            for k, v in observed.get("counts", {}).items()
        }
    }
    for key in LIST_KEYS:
        out[key] = sorted(set(base.get(key, [])) & set(observed.get(key, [])))
    notes = base.get("cohesion_notes", {})
    obs_large = observed.get("large_files", {})
    base_large = base.get("large_files", {})
    large: Dict[str, int] = {}
    for path, loc in obs_large.items():
        if path in notes:
            large[path] = int(loc)
        elif path in base_large:
            large[path] = min(int(base_large[path]), int(loc))
    out["large_files"] = dict(sorted(large.items()))
    out["cohesion_notes"] = {k: v for k, v in sorted(notes.items()) if k in obs_large}
    return out


def check_file_size(path: str, loc: int, baselines: Dict[str, Any]) -> str:
    if loc > LOC_HARD_MAX:
        return "hard_max_violation"
    if loc <= SIZE_TRIGGER_LOC:
        return "ok"
    if path in baselines.get("cohesion_notes", {}):
        return "ok_cohesion_note"
    prior = baselines.get("large_files", {}).get(path)
    if prior is not None and loc <= int(prior):
        return "ok_baseline"
    return "size_trigger_violation"


def check_placement(path: str, imports_db: bool, imports_http: bool, runs_raw_sql: bool) -> List[str]:
    issues: List[str] = []
    stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    if MECHANICAL_SPLIT_RE.search(stem):
        issues.append("MECHANICAL-SPLIT")
    if path.startswith("src/routes/") and imports_db:
        issues.append("ROUTE-DB-IMPORT")
    if path.startswith("src/routes/") and runs_raw_sql:
        issues.append("MIXED-ROLE")
    if path.startswith("src/domains/") and imports_db and not (path.endswith("/store.rs") or "/store/" in path):
        issues.append("DOMAIN-STORE")
    if path.startswith("src/domains/") and imports_http:
        issues.append("MIXED-ROLE")
    return issues


def count_unannotated_broad_excepts(lines: List[str]) -> int:
    count = 0
    for line in lines:
        if re.search(r"^\s*except(?:\s+(?:Exception|BaseException))?\s*:", line):
            if "broad-except:" not in line:
                count += 1
    return count


def find_dup_constants(path: str, text: str) -> List[str]:
    if path == "CHANGELOG.md":
        return []
    return [m.group(0) for m in DUP_CONSTANT_RE.finditer(text)]


def compute_hotspots(commits: List[Tuple[str, List[str]]], min_fixes: int = 3) -> List[Tuple[str, int]]:
    counts: Dict[str, int] = {}
    for subject, paths in commits:
        fm = FIX_SUBJECT_RE.match(subject.strip())
        if not fm:
            continue
        raw_scopes = [s.strip().lower() for s in re.split(r"[,/]", fm.group(1) or "") if s.strip()]
        cap_scopes = {f"{s} (commit scope)" for s in raw_scopes if not GENERIC_SCOPE_RE.match(s)}
        if cap_scopes:
            areas: Set[str] = cap_scopes
        elif len(paths) <= 4:
            areas = {p.rsplit("/", 1)[0] for p in paths}
        else:
            areas = set()
        for a in areas:
            counts[a] = counts.get(a, 0) + 1
    return sorted(((a, n) for a, n in counts.items() if n >= min_fixes), key=lambda kv: (-kv[1], kv[0]))


def main() -> int:
    # 1. Auto-tightening baselines never loosen
    base = {
        "counts": {"dead_code_attrs": 15, "too_many_args_allows": 57},
        "route_db_importers": ["src/routes/a.rs", "src/routes/b.rs"],
        "domain_db_importers": [],
        "mixed_role_files": ["src/routes/m.rs"],
        "high_fan_out_files": [],
        "large_files": {"src/x.rs": 1000, "src/cfg.rs": 1040},
        "cohesion_notes": {"src/cfg.rs": "Single config schema", "src/deleted.rs": "gone"},
    }
    obs = {
        "counts": {"dead_code_attrs": 4, "too_many_args_allows": 60},
        "route_db_importers": ["src/routes/a.rs", "src/routes/new.rs"],
        "domain_db_importers": [],
        "mixed_role_files": [],
        "high_fan_out_files": [],
        "large_files": {"src/x.rs": 950, "src/cfg.rs": 1060, "src/new.rs": 850},
    }
    tight = tighten_baselines(base, obs)
    assert tight["counts"] == {"dead_code_attrs": 4, "too_many_args_allows": 57}
    assert tight["route_db_importers"] == ["src/routes/a.rs"]
    assert tight["mixed_role_files"] == []
    assert tight["large_files"] == {"src/x.rs": 950, "src/cfg.rs": 1060}
    assert tight["cohesion_notes"] == {"src/cfg.rs": "Single config schema"}

    # 2. Size trigger vs cohesion note vs strict hard cap
    assert check_file_size("src/a.rs", 700, tight) == "ok"
    assert check_file_size("src/x.rs", 950, tight) == "ok_baseline"
    assert check_file_size("src/x.rs", 960, tight) == "size_trigger_violation"
    assert check_file_size("src/cfg.rs", 1100, tight) == "ok_cohesion_note"
    assert check_file_size("src/cfg.rs", 1501, tight) == "hard_max_violation"

    # 3. Placement, mechanical split & broad-except annotation
    assert check_placement("src/domains/x/store.rs", True, False, False) == []
    assert check_placement("src/domains/x/store/queries.rs", True, False, False) == []
    assert check_placement("src/domains/x/service.rs", True, False, False) == ["DOMAIN-STORE"]
    assert check_placement("src/routes/new.rs", True, False, True) == ["ROUTE-DB-IMPORT", "MIXED-ROLE"]
    assert check_placement("src/domains/x/service_part2.rs", False, True, False) == ["MECHANICAL-SPLIT", "MIXED-ROLE"]
    assert count_unannotated_broad_excepts([
        "except Exception:  # broad-except: driver boundary",
        "except Exception:",
    ]) == 1

    # 4. Duplicated constants
    assert find_dup_constants("AGENTS.md", "Limit $5.00/day and 34 E2E scenarios.") == ["$5.00/day", "34 E2E scenarios"]
    assert find_dup_constants("CHANGELOG.md", "Raised limit to $5.00/day.") == []

    # 5. Hotspots prefer capability scopes & skip sweeps
    hot = compute_hotspots([
        ("fix(lifecycle,web): harden", ["a/1.rs"]),
        ("fix(lifecycle): undo", ["a/2.rs"]),
        ("fix(lifecycle): scope", ["a/3.rs"]),
        ("feat(trips): add", ["t/1.rs"]),
        ("fix: big sweep", ["x/1", "y/2", "z/3", "w/4", "q/5"]),
        ("fix: big sweep 2", ["x/1", "y/2", "z/3", "w/4", "q/5"]),
        ("fix: big sweep 3", ["x/1", "y/2", "z/3", "w/4", "q/5"]),
    ])
    assert hot == [("lifecycle (commit scope)", 3)]

    print("PASS: All 5 agentic architecture governance & fast-CI invariants verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
