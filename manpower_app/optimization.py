from __future__ import annotations

import math
from dataclasses import dataclass

import pulp

from manpower_app.rules import HQ_FIXED_INHOUSE_FAMILIES
from manpower_app.terminology import (
    LEGACY_OUTSOURCED_COST_BASIS_COLUMN,
    OUTSOURCED_UNIT_COST_BASIS_COLUMN,
)
from manpower_app.utils import normalize_lookup_text, safe_numeric


OUTSOURCED_COLUMN = "Optimized Outsourced"
IN_HOUSE_NON_SAUDI_COLUMN = "Optimized In-house Non Saudi"
IN_HOUSE_SAUDI_COLUMN = "Optimized In-house Saudi"

# Families with a hardcoded composition rule that ALWAYS overrides the LP's
# cost-minimization. By name these are inherently 100% Saudi.
ALL_SAUDI_FAMILIES = frozenset({"Idle Saudi Labor"})


def _is_all_saudi_family(family) -> bool:
    return str(family or "").strip() in ALL_SAUDI_FAMILIES


def _outsourced_cost_column(data):
    if OUTSOURCED_UNIT_COST_BASIS_COLUMN in data.columns:
        return OUTSOURCED_UNIT_COST_BASIS_COLUMN
    if LEGACY_OUTSOURCED_COST_BASIS_COLUMN in data.columns:
        return LEGACY_OUTSOURCED_COST_BASIS_COLUMN
    return "Avg Cost Outsourced"


def _solver_count(var) -> int:
    """Headcount from an integer LP variable. CBC can return 2.9999999 for 3, which int()
    would truncate to 2 (moving a person between categories); round instead."""
    value = var.varValue
    return max(0, int(round(value))) if value is not None else 0


def _risk_factor(row):
    risk_factor = safe_numeric(row.get("Risk Factor", 0.25))
    return max(0.0, min(1.0, risk_factor))


def _max_outsourced_allowed(row):
    total_headcount = int(safe_numeric(row.get("Current Headcount")))
    outsourceability_type = row.get("Outsourceability Type")
    job_family = row.get("Job Family")

    max_outsourced = total_headcount
    if outsourceability_type in {"Not Outsourceable", "Fully In-House", "Fully Inhouse"}:
        max_outsourced = 0
    elif outsourceability_type == "Partially Outsourceable":
        if job_family in HQ_FIXED_INHOUSE_FAMILIES:
            hq_inhouse_count = int(safe_numeric(row.get("HQ Inhouse Count")))
            max_outsourced = max(0, total_headcount - hq_inhouse_count)
        else:
            max_outsourced = min(total_headcount, int(safe_numeric(row.get("Outsourced v1"))))

    return min(total_headcount, max(0, max_outsourced))


def _minimum_inhouse_required(row):
    total_headcount = int(safe_numeric(row.get("Current Headcount")))
    minimum_inhouse = int(safe_numeric(row.get("Minimum Headcount Needed")))
    return min(total_headcount, max(0, minimum_inhouse))


def _saudi_lower_bound(
    row,
    *,
    can_reduce_current_saudi,
    tenure_constraint_active,
    protect_current_saudi_percent=None,
):
    """Lower bound for in-house Saudi count per family.

    `protect_current_saudi_percent` (0.0–1.0) is the dynamic-protection field added in
    batch 2 — when supplied it takes precedence over the legacy boolean. The bool path
    is preserved for Streamlit and back-compat callers.

    The result is capped at the target Current Headcount so a Target-mode reduction
    (e.g. target=0 for a family) is always feasible — protection is bounded by what
    the target actually allows."""
    total_headcount = int(safe_numeric(row.get("Current Headcount")))
    current_saudi = int(safe_numeric(row.get("Current Total In-house Saudi")))
    tenured_saudi = (
        int(safe_numeric(row.get("Tenured Saudi In-House"))) if tenure_constraint_active else 0
    )
    if protect_current_saudi_percent is not None:
        pct = max(0.0, min(1.0, safe_numeric(protect_current_saudi_percent)))
        # Round half-up so 50% of 5 = 3 (consultant's spec from screenshot 1's yellow
        # row), not 2 (banker's rounding).
        floor_from_current = math.ceil(current_saudi * pct - 1e-9)
    else:
        floor_from_current = 0 if can_reduce_current_saudi else current_saudi
    raw_lb = max(floor_from_current, tenured_saudi)
    # Cap at total_headcount so e.g. target = 0 or target < current_saudi can still be
    # feasible — the LP's headcount-equality constraint (O + NS + S == total) would
    # otherwise become unsatisfiable.
    return min(total_headcount, raw_lb)


def _non_saudi_lower_bound(row, *, tenure_constraint_active):
    if not tenure_constraint_active:
        return 0
    return int(safe_numeric(row.get("Tenured Non-Saudi In-House")))


def _clamp_results_to_valid_ranges(data):
    """Defensive sanity clamp on solver output: keep counts non-negative and respect headcount."""
    data = data.copy()

    def enforce(row):
        total_headcount = int(safe_numeric(row.get("Current Headcount")))
        saudi = min(total_headcount, max(0, int(safe_numeric(row.get(IN_HOUSE_SAUDI_COLUMN)))))
        max_outsourced = min(_max_outsourced_allowed(row), max(0, total_headcount - saudi))
        outsourced = min(max_outsourced, max(0, int(safe_numeric(row.get(OUTSOURCED_COLUMN)))))
        non_saudi = max(0, total_headcount - saudi - outsourced)
        return outsourced, non_saudi, saudi

    adjusted = data.apply(enforce, axis=1, result_type="expand")
    data[[OUTSOURCED_COLUMN, IN_HOUSE_NON_SAUDI_COLUMN, IN_HOUSE_SAUDI_COLUMN]] = adjusted
    return data


def _calculate_total_payroll(data, outsourced_cost_column):
    return safe_numeric(
        (
            data["Fully Loaded Cost per In-house Saudi Employee"] * data[IN_HOUSE_SAUDI_COLUMN]
            + data["Fully Loaded Cost per In-house Non-Saudi Employee"] * data[IN_HOUSE_NON_SAUDI_COLUMN]
            + data[outsourced_cost_column] * data[OUTSOURCED_COLUMN]
        ).sum()
    )


@dataclass(frozen=True)
class FamilyBounds:
    """The limits the solver works within for one job family. The diagnosis of an
    infeasible run uses the same object, so its explanation matches what the solver saw."""

    family: str
    total: int
    max_outsourced: int
    saudi_lb: int
    saudi_ub: int | None
    non_saudi_lb: int
    non_saudi_ub: int | None
    minimum_inhouse: int
    risk: float
    family_rate: float | None


def _strict_zero_saudi(
    *,
    enforce_saudization,
    saudization_rate,
    can_reduce_current_saudi,
    tenure_constraint_active,
    protect_current_saudi_percent,
) -> bool:
    # "Strict zero Saudi" applies when the user explicitly drops Saudization to 0
    # AND allows reducing current Saudis. Without this, the LP keeps existing
    # Saudis whenever they happen to be cheaper — confusing to users who set
    # 0% expecting "no Saudis". Tenure protection still wins (no eviction of
    # tenured staff). Explicit dynamic protection (>0%) also takes precedence —
    # the user can't simultaneously ask to keep 60% of Saudis AND drive to zero.
    return bool(
        enforce_saudization
        and safe_numeric(saudization_rate) <= 0
        and can_reduce_current_saudi
        and not tenure_constraint_active
        and (
            protect_current_saudi_percent is None
            or safe_numeric(protect_current_saudi_percent) <= 0
        )
    )


# Per-family protection codes (set in the BU configuration's "Protection and Risk" sheet).
PROTECTION_KEEP_INHOUSE = "keep_inhouse"
PROTECTION_KEEP_SAUDIS = "keep_saudis"
PROTECTION_FREEZE = "freeze"
PROTECTION_LABELS = {
    PROTECTION_KEEP_INHOUSE: "Keep in-house",
    PROTECTION_KEEP_SAUDIS: "Keep Saudis",
    PROTECTION_FREEZE: "Freeze",
}


def _apply_family_protection(row, total_headcount, saudi_lb, non_saudi_lb, max_outsourced):
    """Tighten one family's bounds by its protection rule (row "Family Protection"):

    * Keep in-house: no outsourcing below today's in-house headcount.
    * Keep Saudis: today's Saudis stay (the family-level version of "protect current Saudis").
    * Freeze: today's mix stays as it is (in Target mode: as far as the target headcount allows).
    Everything stays within the family's (target) headcount."""
    protection = str(row.get("Family Protection") or "")
    if protection not in PROTECTION_LABELS:
        return saudi_lb, non_saudi_lb, max_outsourced
    current_saudi = int(safe_numeric(row.get("Current Total In-house Saudi")))
    current_non_saudi = int(safe_numeric(row.get("Current In-House Non-Saudi Count")))
    if protection in (PROTECTION_KEEP_SAUDIS, PROTECTION_FREEZE):
        saudi_lb = max(saudi_lb, min(total_headcount, current_saudi))
    if protection == PROTECTION_FREEZE:
        non_saudi_lb = max(non_saudi_lb, min(max(0, total_headcount - saudi_lb), current_non_saudi))
    if protection in (PROTECTION_KEEP_INHOUSE, PROTECTION_FREEZE):
        kept_inhouse = min(total_headcount, current_saudi + current_non_saudi)
        max_outsourced = min(max_outsourced, max(0, total_headcount - kept_inhouse))
    return saudi_lb, non_saudi_lb, max_outsourced


def family_bounds(
    data,
    *,
    enforce_saudization,
    saudization_rate,
    can_reduce_current_saudi,
    tenure_constraint_active,
    profession_saudization_rates,
    protect_current_saudi_percent=None,
) -> list[FamilyBounds]:
    """Per-family bounds, one per row of ``data`` in row order."""
    strict_zero_saudi = _strict_zero_saudi(
        enforce_saudization=enforce_saudization,
        saudization_rate=saudization_rate,
        can_reduce_current_saudi=can_reduce_current_saudi,
        tenure_constraint_active=tenure_constraint_active,
        protect_current_saudi_percent=protect_current_saudi_percent,
    )
    bounds: list[FamilyBounds] = []
    for _, row in data.iterrows():
        total_headcount = int(safe_numeric(row["Current Headcount"]))
        family = row.get("Job Family")
        profession_rate = profession_saudization_rates.get(normalize_lookup_text(family))
        has_profession_rate_above_zero = (
            profession_rate is not None and safe_numeric(profession_rate) > 0
        )

        # Family-specific overrides applied BEFORE any LP variables are built so
        # they win over every other constraint:
        #   • Idle Saudi Labor → all-Saudi by definition.
        if _is_all_saudi_family(family):
            max_outsourced = 0
            non_saudi_lb = 0
            non_saudi_ub = 0
            saudi_lb = total_headcount
            saudi_ub = total_headcount
        elif total_headcount == 0:
            # Target mode allows the user to zero a family's headcount. The
            # headcount-equality constraint then forces O + NS + S = 0, so every
            # lower bound must collapse to 0 to keep the LP feasible. Saudi
            # protection / tenure / minimum-inhouse are all bounded by total
            # headcount, so this is consistent.
            max_outsourced = 0
            non_saudi_lb = 0
            non_saudi_ub = 0
            saudi_lb = 0
            saudi_ub = 0
        else:
            max_outsourced = _max_outsourced_allowed(row)
            saudi_lb = _saudi_lower_bound(
                row,
                can_reduce_current_saudi=can_reduce_current_saudi,
                tenure_constraint_active=tenure_constraint_active,
                protect_current_saudi_percent=protect_current_saudi_percent,
            )
            non_saudi_lb = _non_saudi_lower_bound(row, tenure_constraint_active=tenure_constraint_active)
            # Phase 3: high-performer in-house floors. Per-classification lower
            # bounds set in prepare_model_data — non-zero only when the user
            # turned protection on AND we're in Current mode. Each one bumps
            # the Saudi / Non-Saudi LB up so the high performers cannot be
            # outsourced or reclassified.
            hp_saudi_floor = int(safe_numeric(row.get("High Performer Saudi Floor", 0)))
            hp_non_saudi_floor = int(safe_numeric(row.get("High Performer Non-Saudi Floor", 0)))
            saudi_lb = max(saudi_lb, hp_saudi_floor)
            non_saudi_lb = max(non_saudi_lb, hp_non_saudi_floor)
            # Floors mustn't exceed total headcount (sanity guard for malformed
            # input — would otherwise produce an infeasible LP).
            saudi_lb = min(total_headcount, saudi_lb)
            non_saudi_lb = min(total_headcount, non_saudi_lb)
            saudi_lb, non_saudi_lb, max_outsourced = _apply_family_protection(
                row, total_headcount, saudi_lb, non_saudi_lb, max_outsourced
            )
            non_saudi_ub = None
            # Strict-zero override: force Saudi count to 0 when the user set
            # Saudization = 0 with protection off, EXCEPT for families with an
            # explicit profession-level rate > 0 (which still need Saudis to
            # meet their per-family minimum).
            family_strict_zero = strict_zero_saudi and not has_profession_rate_above_zero
            saudi_ub = 0 if family_strict_zero else None
            # When strict-zero would conflict with a high-performer Saudi floor,
            # the high-performer protection wins (the user explicitly opted to
            # protect those individuals).
            if saudi_ub == 0 and saudi_lb > 0:
                saudi_ub = None

        bounds.append(
            FamilyBounds(
                family=str(family),
                total=total_headcount,
                max_outsourced=max_outsourced,
                saudi_lb=saudi_lb,
                saudi_ub=saudi_ub,
                non_saudi_lb=non_saudi_lb,
                non_saudi_ub=non_saudi_ub,
                minimum_inhouse=_minimum_inhouse_required(row),
                risk=_risk_factor(row),
                family_rate=safe_numeric(profession_rate) if profession_rate is not None else None,
            )
        )
    return bounds


def _add_family(prob, bounds: FamilyBounds, index: int):
    """Add one family's variables and per-family constraints; returns (O, NS, S)."""
    outsourced = pulp.LpVariable(f"Outsourced_{index}", lowBound=0, upBound=bounds.max_outsourced, cat="Integer")
    non_saudi = pulp.LpVariable(
        f"NonSaudi_{index}", lowBound=bounds.non_saudi_lb, upBound=bounds.non_saudi_ub, cat="Integer"
    )
    saudi = pulp.LpVariable(f"Saudi_{index}", lowBound=bounds.saudi_lb, upBound=bounds.saudi_ub, cat="Integer")
    prob += outsourced + non_saudi + saudi == bounds.total, f"Total_Headcount_{index}"
    prob += (
        outsourced * (1 - bounds.risk) + non_saudi + saudi >= bounds.minimum_inhouse,
        f"Risk_Adjusted_Minimum_{index}",
    )
    if bounds.family_rate is not None:
        prob += saudi >= bounds.family_rate * (saudi + non_saudi), f"Profession_Saudization_{index}"
    return outsourced, non_saudi, saudi


def solve_optimization(
    data,
    *,
    enforce_saudization,
    saudization_rate,
    can_reduce_current_saudi,
    tenure_constraint_active,
    profession_saudization_rates,
    protect_current_saudi_percent=None,
):
    """Solve the manpower optimization LP and write final headcount columns onto ``data``.

    For each job-family row decide three integer counts that minimize total
    payroll cost subject to:

    * ``Outsourced + NonSaudi + Saudi == Current Headcount`` (per row)
    * ``Outsourced * (1 - risk) + NonSaudi + Saudi >= Minimum Headcount Needed`` (per row)
    * ``Outsourced <= max_outsourced_allowed`` (driven by Outsourceability Type / Outsourced v1 cap)
    * ``Saudi >= current_saudi`` when ``can_reduce_current_saudi`` is False
    * ``Saudi >= tenured_saudi``, ``NonSaudi >= tenured_non_saudi`` when ``tenure_constraint_active`` is True
    * ``sum(Saudi) >= rate * sum(Saudi + NonSaudi)`` when ``enforce_saudization`` is True
    * ``Saudi_i >= profession_rate * (Saudi_i + NonSaudi_i)`` for each job family that has a
      profession rate set in ``profession_saudization_rates``

    Returns ``(data, total_payroll, status)``. On a non-Optimal solver status the function
    falls back to the current state (Current Outsourced / In-House Non-Saudi / Total Saudi);
    ``explain_infeasibility`` says why.
    """
    data = data.copy()
    outsourced_cost_column = _outsourced_cost_column(data)
    bounds = family_bounds(
        data,
        enforce_saudization=enforce_saudization,
        saudization_rate=saudization_rate,
        can_reduce_current_saudi=can_reduce_current_saudi,
        tenure_constraint_active=tenure_constraint_active,
        profession_saudization_rates=profession_saudization_rates,
        protect_current_saudi_percent=protect_current_saudi_percent,
    )

    prob = pulp.LpProblem("Manpower_Optimization", pulp.LpMinimize)
    outsourced_vars: list[pulp.LpVariable] = []
    non_saudi_vars: list[pulp.LpVariable] = []
    saudi_vars: list[pulp.LpVariable] = []
    for index, family in enumerate(bounds):
        outsourced, non_saudi, saudi = _add_family(prob, family, index)
        outsourced_vars.append(outsourced)
        non_saudi_vars.append(non_saudi)
        saudi_vars.append(saudi)

    prob += pulp.lpSum(
        data.iloc[i][outsourced_cost_column] * outsourced_vars[i]
        + data.iloc[i]["Fully Loaded Cost per In-house Non-Saudi Employee"] * non_saudi_vars[i]
        + data.iloc[i]["Fully Loaded Cost per In-house Saudi Employee"] * saudi_vars[i]
        for i in range(len(data))
    )

    if enforce_saudization:
        prob += pulp.lpSum(saudi_vars) >= safe_numeric(saudization_rate) * pulp.lpSum(
            saudi_vars[i] + non_saudi_vars[i] for i in range(len(data))
        ), "Global_Saudization_Rate"

    prob.solve(pulp.PULP_CBC_CMD(msg=0))
    status = pulp.LpStatus[prob.status]

    if status == "Optimal":
        data[OUTSOURCED_COLUMN] = [_solver_count(var) for var in outsourced_vars]
        data[IN_HOUSE_NON_SAUDI_COLUMN] = [_solver_count(var) for var in non_saudi_vars]
        data[IN_HOUSE_SAUDI_COLUMN] = [_solver_count(var) for var in saudi_vars]
    else:
        data[OUTSOURCED_COLUMN] = data["Current Outsourced Count"].apply(lambda x: int(safe_numeric(x)))
        data[IN_HOUSE_NON_SAUDI_COLUMN] = data["Current In-House Non-Saudi Count"].apply(lambda x: int(safe_numeric(x)))
        data[IN_HOUSE_SAUDI_COLUMN] = data["Current Total In-house Saudi"].apply(lambda x: int(safe_numeric(x)))

    data = _clamp_results_to_valid_ranges(data)
    return data, _calculate_total_payroll(data, outsourced_cost_column), status


# ── Why a run is infeasible ──────────────────────────────────────────────────


def _percent(rate: float) -> str:
    value = rate * 100
    return f"{value:.0f}%" if abs(value - round(value)) < 0.05 else f"{value:.1f}%"


def _solves(prob) -> bool:
    prob.solve(pulp.PULP_CBC_CMD(msg=0))
    return pulp.LpStatus[prob.status] == "Optimal"


def _family_feasible(bounds: FamilyBounds) -> bool:
    prob = pulp.LpProblem("Family_Check", pulp.LpMinimize)
    outsourced, _, _ = _add_family(prob, bounds, 0)
    prob += outsourced  # any objective; only feasibility matters
    return _solves(prob)


def _explain_family(b: FamilyBounds) -> str:
    name = b.family
    if b.saudi_lb + b.non_saudi_lb > b.total:
        return (
            f"{name}: the protections keep {b.saudi_lb} Saudis and {b.non_saudi_lb} non-Saudis, "
            f"more than its {b.total} people."
        )
    rate = b.family_rate or 0.0
    if rate > 0 and b.non_saudi_lb > 0:
        if rate >= 1:
            return (
                f"{name}: a 100% Saudi minimum means every in-house person must be Saudi, but "
                f"{b.non_saudi_lb} non-Saudis are protected."
            )
        needed = math.ceil(rate / (1 - rate) * b.non_saudi_lb - 1e-9)
        if needed + b.non_saudi_lb > b.total:
            return (
                f"{name}: a {_percent(rate)} Saudi minimum next to {b.non_saudi_lb} protected "
                f"non-Saudis needs {needed} Saudis, but the family has {b.total} people."
            )
    if rate > 0 and b.saudi_ub == 0:
        return f"{name}: it has a {_percent(rate)} Saudi minimum but Saudis are capped at 0."
    return f"{name}: its protections and minimums can't all be met with {b.total} people."


def _overall_rate_reachable(bounds: list[FamilyBounds], rate: float) -> bool:
    prob = pulp.LpProblem("Overall_Check", pulp.LpMinimize)
    saudis, non_saudis = [], []
    for index, family in enumerate(bounds):
        _, non_saudi, saudi = _add_family(prob, family, index)
        saudis.append(saudi)
        non_saudis.append(non_saudi)
    prob += pulp.lpSum(saudis) >= rate * pulp.lpSum(saudis + non_saudis), "Global_Saudization_Rate"
    prob += pulp.lpSum(saudis)
    return _solves(prob)


def _max_overall_saudization(bounds: list[FamilyBounds]) -> float | None:
    """Highest overall Saudization (in-house) these per-family limits allow, to 0.1%."""
    if not _overall_rate_reachable(bounds, 0.0):
        return None
    low, high = 0.0, 1.0
    if _overall_rate_reachable(bounds, high):
        return high
    for _ in range(11):
        middle = (low + high) / 2
        if _overall_rate_reachable(bounds, middle):
            low = middle
        else:
            high = middle
    return low


def explain_infeasibility(
    data,
    *,
    enforce_saudization,
    saudization_rate,
    can_reduce_current_saudi,
    tenure_constraint_active,
    profession_saudization_rates,
    protect_current_saudi_percent=None,
) -> list[dict[str, str | None]]:
    """Plain-language reasons a run had no solution: per family when one family's own rules
    conflict, otherwise the overall Saudization rate vs. the most the protections allow.
    Each reason is ``{"family": name or None, "message": text}``."""
    bounds = family_bounds(
        data,
        enforce_saudization=enforce_saudization,
        saudization_rate=saudization_rate,
        can_reduce_current_saudi=can_reduce_current_saudi,
        tenure_constraint_active=tenure_constraint_active,
        profession_saudization_rates=profession_saudization_rates,
        protect_current_saudi_percent=protect_current_saudi_percent,
    )
    reasons = [
        {"family": family.family, "message": _explain_family(family)}
        for family in bounds
        if not _family_feasible(family)
    ]
    if reasons:
        return reasons
    rate = safe_numeric(saudization_rate)
    if enforce_saudization and rate > 0:
        best = _max_overall_saudization(bounds)
        if best is not None and best + 1e-9 < rate:
            return [{
                "family": None,
                "message": (
                    f"The overall Saudization rate of {_percent(rate)} can't be reached with these "
                    f"protections and family minimums: the most this workforce can reach is about "
                    f"{_percent(best)}. Lower the overall rate or relax a protection."
                ),
            }]
    return [{
        "family": None,
        "message": (
            "No mix meets every rule at once. Relax one protection or minimum at a time to find "
            "the one in conflict."
        ),
    }]
