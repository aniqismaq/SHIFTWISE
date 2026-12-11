"""Working hours, break deductions, overnight shifts, monthly totals, and OT review tests."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest

from modules.attendance import import_attendance_from_file, record_attendance
from modules.employees import create_employee
from modules.working_hours import (
    calculate_working_hours,
    get_monthly_working_hours,
    review_overtime,
)


def test_break_deduction_overnight_weekly_monthly_and_ot_review(base_setup):
    db = base_setup["db"]
    b_a = base_setup["branch_a"]["id"]
    kit = base_setup["pos_kit"]["id"]

    # Full-time employee: target 40h, max 45h (OT threshold 45h)
    ft = create_employee("Zaki", "Full-time", kit, b_a, target_weekly_hours=40, max_weekly_hours=45, db_path=db)

    # Record 5 days x 9h gross - 30m break = 8.5h/day (42.5h), plus Sat overnight 18:00 -> 01:00 - 30m break = 6.5h => 49.0h total!
    for day in ("2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"):
        rec = record_attendance(ft["id"], b_a, day, "08:00", "17:00", unpaid_break_minutes=30, db_path=db)
        assert rec["actual_hours"] == 8.5

    overnight = record_attendance(ft["id"], b_a, "2026-12-12", "18:00", "01:00", unpaid_break_minutes=30, db_path=db)
    assert overnight["crosses_midnight"] == 1
    assert overnight["actual_hours"] == 6.5

    wk_summary = calculate_working_hours("2026-12-07", "2026-12-13", branch_id=b_a, db_path=db)
    assert len(wk_summary) == 1
    row = wk_summary[0]
    assert row["actual_hours"] == 49.0
    assert row["additional_hours"] == 9.0  # 49 - 40 target
    assert row["potential_overtime_hours"] == 4.0  # 49 - 45 FT weekly OT threshold
    assert row["limit_warning"] is True
    assert row["approved_overtime_hours"] == 0.0  # Not auto-approved!

    # Manager reviews & approves 4.0h overtime
    review_overtime(ft["id"], "2026-12-07", "2026-12-13", approved_overtime_hours=4.0, status="Approved", reviewed_by="Daniel Tan", db_path=db)
    wk_after = calculate_working_hours("2026-12-07", "2026-12-13", branch_id=b_a, db_path=db)
    assert wk_after[0]["approved_overtime_hours"] == 4.0
    assert wk_after[0]["overtime_status"] == "Approved"

    # Monthly cumulative summary
    monthly = get_monthly_working_hours(2026, 12, branch_id=b_a, db_path=db)
    assert monthly[0]["actual_hours"] == 49.0


def test_part_time_remaining_target_and_invalid_attendance_validation(base_setup, tmp_path: Path):
    db = base_setup["db"]
    b_a = base_setup["branch_a"]["id"]
    svc = base_setup["pos_svc"]["id"]

    pt = create_employee("Emily", "Part-time", svc, b_a, target_weekly_hours=20, max_weekly_hours=30, db_path=db)
    record_attendance(pt["id"], b_a, "2026-12-07", "09:00", "15:00", unpaid_break_minutes=0, db_path=db)

    wk = calculate_working_hours("2026-12-07", "2026-12-13", branch_id=b_a, db_path=db)
    assert wk[0]["actual_hours"] == 6.0
    assert wk[0]["remaining_target_hours"] == 14.0

    # Invalid time format rejected directly
    with pytest.raises(ValueError, match="Invalid time format"):
        record_attendance(pt["id"], b_a, "2026-12-08", "25:99", "17:00", db_path=db)

    # Excel attendance import validation (1 valid overnight row + 2 invalid rows)
    xl = tmp_path / "att_test.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Attendance"
    ws.append(["Employee ID", "Date", "Clock-in", "Clock-out", "Break Duration"])
    ws.append([pt["employee_code"], "2026-12-08", "18:00", "00:30", 30])  # Valid 6.0h overnight
    ws.append(["SW-9999", "2026-12-08", "08:00", "14:00", 0])             # Invalid employee ID
    ws.append([pt["employee_code"], "not-a-date", "bad-time", "14:00", -5])  # Invalid date, time, break
    wb.save(xl)

    res = import_attendance_from_file(xl, db_path=db)
    assert res["imported_count"] == 1
    assert len(res["errors"]) >= 4
