"""OR-Tools CP-SAT automatic staff scheduling optimizer for SHIFTWISE."""

from __future__ import annotations

import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from ortools.sat.python import cp_model

from scheduling_engine.constraints import (
    AvailabilityRule,
    EmployeeSpec,
    ExistingShiftSpan,
    LeaveSpan,
    ShiftSlot,
    check_hard_eligibility,
    has_pending_leave,
    intervals_conflict,
    parse_iso_date,
    shift_interval,
)
from scheduling_engine.scoring import ScoringWeights


@dataclass
class AssignedShiftResult:
    slot: ShiftSlot
    employee_id: int
    employee_code: str
    employee_name: str
    is_preferred: bool
    is_cross_branch: bool


@dataclass
class UnfilledSlotResult:
    slot: ShiftSlot
    reason_summary: str
    candidate_blocks: dict[str, int]


@dataclass
class EmployeeScheduleSummary:
    employee_id: int
    employee_code: str
    full_name: str
    employment_type: str
    assigned_branch_id: int
    target_weekly_hours: float
    max_weekly_hours: float
    scheduled_hours_this_branch: float
    other_branch_hours: float
    total_weekly_hours: float
    shifts_count: int
    status_flags: list[str] = field(default_factory=list)


@dataclass
class OptimizationResult:
    branch_id: int
    week_start_date: str
    solver_status: str
    solve_time_ms: int
    total_required_slots: int
    filled_count: int
    unfilled_count: int
    assigned_shifts: list[AssignedShiftResult]
    unfilled_slots: list[UnfilledSlotResult]
    employee_summaries: list[EmployeeScheduleSummary]
    warnings: list[str]


def optimize_weekly_schedule(
    branch_id: int,
    week_start_date: str,
    slots: list[ShiftSlot],
    employees: list[EmployeeSpec],
    availability_by_emp: dict[int, list[AvailabilityRule]],
    leaves_by_emp: dict[int, list[LeaveSpan]],
    locked_shifts_by_emp: dict[int, list[ExistingShiftSpan]],
    min_rest_hours: float = 11.0,
    max_consecutive_days: int = 6,
    allow_cross_branch: bool = False,
    time_limit_seconds: float = 10.0,
    hour_warning_pct: float = 90.0,
    weights: ScoringWeights | None = None,
) -> OptimizationResult:
    """
    Solve the weekly staffing problem using Google OR-Tools CP-SAT.

    Guarantees:
    - Hard constraints are strictly enforced and never silently violated.
    - Every slot includes an `unfilled` boolean slack variable so understaffing
      is reported explicitly instead of making the model infeasible.
    """
    t0 = time.perf_counter()
    w = weights or ScoringWeights()
    week_start = parse_iso_date(week_start_date)
    week_dates = [(week_start + timedelta(days=i)).isoformat() for i in range(7)]
    date_to_day_idx = {d: idx for idx, d in enumerate(week_dates)}

    model = cp_model.CpModel()
    active_employees = [e for e in employees if e.is_active]
    emp_by_id = {e.id: e for e in active_employees}

    # Precompute existing locked hours in this week (from other branches if cross-branch)
    locked_week_hours_by_emp: dict[int, float] = {}
    locked_days_by_emp: dict[int, set[int]] = defaultdict(set)
    for emp in active_employees:
        total_locked = 0.0
        for ex in locked_shifts_by_emp.get(emp.id, []):
            if ex.shift_date in date_to_day_idx:
                total_locked += ex.scheduled_hours
                locked_days_by_emp[emp.id].add(date_to_day_idx[ex.shift_date])
        locked_week_hours_by_emp[emp.id] = round(total_locked, 2)

    # Precompute eligibility matrix & rejection diagnostics per slot
    x: dict[tuple[int, int], cp_model.IntVar] = {}
    eligible_emps_for_slot: dict[int, list[int]] = defaultdict(list)
    eligible_slots_for_emp: dict[int, list[int]] = defaultdict(list)
    preferred_pair: dict[tuple[int, int], bool] = {}
    slot_rejection_reasons: dict[int, Counter[str]] = defaultdict(Counter)

    for slot in slots:
        for emp in active_employees:
            ok, is_pref, reason = check_hard_eligibility(
                emp=emp,
                slot=slot,
                avail_rules=availability_by_emp.get(emp.id, []),
                leaves=leaves_by_emp.get(emp.id, []),
                locked_shifts=locked_shifts_by_emp.get(emp.id, []),
                min_rest_hours=min_rest_hours,
                allow_cross_branch=allow_cross_branch,
                current_locked_hours=locked_week_hours_by_emp[emp.id],
            )
            if ok:
                var = model.NewBoolVar(f"x_e{emp.id}_s{slot.slot_idx}")
                x[(emp.id, slot.slot_idx)] = var
                eligible_emps_for_slot[slot.slot_idx].append(emp.id)
                eligible_slots_for_emp[emp.id].append(slot.slot_idx)
                preferred_pair[(emp.id, slot.slot_idx)] = is_pref
            else:
                slot_rejection_reasons[slot.slot_idx][reason] += 1

    # 1. Coverage constraint: each slot is assigned to at most 1 employee, or marked unfilled
    unfilled_vars: dict[int, cp_model.IntVar] = {}
    for slot in slots:
        u = model.NewBoolVar(f"unfilled_s{slot.slot_idx}")
        unfilled_vars[slot.slot_idx] = u
        emp_vars = [x[(e_id, slot.slot_idx)] for e_id in eligible_emps_for_slot[slot.slot_idx]]
        model.Add(sum(emp_vars) + u == 1)

    # Precompute slot intervals for pairwise conflict checks
    slot_intervals = {
        s.slot_idx: shift_interval(s.shift_date, s.start_time, s.end_time, s.crosses_midnight)
        for s in slots
    }
    slot_by_idx = {s.slot_idx: s for s in slots}

    # 2. Employee-level hard constraints
    worked_day_vars: dict[tuple[int, int], cp_model.IntVar] = {}
    evening_count_vars: dict[int, cp_model.IntVar] = {}
    under_target_half_hours: dict[int, cp_model.IntVar] = {}
    over_target_half_hours: dict[int, cp_model.IntVar] = {}

    for emp in active_employees:
        e_slots = eligible_slots_for_emp.get(emp.id, [])
        if not e_slots:
            continue

        # 2a. Pairwise overlap & minimum rest period between candidate slots
        for i in range(len(e_slots)):
            s1 = e_slots[i]
            st1, en1 = slot_intervals[s1]
            for j in range(i + 1, len(e_slots)):
                s2 = e_slots[j]
                st2, en2 = slot_intervals[s2]
                conflict, _ = intervals_conflict(st1, en1, st2, en2, min_rest_hours)
                if conflict:
                    model.Add(x[(emp.id, s1)] + x[(emp.id, s2)] <= 1)

        # 2b. Maximum configurable weekly hours (hard cap in integer minutes)
        locked_mins = int(round(locked_week_hours_by_emp[emp.id] * 60))
        max_mins = int(round(emp.max_weekly_hours * 60))
        assigned_mins_expr = sum(
            slot_by_idx[s_idx].duration_minutes * x[(emp.id, s_idx)] for s_idx in e_slots
        )
        model.Add(assigned_mins_expr + locked_mins <= max_mins)

        # 2c. Daily worked indicator & max consecutive days hard cap
        slots_by_day: dict[int, list[int]] = defaultdict(list)
        for s_idx in e_slots:
            d_idx = date_to_day_idx.get(slot_by_idx[s_idx].shift_date)
            if d_idx is not None:
                slots_by_day[d_idx].append(s_idx)

        for d_idx in range(7):
            w_day = model.NewBoolVar(f"worked_e{emp.id}_d{d_idx}")
            worked_day_vars[(emp.id, d_idx)] = w_day
            day_slots = slots_by_day.get(d_idx, [])
            has_locked_today = d_idx in locked_days_by_emp[emp.id]
            if has_locked_today:
                model.Add(w_day == 1)
            elif not day_slots:
                model.Add(w_day == 0)
            else:
                for s_idx in day_slots:
                    model.Add(w_day >= x[(emp.id, s_idx)])
                model.Add(w_day <= sum(x[(emp.id, s_idx)] for s_idx in day_slots))

        if max_consecutive_days < 7:
            window = max_consecutive_days + 1
            for start_d in range(7 - window + 1):
                model.Add(
                    sum(worked_day_vars[(emp.id, d)] for d in range(start_d, start_d + window))
                    <= max_consecutive_days
                )

        # 2d. Soft objective helper variables: under/over target hours (in 30-min units)
        locked_half_hrs = int(round(locked_week_hours_by_emp[emp.id] * 2))
        target_half_hrs = int(round(emp.target_weekly_hours * 2))
        max_half_hrs = max(target_half_hrs, int(round(emp.max_weekly_hours * 2)))
        assigned_half_hrs_expr = sum(
            int(round(slot_by_idx[s_idx].scheduled_hours * 2)) * x[(emp.id, s_idx)]
            for s_idx in e_slots
        )

        under_var = model.NewIntVar(0, max_half_hrs, f"under_e{emp.id}")
        over_var = model.NewIntVar(0, max_half_hrs, f"over_e{emp.id}")
        model.Add(assigned_half_hrs_expr + locked_half_hrs + under_var - over_var == target_half_hrs)
        under_target_half_hours[emp.id] = under_var
        over_target_half_hours[emp.id] = over_var

        # 2e. Soft fairness: penalize > 3 evening/late closing shifts per week
        late_slots = [
            s_idx
            for s_idx in e_slots
            if slot_by_idx[s_idx].shift_category in ("Evening", "Late Closing")
        ]
        if len(late_slots) > 3:
            excess_late = model.NewIntVar(0, 7, f"exlate_e{emp.id}")
            model.Add(excess_late >= sum(x[(emp.id, s_idx)] for s_idx in late_slots) - 3)
            evening_count_vars[emp.id] = excess_late

    # 3. Objective function (minimize penalties, maximize preference bonuses)
    obj_terms: list[cp_model.LinearExpr] = []

    # Maximize coverage (huge penalty for any unfilled slot)
    for slot in slots:
        obj_terms.append(w.unfilled_slot_penalty * unfilled_vars[slot.slot_idx])

    # Per-assignment bonuses and cross-branch penalty
    for (e_id, s_idx), var in x.items():
        emp = emp_by_id[e_id]
        slot = slot_by_idx[s_idx]
        if preferred_pair.get((e_id, s_idx), False):
            obj_terms.append(-w.preferred_shift_bonus * var)
        if slot.day_of_week in emp.preferred_days:
            obj_terms.append(-w.preferred_day_bonus * var)
        if emp.assigned_branch_id != slot.branch_id:
            obj_terms.append(w.cross_branch_penalty * var)

    # Target hour alignment & fairness penalties
    for emp in active_employees:
        if emp.id in under_target_half_hours:
            obj_terms.append(w.under_target_weight(emp.employment_type) * under_target_half_hours[emp.id])
            obj_terms.append(w.over_target_per_half_hour * over_target_half_hours[emp.id])
        if emp.id in evening_count_vars:
            obj_terms.append(w.excess_evening_penalty * evening_count_vars[emp.id])
        # Penalize working 6+ days in a week when avoidable
        if (emp.id, 0) in worked_day_vars:
            sixth_day = model.NewIntVar(0, 2, f"sixth_e{emp.id}")
            model.Add(sixth_day >= sum(worked_day_vars[(emp.id, d)] for d in range(7)) - 5)
            obj_terms.append(w.sixth_day_penalty * sixth_day)

    model.Minimize(sum(obj_terms))

    # 4. Solve
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(1.0, float(time_limit_seconds))
    solver.parameters.num_search_workers = 4
    status_code = solver.Solve(model)
    status_name = solver.StatusName(status_code)
    elapsed_ms = int(round((time.perf_counter() - t0) * 1000))

    assigned_shifts: list[AssignedShiftResult] = []
    unfilled_slots: list[UnfilledSlotResult] = []
    hours_by_emp: dict[int, float] = defaultdict(float)
    shifts_count_by_emp: dict[int, int] = defaultdict(int)
    warnings: list[str] = []

    if status_code in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        for slot in slots:
            chosen_emp_id: int | None = None
            for emp_id in eligible_emps_for_slot[slot.slot_idx]:
                if solver.Value(x[(emp_id, slot.slot_idx)]) == 1:
                    chosen_emp_id = emp_id
                    break

            if chosen_emp_id is not None:
                emp = emp_by_id[chosen_emp_id]
                assigned_shifts.append(
                    AssignedShiftResult(
                        slot=slot,
                        employee_id=emp.id,
                        employee_code=emp.employee_code,
                        employee_name=emp.full_name,
                        is_preferred=preferred_pair.get((emp.id, slot.slot_idx), False),
                        is_cross_branch=(emp.assigned_branch_id != slot.branch_id),
                    )
                )
                hours_by_emp[emp.id] += slot.scheduled_hours
                shifts_count_by_emp[emp.id] += 1

                # Pending leave risk warning
                has_pend, pend_msg = has_pending_leave(leaves_by_emp.get(emp.id, []), slot.shift_date)
                if has_pend:
                    warnings.append(
                        f"Risk: {emp.full_name} assigned on {slot.shift_date} ({slot.shift_name}) has {pend_msg}."
                    )
            else:
                blocks = dict(slot_rejection_reasons[slot.slot_idx].most_common(5))
                if eligible_emps_for_slot[slot.slot_idx]:
                    reason_summary = "All eligible staff reached hour, overlap, or rest-period limits"
                else:
                    top_reasons = ", ".join(f"{k} ({v})" for k, v in list(blocks.items())[:3])
                    reason_summary = f"No eligible candidates: {top_reasons}" if top_reasons else "No eligible candidates"
                unfilled_slots.append(
                    UnfilledSlotResult(slot=slot, reason_summary=reason_summary, candidate_blocks=blocks)
                )
    else:
        for slot in slots:
            unfilled_slots.append(
                UnfilledSlotResult(
                    slot=slot,
                    reason_summary=f"Solver did not find a feasible solution ({status_name})",
                    candidate_blocks=dict(slot_rejection_reasons[slot.slot_idx]),
                )
            )
        warnings.append(f"CP-SAT solver ended with status {status_name}.")

    # Build per-employee summaries (for employees of this branch + anyone assigned cross-branch)
    relevant_emps = [
        e for e in active_employees if e.assigned_branch_id == branch_id or hours_by_emp.get(e.id, 0.0) > 0
    ]
    employee_summaries: list[EmployeeScheduleSummary] = []

    for emp in relevant_emps:
        this_hrs = round(hours_by_emp.get(emp.id, 0.0), 2)
        other_hrs = round(locked_week_hours_by_emp.get(emp.id, 0.0), 2)
        total_hrs = round(this_hrs + other_hrs, 2)
        flags: list[str] = []

        if emp.max_weekly_hours > 0 and (total_hrs / emp.max_weekly_hours) * 100.0 >= hour_warning_pct:
            flags.append("Approaching Max Limit")
            warnings.append(
                f"Hour Limit: {emp.full_name} scheduled for {total_hrs:.1f}h / {emp.max_weekly_hours:.1f}h max."
            )
        if emp.employment_type == "Part-time" and total_hrs < emp.target_weekly_hours - 0.5:
            flags.append("PT Below Target")
            warnings.append(
                f"Part-time Target: {emp.full_name} has {total_hrs:.1f}h vs {emp.target_weekly_hours:.1f}h target."
            )
        if shifts_count_by_emp.get(emp.id, 0) == 0 and emp.assigned_branch_id == branch_id:
            flags.append("No Shifts Assigned")

        employee_summaries.append(
            EmployeeScheduleSummary(
                employee_id=emp.id,
                employee_code=emp.employee_code,
                full_name=emp.full_name,
                employment_type=emp.employment_type,
                assigned_branch_id=emp.assigned_branch_id,
                target_weekly_hours=emp.target_weekly_hours,
                max_weekly_hours=emp.max_weekly_hours,
                scheduled_hours_this_branch=this_hrs,
                other_branch_hours=other_hrs,
                total_weekly_hours=total_hrs,
                shifts_count=shifts_count_by_emp.get(emp.id, 0),
                status_flags=flags,
            )
        )

    if unfilled_slots:
        warnings.insert(0, f"Understaffing Alert: {len(unfilled_slots)} shift slot(s) could not be filled.")

    return OptimizationResult(
        branch_id=branch_id,
        week_start_date=week_start.isoformat(),
        solver_status=status_name,
        solve_time_ms=elapsed_ms,
        total_required_slots=len(slots),
        filled_count=len(assigned_shifts),
        unfilled_count=len(unfilled_slots),
        assigned_shifts=assigned_shifts,
        unfilled_slots=unfilled_slots,
        employee_summaries=employee_summaries,
        warnings=list(dict.fromkeys(warnings)),
    )
