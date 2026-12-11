"""Hard constraints, time-interval math, and availability evaluation for SHIFTWISE."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Iterable


@dataclass(frozen=True)
class EmployeeSpec:
    id: int
    employee_code: str
    full_name: str
    employment_type: str
    primary_position_id: int
    assigned_branch_id: int
    is_active: bool
    target_weekly_hours: float
    max_weekly_hours: float
    preferred_days: tuple[int, ...]  # 0=Mon .. 6=Sun
    skill_position_ids: frozenset[int]


@dataclass(frozen=True)
class AvailabilityRule:
    employee_id: int
    day_of_week: int | None  # 0=Mon .. 6=Sun
    specific_date: str | None  # YYYY-MM-DD
    shift_period: str  # All Day, Morning, Afternoon, Evening, Late Closing, Custom
    available_from: str | None
    available_until: str | None
    status: str  # Available, Preferred, Unavailable, Not Specified


@dataclass(frozen=True)
class LeaveSpan:
    employee_id: int
    start_date: str  # YYYY-MM-DD
    end_date: str    # YYYY-MM-DD
    status: str      # Approved, Pending, ...
    leave_type: str = ""


@dataclass(frozen=True)
class ExistingShiftSpan:
    shift_id: int | None
    employee_id: int
    branch_id: int
    shift_date: str
    start_time: str
    end_time: str
    crosses_midnight: bool
    scheduled_hours: float
    schedule_id: int | None = None


@dataclass(frozen=True)
class ShiftSlot:
    slot_idx: int
    branch_id: int
    shift_date: str
    day_of_week: int  # 0=Mon .. 6=Sun
    shift_template_id: int | None
    shift_name: str
    shift_category: str  # Morning, Afternoon, Evening, Late Closing
    position_id: int
    position_name: str
    start_time: str
    end_time: str
    unpaid_break_minutes: int
    crosses_midnight: bool
    scheduled_hours: float
    duration_minutes: int


def parse_hhmm(value: str) -> time:
    """Parse HH:MM (or HH:MM:SS) strictly into a time object."""
    text = value.strip()
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).time()
        except ValueError:
            continue
    raise ValueError(f"Invalid time format '{value}'; expected HH:MM")


def parse_iso_date(value: str | date) -> date:
    """Parse YYYY-MM-DD string or return date object."""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    return date.fromisoformat(str(value).strip())


def detect_crosses_midnight(start_time: str, end_time: str) -> bool:
    """Return True if end_time is earlier than or equal to start_time."""
    t_start = parse_hhmm(start_time)
    t_end = parse_hhmm(end_time)
    return t_end <= t_start


def shift_interval(
    shift_date: str | date,
    start_time: str,
    end_time: str,
    crosses_midnight: bool | None = None,
) -> tuple[datetime, datetime]:
    """Return exact (start_dt, end_dt) handling shifts that cross midnight."""
    d = parse_iso_date(shift_date)
    t_start = parse_hhmm(start_time)
    t_end = parse_hhmm(end_time)
    start_dt = datetime.combine(d, t_start)
    crosses = detect_crosses_midnight(start_time, end_time) if crosses_midnight is None else bool(crosses_midnight)
    if crosses or t_end <= t_start:
        end_dt = datetime.combine(d + timedelta(days=1), t_end)
    else:
        end_dt = datetime.combine(d, t_end)
    return start_dt, end_dt


def calc_net_hours(
    start_time: str,
    end_time: str,
    unpaid_break_minutes: int = 0,
    crosses_midnight: bool | None = None,
) -> float:
    """Compute net working hours after deducting unpaid break, handling overnight shifts."""
    if unpaid_break_minutes < 0:
        raise ValueError("Unpaid break duration cannot be negative.")
    start_dt, end_dt = shift_interval(date(2026, 1, 1), start_time, end_time, crosses_midnight)
    gross_minutes = (end_dt - start_dt).total_seconds() / 60.0
    net_minutes = max(0.0, gross_minutes - float(unpaid_break_minutes))
    return round(net_minutes / 60.0, 2)


def intervals_conflict(
    start1: datetime,
    end1: datetime,
    start2: datetime,
    end2: datetime,
    min_rest_hours: float = 11.0,
) -> tuple[bool, str]:
    """Check if two shift intervals overlap or violate the minimum rest period."""
    # Strict overlap check
    if start1 < end2 and start2 < end1:
        return True, "Overlaps with another scheduled shift"

    min_rest = timedelta(hours=float(min_rest_hours))
    if end1 <= start2:
        gap = start2 - end1
    else:
        gap = start1 - end2

    if gap < min_rest:
        gap_hours = round(gap.total_seconds() / 3600.0, 1)
        return True, f"Insufficient rest period ({gap_hours}h < {min_rest_hours}h required)"

    return False, ""


def _rule_covers_shift(
    rule: AvailabilityRule,
    shift_date: date,
    start_time: str,
    end_time: str,
    shift_category: str,
    crosses_midnight: bool,
) -> tuple[bool, str]:
    """Check whether an Available/Preferred rule covers the full shift window."""
    if rule.status not in ("Available", "Preferred"):
        return False, f"Status is {rule.status}"

    # If custom time bounds are specified on the rule, verify full interval containment
    if rule.available_from and rule.available_until:
        avail_start, avail_end = shift_interval(
            shift_date,
            rule.available_from,
            rule.available_until,
            detect_crosses_midnight(rule.available_from, rule.available_until),
        )
        sh_start, sh_end = shift_interval(shift_date, start_time, end_time, crosses_midnight)
        if avail_start <= sh_start and avail_end >= sh_end:
            return True, "Covered by available time window"
        return False, f"Partially available only ({rule.available_from}-{rule.available_until})"

    if rule.shift_period == "All Day":
        return True, "Available all day"

    if rule.shift_period == shift_category:
        return True, f"Matches {shift_category} availability"

    # Evening availability covers Late Closing only if explicit, otherwise require exact period or All Day
    return False, f"Available only for {rule.shift_period}, not {shift_category}"


def evaluate_availability(
    avail_rules: Iterable[AvailabilityRule],
    shift_date: str | date,
    start_time: str,
    end_time: str,
    shift_category: str,
    crosses_midnight: bool = False,
) -> tuple[bool, bool, str]:
    """
    Evaluate employee availability for a specific shift.
    Returns (is_eligible, is_preferred, reason).

    CRITICAL RULE: Missing or 'Not Specified' availability NEVER implies permission.
    Date-specific entries override recurring weekday entries.
    """
    d = parse_iso_date(shift_date)
    d_str = d.isoformat()
    dow = d.weekday()

    rules = list(avail_rules)
    date_rules = [r for r in rules if r.specific_date == d_str]
    applicable = date_rules if date_rules else [r for r in rules if r.specific_date is None and r.day_of_week == dow]

    if not applicable:
        return False, False, "Availability not specified"

    # If any applicable rule explicitly marks Unavailable, block scheduling
    if any(r.status == "Unavailable" for r in applicable) and not any(
        r.status in ("Available", "Preferred") for r in applicable
    ):
        return False, False, "Marked unavailable"

    if all(r.status == "Not Specified" for r in applicable):
        return False, False, "Availability not specified"

    # Check if any Available/Preferred rule covers the full shift
    partial_reasons: list[str] = []
    for r in applicable:
        if r.status in ("Available", "Preferred"):
            ok, reason = _rule_covers_shift(r, d, start_time, end_time, shift_category, crosses_midnight)
            if ok:
                return True, (r.status == "Preferred"), reason
            partial_reasons.append(reason)

    if any(r.status == "Unavailable" for r in applicable):
        return False, False, "Marked unavailable"

    return False, False, partial_reasons[0] if partial_reasons else "Availability does not cover full shift"


def has_approved_leave(
    leaves: Iterable[LeaveSpan],
    shift_date: str | date,
) -> tuple[bool, str]:
    """Check if an employee has Approved leave covering shift_date."""
    d_str = parse_iso_date(shift_date).isoformat()
    for lv in leaves:
        if lv.status == "Approved" and lv.start_date <= d_str <= lv.end_date:
            label = lv.leave_type or "Approved Leave"
            return True, f"On approved leave ({label}: {lv.start_date} to {lv.end_date})"
    return False, ""


def has_pending_leave(
    leaves: Iterable[LeaveSpan],
    shift_date: str | date,
) -> tuple[bool, str]:
    """Check if an employee has Pending leave covering shift_date (warning only)."""
    d_str = parse_iso_date(shift_date).isoformat()
    for lv in leaves:
        if lv.status == "Pending" and lv.start_date <= d_str <= lv.end_date:
            return True, f"Pending leave request ({lv.leave_type}: {lv.start_date} to {lv.end_date})"
    return False, ""


def check_hard_eligibility(
    emp: EmployeeSpec,
    slot: ShiftSlot,
    avail_rules: Iterable[AvailabilityRule],
    leaves: Iterable[LeaveSpan],
    locked_shifts: Iterable[ExistingShiftSpan],
    min_rest_hours: float = 11.0,
    allow_cross_branch: bool = False,
    current_locked_hours: float = 0.0,
) -> tuple[bool, bool, str]:
    """
    Evaluate all hard constraints for assigning `emp` to `slot`.
    Returns (is_eligible, is_preferred, reason).
    """
    if not emp.is_active:
        return False, False, "Employee is inactive"

    if slot.position_id not in emp.skill_position_ids:
        return False, False, f"Not qualified for {slot.position_name}"

    if not allow_cross_branch and emp.assigned_branch_id != slot.branch_id:
        return False, False, "Assigned to another branch"

    on_leave, leave_reason = has_approved_leave(leaves, slot.shift_date)
    if on_leave:
        return False, False, leave_reason

    avail_ok, is_preferred, avail_reason = evaluate_availability(
        avail_rules,
        slot.shift_date,
        slot.start_time,
        slot.end_time,
        slot.shift_category,
        slot.crosses_midnight,
    )
    if not avail_ok:
        return False, False, avail_reason

    slot_start, slot_end = shift_interval(slot.shift_date, slot.start_time, slot.end_time, slot.crosses_midnight)
    for ex in locked_shifts:
        ex_start, ex_end = shift_interval(ex.shift_date, ex.start_time, ex.end_time, ex.crosses_midnight)
        conflict, conflict_reason = intervals_conflict(slot_start, slot_end, ex_start, ex_end, min_rest_hours)
        if conflict:
            return False, False, conflict_reason

    if current_locked_hours + slot.scheduled_hours > emp.max_weekly_hours + 1e-6:
        return (
            False,
            False,
            f"Would exceed max weekly hours ({current_locked_hours + slot.scheduled_hours:.1f}h > {emp.max_weekly_hours:.1f}h)",
        )

    return True, is_preferred, "Eligible"
