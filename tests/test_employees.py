"""Employee registration, validation, deactivation, and Excel import tests."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest

from modules.attendance import record_attendance
from modules.employees import (
    create_employee,
    get_employee,
    import_employees_from_excel,
    list_employees,
    set_employee_active,
)
from modules.working_hours import calculate_working_hours


def test_auto_employee_id_and_duplicate_prevention(base_setup):
    db = base_setup["db"]
    e1 = create_employee(
        full_name="Aiman Hakimi",
        employment_type="Full-time",
        primary_position_id=base_setup["pos_kit"]["id"],
        assigned_branch_id=base_setup["branch_a"]["id"],
        contact_number="+60 12-111 2222",
        db_path=db,
    )
    e2 = create_employee(
        full_name="Siti Aminah",
        employment_type="Part-time",
        primary_position_id=base_setup["pos_svc"]["id"],
        assigned_branch_id=base_setup["branch_a"]["id"],
        db_path=db,
    )
    assert e1["employee_code"] == "SW-0001"
    assert e2["employee_code"] == "SW-0002"

    # Duplicate employee_code rejected
    with pytest.raises(ValueError, match="Duplicate employee ID"):
        create_employee(
            full_name="Other Person",
            employment_type="Full-time",
            primary_position_id=base_setup["pos_kit"]["id"],
            assigned_branch_id=base_setup["branch_b"]["id"],
            employee_code="SW-0001",
            db_path=db,
        )

    # Duplicate name + branch rejected
    with pytest.raises(ValueError, match="Duplicate employee record"):
        create_employee(
            full_name="Aiman Hakimi",
            employment_type="Full-time",
            primary_position_id=base_setup["pos_kit"]["id"],
            assigned_branch_id=base_setup["branch_a"]["id"],
            db_path=db,
        )


def test_deactivation_retains_history_and_excludes_future(base_setup):
    db = base_setup["db"]
    emp = create_employee(
        full_name="Zul Ariffin",
        employment_type="Full-time",
        primary_position_id=base_setup["pos_kit"]["id"],
        assigned_branch_id=base_setup["branch_a"]["id"],
        db_path=db,
    )
    record_attendance(
        employee_id=emp["id"],
        branch_id=base_setup["branch_a"]["id"],
        work_date="2026-12-07",
        clock_in="08:00",
        clock_out="16:00",
        unpaid_break_minutes=0,
        db_path=db,
    )
    set_employee_active(emp["id"], False, db_path=db)

    assert get_employee(emp["id"], db_path=db)["is_active"] == 0
    assert len(list_employees(active_only=True, db_path=db)) == 0
    # Historical attendance retained
    hrs = calculate_working_hours("2026-12-07", "2026-12-13", db_path=db)
    assert len(hrs) == 1
    assert hrs[0]["actual_hours"] == 8.0


def test_invalid_employee_fields_and_excel_import_validation(base_setup, tmp_path: Path):
    db = base_setup["db"]
    with pytest.raises(ValueError, match="Full name is required"):
        create_employee("", "Full-time", base_setup["pos_kit"]["id"], base_setup["branch_a"]["id"], db_path=db)

    with pytest.raises(ValueError, match="Invalid employment type"):
        create_employee("Test Staff", "Contractor", base_setup["pos_kit"]["id"], base_setup["branch_a"]["id"], db_path=db)

    with pytest.raises(ValueError, match="Invalid assigned_branch_id"):
        create_employee("Test Staff", "Full-time", base_setup["pos_kit"]["id"], 9999, db_path=db)

    # Excel import with mix of valid and invalid rows (must report all errors, not silently skip)
    xlsx_path = tmp_path / "emp_test.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Employees"
    ws.append([
        "Employee ID", "Name", "Employment Type", "Position", "Branch",
        "Weekly Hour Target", "Maximum Hours", "Employment Status",
    ])
    ws.append(["SW-0100", "Farah Nadia", "Part-time", "Service", "Branch Alpha", 20, 30, "Active"])
    ws.append(["SW-0100", "Duplicate ID", "Part-time", "Service", "Branch Alpha", 20, 30, "Active"])
    ws.append(["", "", "InvalidType", "NoSuchRole", "NoSuchBranch", 20, 10, "Active"])
    wb.save(xlsx_path)

    res = import_employees_from_excel(xlsx_path, db_path=db)
    assert res["imported_count"] == 1
    assert res["imported_codes"] == ["SW-0100"]
    assert len(res["errors"]) >= 5
