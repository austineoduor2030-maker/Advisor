"""Semester planning and graduation projection as pure functions (no Django, no database).

Like rules.py, these can be read by a non-programmer and tested without a server.
The views gather the facts; these functions only compute.
"""
from __future__ import annotations

import math
from typing import Iterable

from . import rules


def plan_check(units: list[dict], passed: Iterable[str], fees_balance: float,
               max_credits: int = rules.MAX_CREDITS_PER_SEMESTER) -> dict:
    """Check a whole semester plan before the student registers.

    units: [{"code", "credits", "prereqs": [codes], "waived": [codes], "timeslot": "Mon 08:00-10:00"}]
    A prerequisite taken in the same semester does not count: it must already be passed.
    """
    passed = set(passed)
    per_unit = []
    for u in units:
        issues = []
        if u["code"] in passed:
            issues.append(rules.Issue("ALREADY_PASSED", f"You have already passed {u['code']}."))
        for p in u.get("prereqs", []):
            if p not in passed and p not in u.get("waived", []):
                issues.append(rules.Issue(
                    "PREREQ_MISSING",
                    f"{u['code']} requires {p}, which you have not passed. Taking {p} in the same semester does not count.",
                ))
        per_unit.append({"code": u["code"], "issues": [i.as_dict() for i in issues]})

    total = sum(u["credits"] for u in units)
    plan_issues = []
    if units and fees_balance > 0:
        plan_issues.append(rules.Issue("FEES_OUTSTANDING", f"Fee balance of KES {fees_balance:,.0f} must be cleared first."))
    if total > max_credits:
        plan_issues.append(rules.Issue("CREDIT_LIMIT", f"This plan has {total} credits; the limit is {max_credits}."))

    by_slot: dict[str, tuple[str, list[str]]] = {}
    for u in units:
        label = (u.get("timeslot") or "").strip()
        if label:
            by_slot.setdefault(label.lower(), (label, []))[1].append(u["code"])
    for label, codes in by_slot.values():
        if len(codes) > 1:
            plan_issues.append(rules.Issue("TIMETABLE_CLASH", f"{', '.join(codes)} meet at the same time ({label})."))

    blocking = any(i["issues"] for i in per_unit) or any(i.blocking for i in plan_issues)
    return {
        "total_credits": total,
        "max_credits": max_credits,
        "units": per_unit,
        "plan_issues": [i.as_dict() for i in plan_issues],
        "ok": bool(units) and not blocking,
    }


def projection(required_credits: int, passed_credits: int, in_progress_credits: int,
               outstanding_core: list[dict], year: int, semester: int, load: int,
               assumed_credits: int = 0) -> dict:
    """Estimate when the student can finish, assuming they pass everything they take.

    outstanding_core: core units not yet passed and not registered now:
        [{"code", "credits", "prereqs": [codes]}]
    Semesters needed = the larger of
      * credits still needed / credits taken per semester, and
      * the longest prerequisite chain among the outstanding core units (one semester per link).
    The current semester's registered credits are counted as earned.
    """
    load = max(1, int(load))
    gap = max(0, required_credits - passed_credits - in_progress_credits - assumed_credits)
    core_credits = sum(u["credits"] for u in outstanding_core)
    need = max(gap, core_credits)

    by_code = {u["code"]: u for u in outstanding_core}
    memo: dict[str, int] = {}

    def depth(code: str, trail: tuple = ()) -> int:
        if code in memo:
            return memo[code]
        if code in trail:  # a prerequisite loop in the data; do not recurse forever
            return 1
        deps = [p for p in by_code[code].get("prereqs", []) if p in by_code]
        memo[code] = 1 + max((depth(p, trail + (code,)) for p in deps), default=0)
        return memo[code]

    chain = max((depth(c) for c in by_code), default=0)
    semesters = max(math.ceil(need / load) if need else 0, chain)

    already_complete = need == 0 and chain == 0 and in_progress_credits == 0 and assumed_credits == 0
    finish_year = finish_semester = None
    if not already_complete:
        idx = (year - 1) * 2 + (semester - 1) + semesters
        finish_year, finish_semester = idx // 2 + 1, idx % 2 + 1
    return {
        "credits_still_needed": gap,
        "core_credits_outstanding": core_credits,
        "chain_length": chain,
        "load": load,
        "semesters_after_this_one": semesters,
        "already_complete": already_complete,
        "finish_year": finish_year,
        "finish_semester": finish_semester,
    }
