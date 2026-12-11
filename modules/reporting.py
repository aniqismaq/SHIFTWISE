"""Excel templates, Excel/PDF exports, and operational dashboard metrics for SHIFTWISE."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import openpyxl
from fpdf import FPDF
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from database.db import PROJECT_ROOT, get_connection, get_setting
from modules.branches import get_branch, get_staffing_requirements
from modules.leave_management import get_pending_leave_risks
from modules.scheduling import get_active_schedule, get_schedule_shifts
from modules.working_hours import calculate_working_hours
from scheduling_engine.constraints import parse_iso_date

HEADER_FILL = PatternFill("solid", fgColor="1E3A8A")
SUBHEADER_FILL = PatternFill("solid", fgColor="DBEAFE")
HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
BOLD_FONT = Font(name="Calibri", size=10, bold=True, color="0F172A")
THIN_BORDER = Border(
    left=Side(style="thin", color="CBD5E1"),
    right=Side(style="thin", color="CBD5E1"),
    top=Side(style="thin", color="CBD5E1"),
    bottom=Side(style="thin", color="CBD5E1"),
)


def _auto_fit(ws: openpyxl.worksheet.worksheet.Worksheet, min_width: int = 12, max_width: int = 38) -> None:
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        longest = 0
        for cell in col:
            val = str(cell.value or "")
            longest = max(longest, len(val))
        ws.column_dimensions[col_letter].width = max(min_width, min(max_width, longest + 3))


def _style_header_row(ws: openpyxl.worksheet.worksheet.Worksheet, row_idx: int = 1) -> None:
    for cell in ws[row_idx]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN_BORDER


def generate_import_templates(output_dir: Path | str | None = None) -> dict[str, Path]:
    """Create styled Excel import templates for Employees, Availability, and Attendance."""
    out_dir = Path(output_dir) if output_dir else (PROJECT_ROOT / "templates")
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Employee Import Template
    emp_path = out_dir / "employee_import.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Employees"
    ws.append([
        "Employee ID", "Name", "Employment Type", "Position", "Branch",
        "Weekly Hour Target", "Maximum Hours", "Employment Status", "Contact Number", "Start Date",
    ])
    _style_header_row(ws, 1)
    ws.append(["", "Farah Nadia binti Razak", "Part-time", "Service Crew", "KLCC Pavilion Outlet", 20, 30, "Active", "+60 12-345 6789", "2026-12-01"])
    ws.append(["", "Lim Wei Jie", "Full-time", "Line Cook", "Petaling Jaya SS2 Outlet", 40, 45, "Active", "+60 17-889 1122", "2026-12-01"])
    inst = wb.create_sheet("Instructions")
    inst.append(["Column", "Required", "Valid Values / Notes"])
    _style_header_row(inst, 1)
    for row in [
        ("Employee ID", "Optional", "Leave blank to auto-generate (SW-XXXX) or provide unique ID."),
        ("Name", "Yes", "Employee full name."),
        ("Employment Type", "Yes", "Full-time | Part-time | Temporary"),
        ("Position", "Yes", "Must match an existing Position name (e.g., Kitchen Crew, Line Cook, Service Crew, Cashier, Shift Supervisor, Barista / Beverage)."),
        ("Branch", "Yes", "Branch name or branch code (e.g., KLCC Pavilion Outlet or BR-KLCC)."),
        ("Weekly Hour Target", "Yes", "Numeric hours >= 0."),
        ("Maximum Hours", "Yes", "Numeric hours >= Weekly Hour Target."),
        ("Employment Status", "Yes", "Active | Inactive"),
    ]:
        inst.append(list(row))
    _auto_fit(ws)
    _auto_fit(inst)
    wb.save(emp_path)

    # 2. Availability Import Template
    avail_path = out_dir / "availability_import.xlsx"
    wb2 = openpyxl.Workbook()
    ws2 = wb2.active
    ws2.title = "Availability"
    ws2.append(["Employee ID", "Date or Weekday", "Available from", "Available until", "Availability Status", "Preferred Shift"])
    _style_header_row(ws2, 1)
    ws2.append(["SW-0001", "Monday", "08:00", "16:00", "Preferred", "Morning"])
    ws2.append(["SW-0001", "Wednesday", "", "", "Unavailable", "All Day"])
    ws2.append(["SW-0002", "2026-12-19", "14:00", "22:00", "Available", "Evening"])
    inst2 = wb2.create_sheet("Instructions")
    inst2.append(["Column", "Required", "Valid Values / Notes"])
    _style_header_row(inst2, 1)
    for row in [
        ("Employee ID", "Yes", "Existing Employee ID (e.g. SW-0001)."),
        ("Date or Weekday", "Yes", "Weekday name (Monday..Sunday) or specific date (YYYY-MM-DD)."),
        ("Available from", "Optional", "HH:MM (24-hour, e.g. 08:00)."),
        ("Available until", "Optional", "HH:MM (24-hour, e.g. 18:00)."),
        ("Availability Status", "Yes", "Available | Preferred | Unavailable | Not Specified"),
        ("Preferred Shift", "Optional", "All Day | Morning | Afternoon | Evening | Late Closing | Custom"),
    ]:
        inst2.append(list(row))
    _auto_fit(ws2)
    _auto_fit(inst2)
    wb2.save(avail_path)

    # 3. Attendance Import Template
    att_path = out_dir / "attendance_import.xlsx"
    wb3 = openpyxl.Workbook()
    ws3 = wb3.active
    ws3.title = "Attendance"
    ws3.append(["Employee ID", "Date", "Clock-in", "Clock-out", "Break Duration"])
    _style_header_row(ws3, 1)
    ws3.append(["SW-0001", "2026-12-07", "08:00", "14:00", 0])
    ws3.append(["SW-0002", "2026-12-07", "14:00", "22:15", 30])
    ws3.append(["SW-0003", "2026-12-07", "18:00", "01:00", 30])
    inst3 = wb3.create_sheet("Instructions")
    inst3.append(["Column", "Required", "Valid Values / Notes"])
    _style_header_row(inst3, 1)
    for row in [
        ("Employee ID", "Yes", "Existing Employee ID (e.g. SW-0001)."),
        ("Date", "Yes", "YYYY-MM-DD."),
        ("Clock-in", "Yes", "HH:MM (24-hour)."),
        ("Clock-out", "Yes", "HH:MM (24-hour). Overnight shifts (e.g., 18:00 to 01:00) are calculated automatically."),
        ("Break Duration", "Optional", "Unpaid break duration in minutes (e.g., 30)."),
    ]:
        inst3.append(list(row))
    _auto_fit(ws3)
    _auto_fit(inst3)
    wb3.save(att_path)

    return {
        "employee_import": emp_path,
        "availability_import": avail_path,
        "attendance_import": att_path,
    }


def export_schedule_excel(
    branch_id: int,
    week_start_date: str | date,
    output_path: Path | str | None = None,
    db_path: Path | str | None = None,
) -> Path:
    """Export weekly roster to a multi-sheet styled Excel workbook."""
    wk_start = parse_iso_date(week_start_date)
    wk_str = wk_start.isoformat()
    branch = get_branch(branch_id, db_path=db_path)
    if branch is None:
        raise ValueError(f"Branch ID {branch_id} not found.")

    sched = get_active_schedule(branch_id, wk_str, db_path=db_path)
    shifts = get_schedule_shifts(sched["id"], db_path=db_path) if sched else []

    out_dir = PROJECT_ROOT / "data" / "exports"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = Path(output_path) if output_path else out_dir / f"schedule_{branch['branch_code']}_{wk_str}.xlsx"

    wb = openpyxl.Workbook()

    # Sheet 1: Detailed Shift Schedule
    ws_det = wb.active
    ws_det.title = "Schedule Detail"
    ws_det.append(["Employee", "Employee ID", "Branch", "Date", "Shift", "Position", "Start Time", "End Time", "Scheduled Hours", "Status"])
    _style_header_row(ws_det, 1)
    for s in shifts:
        ws_det.append([
            s["employee_name"] or "[UNFILLED]",
            s["employee_code"] or "-",
            s["branch_name"],
            s["shift_date"],
            s["shift_name"],
            s["position_name"],
            s["start_time"],
            s["end_time"],
            float(s["scheduled_hours"]),
            s["status"],
        ])
    for row in ws_det.iter_rows(min_row=2):
        for cell in row:
            cell.border = THIN_BORDER
    _auto_fit(ws_det)

    # Sheet 2: Weekly Grid (Employee x Mon..Sun)
    ws_grid = wb.create_sheet("Weekly Grid")
    week_dates = [(wk_start + timedelta(days=i)).isoformat() for i in range(7)]
    day_headers = [(wk_start + timedelta(days=i)).strftime("%a %d-%b") for i in range(7)]
    ws_grid.append(["Employee ID", "Employee", "Type", *day_headers, "Total Hours"])
    _style_header_row(ws_grid, 1)

    by_emp: dict[str, dict[str, Any]] = {}
    for s in shifts:
        if not s["employee_id"]:
            continue
        key = s["employee_code"]
        entry = by_emp.setdefault(
            key,
            {"code": key, "name": s["employee_name"], "type": s["employment_type"], "days": defaultdict(list), "hrs": 0.0},
        )
        entry["days"][s["shift_date"]].append(f"{s['shift_name']} ({s['position_name']})")
        entry["hrs"] += float(s["scheduled_hours"])

    for _, entry in sorted(by_emp.items()):
        row_cells = [entry["code"], entry["name"], entry["type"]]
        for d in week_dates:
            row_cells.append("\n".join(entry["days"].get(d, ["Off"])))
        row_cells.append(round(entry["hrs"], 2))
        ws_grid.append(row_cells)
    for row in ws_grid.iter_rows(min_row=2):
        for cell in row:
            cell.border = THIN_BORDER
            cell.alignment = Alignment(vertical="center", wrap_text=True)
    _auto_fit(ws_grid)

    # Sheet 3: Coverage Summary
    ws_cov = wb.create_sheet("Coverage Summary")
    ws_cov.append(["Metric", "Value"])
    _style_header_row(ws_cov, 1)
    assigned_cnt = sum(1 for s in shifts if s["status"] in ("Assigned", "Replaced"))
    unfilled_cnt = sum(1 for s in shifts if s["status"] in ("Unfilled", "Needs Replacement"))
    total_hrs = round(sum(float(s["scheduled_hours"]) for s in shifts if s["status"] in ("Assigned", "Replaced")), 2)
    for k, v in [
        ("Branch", branch["name"]),
        ("Week Starting", wk_str),
        ("Schedule Status", sched["status"] if sched else "No Schedule"),
        ("Version", sched["version"] if sched else 0),
        ("Total Required Slots", len(shifts)),
        ("Filled Slots", assigned_cnt),
        ("Unfilled / Needs Replacement", unfilled_cnt),
        ("Total Scheduled Hours", total_hrs),
    ]:
        ws_cov.append([k, v])
    _auto_fit(ws_cov)

    wb.save(target)
    return target


def export_working_hours_excel(
    period_start: str | date,
    period_end: str | date,
    branch_id: int | None = None,
    output_path: Path | str | None = None,
    db_path: Path | str | None = None,
) -> Path:
    """Export Working Hours & Overtime Review report to Excel."""
    p_start = parse_iso_date(period_start).isoformat()
    p_end = parse_iso_date(period_end).isoformat()
    rows = calculate_working_hours(p_start, p_end, branch_id=branch_id, db_path=db_path)

    out_dir = PROJECT_ROOT / "data" / "exports"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = Path(output_path) if output_path else out_dir / f"working_hours_{p_start}_to_{p_end}.xlsx"

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Working Hours Report"
    ws.append([
        "Employee", "Employee ID", "Branch", "Employment Type", "Target Hours", "Max Hours",
        "Scheduled Hours", "Actual Hours", "Additional Hours", "Potential Overtime",
        "Approved Overtime", "OT Status", "Review Flag",
    ])
    _style_header_row(ws, 1)
    for r in rows:
        ws.append([
            r["full_name"],
            r["employee_code"],
            r["branch_name"],
            r["employment_type"],
            r["target_hours"],
            r["max_hours"],
            r["scheduled_hours"],
            r["actual_hours"],
            r["additional_hours"],
            r["potential_overtime_hours"],
            r["approved_overtime_hours"],
            r["overtime_status"],
            "Review Required" if r["review_required"] else "OK",
        ])
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.border = THIN_BORDER
    _auto_fit(ws)

    # Part-Time Tracking Sheet
    ws_pt = wb.create_sheet("Part-Time Hours")
    ws_pt.append(["Employee", "Employee ID", "Branch", "Agreed Hours", "Scheduled Hours", "Actual Hours", "Remaining Target", "Additional Hours"])
    _style_header_row(ws_pt, 1)
    for r in rows:
        if r["employment_type"] == "Part-time":
            ws_pt.append([
                r["full_name"],
                r["employee_code"],
                r["branch_name"],
                r["target_hours"],
                r["scheduled_hours"],
                r["actual_hours"],
                r["remaining_target_hours"],
                r["additional_hours"],
            ])
    _auto_fit(ws_pt)

    wb.save(target)
    return target


def _pdf_safe(text: Any) -> str:
    return str(text or "").encode("latin-1", "replace").decode("latin-1")


def export_schedule_pdf(
    branch_id: int,
    week_start_date: str | date,
    output_path: Path | str | None = None,
    db_path: Path | str | None = None,
) -> Path:
    """Generate a clean landscape PDF weekly schedule report."""
    wk_start = parse_iso_date(week_start_date)
    wk_str = wk_start.isoformat()
    branch = get_branch(branch_id, db_path=db_path)
    if branch is None:
        raise ValueError(f"Branch ID {branch_id} not found.")
    sched = get_active_schedule(branch_id, wk_str, db_path=db_path)
    shifts = get_schedule_shifts(sched["id"], db_path=db_path) if sched else []
    biz_name = get_setting("business_name", "Rasa Nusantara Kitchen", db_path=db_path)

    out_dir = PROJECT_ROOT / "data" / "exports"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = Path(output_path) if output_path else out_dir / f"schedule_{branch['branch_code']}_{wk_str}.pdf"

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 8, _pdf_safe(f"SHIFTWISE Weekly Roster - {biz_name}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    status_lbl = sched["status"] if sched else "No Schedule"
    pdf.cell(
        0,
        6,
        _pdf_safe(f"Branch: {branch['name']} ({branch['branch_code']})   |   Week: {wk_str}   |   Status: {status_lbl}"),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(3)

    col_widths = [24, 48, 28, 30, 38, 36, 20, 20, 18, 16]
    headers = ["Date", "Employee", "ID", "Shift", "Position", "Status", "Start", "End", "Hrs", "Repl"]
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_fill_color(30, 58, 138)
    pdf.set_text_color(255, 255, 255)
    for w, h in zip(col_widths, headers):
        pdf.cell(w, 7, h, border=1, fill=True, align="C")
    pdf.ln()

    pdf.set_font("Helvetica", "", 8)
    pdf.set_text_color(15, 23, 42)
    for s in shifts:
        vals = [
            s["shift_date"],
            (s["employee_name"] or "[UNFILLED]")[:26],
            s["employee_code"] or "-",
            s["shift_name"][:16],
            s["position_name"][:20],
            s["status"][:18],
            s["start_time"],
            s["end_time"],
            f"{float(s['scheduled_hours']):.1f}",
            "Yes" if s["is_replacement"] else "No",
        ]
        for w, v in zip(col_widths, vals):
            pdf.cell(w, 6, _pdf_safe(v), border=1)
        pdf.ln()

    pdf.output(str(target))
    return target


def export_working_hours_pdf(
    period_start: str | date,
    period_end: str | date,
    branch_id: int | None = None,
    output_path: Path | str | None = None,
    db_path: Path | str | None = None,
) -> Path:
    """Generate a clean landscape PDF Working Hours & Overtime summary."""
    p_start = parse_iso_date(period_start).isoformat()
    p_end = parse_iso_date(period_end).isoformat()
    rows = calculate_working_hours(p_start, p_end, branch_id=branch_id, db_path=db_path)
    biz_name = get_setting("business_name", "Rasa Nusantara Kitchen", db_path=db_path)

    out_dir = PROJECT_ROOT / "data" / "exports"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = Path(output_path) if output_path else out_dir / f"working_hours_{p_start}_to_{p_end}.pdf"

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 8, _pdf_safe(f"SHIFTWISE Working Hours & Overtime Report - {biz_name}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, _pdf_safe(f"Period: {p_start} to {p_end}   |   Currency: RM"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    col_widths = [20, 48, 36, 24, 22, 22, 22, 22, 22, 22, 20]
    headers = ["ID", "Employee", "Branch", "Type", "Target", "Sched", "Actual", "Addl", "Pot OT", "Appr OT", "Status"]
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_fill_color(30, 58, 138)
    pdf.set_text_color(255, 255, 255)
    for w, h in zip(col_widths, headers):
        pdf.cell(w, 7, h, border=1, fill=True, align="C")
    pdf.ln()

    pdf.set_font("Helvetica", "", 8)
    pdf.set_text_color(15, 23, 42)
    for r in rows:
        vals = [
            r["employee_code"],
            r["full_name"][:25],
            r["branch_name"][:19],
            r["employment_type"][:12],
            f"{r['target_hours']:.1f}",
            f"{r['scheduled_hours']:.1f}",
            f"{r['actual_hours']:.1f}",
            f"{r['additional_hours']:.1f}",
            f"{r['potential_overtime_hours']:.1f}",
            f"{r['approved_overtime_hours']:.1f}",
            r["overtime_status"][:12],
        ]
        for w, v in zip(col_widths, vals):
            pdf.cell(w, 6, _pdf_safe(v), border=1)
        pdf.ln()

    pdf.output(str(target))
    return target


def get_dashboard_metrics(
    branch_id: int | None = None,
    week_start_date: str | date | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Compute all KPIs and chart datasets for the Operations Dashboard."""
    wk_start = parse_iso_date(week_start_date) if week_start_date else date.today() - timedelta(days=date.today().weekday())
    wk_str = wk_start.isoformat()
    wk_end_str = (wk_start + timedelta(days=6)).isoformat()

    with get_connection(db_path) as conn:
        emp_clause = "AND assigned_branch_id = ?" if branch_id is not None else ""
        emp_params: list[Any] = [branch_id] if branch_id is not None else []
        total_active = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM employees WHERE is_active = 1 {emp_clause}",
            emp_params,
        ).fetchone()["cnt"]

        shift_clause = "AND ss.branch_id = ?" if branch_id is not None else ""
        shift_params: list[Any] = [wk_str, wk_end_str] + ([branch_id] if branch_id is not None else [])
        shifts = conn.execute(
            f"""
            SELECT ss.*, b.name AS branch_name, e.employment_type, e.full_name AS employee_name
            FROM scheduled_shifts ss
            JOIN schedules s ON s.id = ss.schedule_id
            JOIN branches b ON b.id = ss.branch_id
            LEFT JOIN employees e ON e.id = ss.employee_id
            WHERE s.status != 'Archived'
              AND ss.shift_date BETWEEN ? AND ?
              {shift_clause}
            """,
            shift_params,
        ).fetchall()

        leave_clause = "AND e.assigned_branch_id = ?" if branch_id is not None else ""
        leave_params_app: list[Any] = [wk_str, wk_end_str] + ([branch_id] if branch_id is not None else [])
        on_leave_count = conn.execute(
            f"""
            SELECT COUNT(DISTINCT lr.employee_id) AS cnt
            FROM leave_requests lr
            JOIN employees e ON e.id = lr.employee_id
            WHERE lr.status = 'Approved'
              AND lr.end_date >= ? AND lr.start_date <= ?
              {leave_clause}
            """,
            leave_params_app,
        ).fetchone()["cnt"]

        pend_params: list[Any] = [branch_id] if branch_id is not None else []
        pending_leaves = conn.execute(
            f"""
            SELECT COUNT(*) AS cnt
            FROM leave_requests lr
            JOIN employees e ON e.id = lr.employee_id
            WHERE lr.status = 'Pending' {leave_clause}
            """,
            pend_params,
        ).fetchone()["cnt"]

    scheduled_emps = {s["employee_id"] for s in shifts if s["employee_id"] and s["status"] in ("Assigned", "Replaced")}
    total_sched_hours = round(sum(float(s["scheduled_hours"]) for s in shifts if s["status"] in ("Assigned", "Replaced")), 2)
    needs_replacement_cnt = sum(1 for s in shifts if s["status"] == "Needs Replacement")
    unfilled_cnt = sum(1 for s in shifts if s["status"] == "Unfilled")

    hours_rows = calculate_working_hours(wk_str, wk_end_str, branch_id=branch_id, db_path=db_path)
    approaching_limit = [r for r in hours_rows if r["limit_warning"]]
    pt_below_target = [
        r for r in hours_rows
        if r["employment_type"] == "Part-time" and r["is_active"] and r["scheduled_hours"] < r["target_hours"] - 0.5
    ]
    total_potential_ot = round(sum(r["potential_overtime_hours"] for r in hours_rows), 2)
    pending_risks = get_pending_leave_risks(branch_id=branch_id, week_start_date=wk_str, db_path=db_path)

    # Chart aggregations
    hours_by_branch: dict[str, float] = defaultdict(float)
    hours_by_type: dict[str, float] = defaultdict(float)
    daily_coverage: dict[str, dict[str, int]] = {}
    for i in range(7):
        d = (wk_start + timedelta(days=i)).isoformat()
        daily_coverage[d] = {"date": d, "required": 0, "filled": 0, "open": 0}

    for s in shifts:
        d = s["shift_date"]
        if d in daily_coverage:
            daily_coverage[d]["required"] += 1
            if s["status"] in ("Assigned", "Replaced"):
                daily_coverage[d]["filled"] += 1
            elif s["status"] in ("Unfilled", "Needs Replacement"):
                daily_coverage[d]["open"] += 1
        if s["status"] in ("Assigned", "Replaced"):
            hours_by_branch[s["branch_name"]] += float(s["scheduled_hours"])
            if s["employment_type"]:
                hours_by_type[s["employment_type"]] += float(s["scheduled_hours"])

    # Branch required vs assigned summary
    branch_coverage: dict[str, dict[str, int]] = defaultdict(lambda: {"required": 0, "assigned": 0})
    for s in shifts:
        branch_coverage[s["branch_name"]]["required"] += 1
        if s["status"] in ("Assigned", "Replaced"):
            branch_coverage[s["branch_name"]]["assigned"] += 1

    ot_by_employee = [
        {
            "employee": r["full_name"],
            "potential_overtime": r["potential_overtime_hours"],
            "additional_hours": r["additional_hours"],
        }
        for r in hours_rows
        if r["potential_overtime_hours"] > 0 or r["additional_hours"] > 0
    ]

    return {
        "week_start": wk_str,
        "week_end": wk_end_str,
        "kpis": {
            "total_active_employees": total_active,
            "employees_scheduled_this_week": len(scheduled_emps),
            "total_scheduled_hours": total_sched_hours,
            "shifts_requiring_staff": unfilled_cnt + needs_replacement_cnt,
            "understaffed_shifts": unfilled_cnt,
            "emergency_replacements": needs_replacement_cnt,
            "employees_on_leave": on_leave_count,
            "pending_leave_requests": pending_leaves,
            "pending_leave_risks": len(pending_risks),
            "approaching_limit_count": len(approaching_limit),
            "pt_below_target_count": len(pt_below_target),
            "total_potential_ot_hours": total_potential_ot,
        },
        "alerts": {
            "approaching_limit": approaching_limit,
            "pt_below_target": pt_below_target,
            "pending_leave_risks": pending_risks,
        },
        "charts": {
            "hours_by_branch": [{"branch": k, "hours": round(v, 2)} for k, v in hours_by_branch.items()],
            "hours_by_type": [{"employment_type": k, "hours": round(v, 2)} for k, v in hours_by_type.items()],
            "daily_coverage": list(daily_coverage.values()),
            "branch_coverage": [
                {"branch": k, "required": v["required"], "assigned": v["assigned"]}
                for k, v in branch_coverage.items()
            ],
            "ot_by_employee": ot_by_employee,
        },
    }
