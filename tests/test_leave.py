"""Leave request workflow, risk flagging, and availability conflict tests."""

from __future__ import annotations

import pytest

from modules.availability import set_weekly_availability
from modules.branches import upsert_staffing_requirement
from modules.employees import create_employee
from modules.leave_management import (
    get_pending_leave_risks,
    review_leave_request,
    submit_leave_request,
)
from modules.scheduling import (
    generate_weekly_schedule,
    get_schedule_shifts,
    publish_schedule,
)


def test_approved_leave_blocks_future_scheduling_and_validates_dates(base_setup):
    db = base_setup["db"]
    b_a = base_setup["branch_a"]["id"]
    kit = base_setup["pos_kit"]["id"]

    emp = create_employee("Hakim", "Full-time", kit, b_a, db_path=db)
    for d in range(7):
        set_weekly_availability(emp["id"], d, "All Day", "Available", db_path=db)

    # Invalid date range rejected
    with pytest.raises(ValueError, match="End date cannot be earlier"):
        submit_leave_request(emp["id"], "Annual Leave", "2026-12-10", "2026-12-08", db_path=db)

    # Approve leave for Mon & Tue (2026-12-07 to 2026-12-08) inclusive
    submit_leave_request(
        emp["id"], "Annual Leave", "2026-12-07", "2026-12-08", auto_approve=True, db_path=db
    )
    upsert_staffing_requirement(b_a, base_setup["tpl_morning"]["id"], kit, "Weekday", 1, 1, db_path=db)

    gen = generate_weekly_schedule(b_a, "2026-12-07", db_path=db)
    shifts = get_schedule_shifts(gen["schedule_id"], db_path=db)
    emp_dates = {s["shift_date"] for s in shifts if s["employee_id"] == emp["id"]}
    assert "2026-12-07" not in emp_dates
    assert "2026-12-08" not in emp_dates
    assert "2026-12-09" in emp_dates


def test_pending_leave_does_not_alter_published_roster_until_approved(base_setup):
    db = base_setup["db"]
    b_a = base_setup["branch_a"]["id"]
    kit = base_setup["pos_kit"]["id"]

    emp = create_employee("Aina", "Full-time", kit, b_a, db_path=db)
    set_weekly_availability(emp["id"], 0, "All Day", "Available", db_path=db)
    upsert_staffing_requirement(b_a, base_setup["tpl_morning"]["id"], kit, "Weekday", 1, 1, db_path=db)

    gen = generate_weekly_schedule(b_a, "2026-12-07", db_path=db)
    publish_schedule(gen["schedule_id"], db_path=db)

    # Submit pending leave overlapping Monday 2026-12-07
    sub = submit_leave_request(emp["id"], "Medical Leave", "2026-12-07", "2026-12-07", auto_approve=False, db_path=db)
    leave_id = sub["leave"]["id"]

    # Published shift must NOT change while leave is Pending
    shifts_pending = get_schedule_shifts(gen["schedule_id"], db_path=db)
    assert shifts_pending[0]["status"] == "Assigned"
    assert shifts_pending[0]["employee_id"] == emp["id"]

    # Must be visible as a scheduling risk
    risks = get_pending_leave_risks(branch_id=b_a, week_start_date="2026-12-07", db_path=db)
    assert len(risks) == 1
    assert risks[0]["employee_id"] == emp["id"]

    # Approving leave must mark affected shift as 'Needs Replacement'
    res = review_leave_request(leave_id, "Approved", reviewed_by="Daniel Tan", db_path=db)
    assert len(res["affected_shifts"]) == 1
    shifts_after = get_schedule_shifts(gen["schedule_id"], db_path=db)
    assert shifts_after[0]["status"] == "Needs Replacement"
    assert shifts_after[0]["employee_id"] is None
    assert shifts_after[0]["original_employee_id"] == emp["id"]


def test_availability_change_flags_conflict_without_changing_published_schedule(base_setup):
    db = base_setup["db"]
    b_a = base_setup["branch_a"]["id"]
    kit = base_setup["pos_kit"]["id"]

    emp = create_employee("Bala", "Full-time", kit, b_a, db_path=db)
    set_weekly_availability(emp["id"], 0, "All Day", "Available", db_path=db)
    upsert_staffing_requirement(b_a, base_setup["tpl_morning"]["id"], kit, "Weekday", 1, 1, db_path=db)

    gen = generate_weekly_schedule(b_a, "2026-12-07", db_path=db)
    publish_schedule(gen["schedule_id"], db_path=db)

    # Change Monday availability to Unavailable -> conflict flagged, shift kept intact
    res = set_weekly_availability(emp["id"], 0, "All Day", "Unavailable", db_path=db)
    assert len(res["conflicts"]) == 1
    shifts = get_schedule_shifts(gen["schedule_id"], db_path=db)
    assert shifts[0]["employee_id"] == emp["id"]
    assert shifts[0]["status"] == "Assigned"
