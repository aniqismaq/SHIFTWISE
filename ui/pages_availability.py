"""Employee Availability Management page for SHIFTWISE."""

from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from modules.availability import (
    VALID_SHIFT_PERIODS,
    VALID_STATUSES,
    WEEKDAY_NAMES,
    get_availability_matrix,
    get_employee_availability,
    import_availability_from_excel,
    set_date_availability,
    set_weekly_availability,
)
from modules.branches import list_branches
from modules.employees import VALID_EMPLOYMENT_TYPES, list_employees
from ui.styles import AVAIL_COLORS, availability_legend_html, page_banner


def _monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def render() -> None:
    page_banner(
        "Employee Availability",
        "Manage recurring weekly & date-specific availability. Missing or 'Not Specified' days are never auto-scheduled.",
    )

    branches = list_branches(active_only=True)
    branch_opts = {"All Branches": None} | {b["name"]: b["id"] for b in branches}

    tab_cal, tab_edit, tab_date, tab_import = st.tabs([
        "Weekly Availability Calendar",
        "Edit Recurring Availability",
        "Specific Date Override",
        "Excel Import",
    ])

    with tab_cal:
        c1, c2, c3 = st.columns([2, 1.5, 1.5])
        with c1:
            br_lbl = st.selectbox("Branch", list(branch_opts.keys()), key="avail_br")
            br_id = branch_opts[br_lbl]
        with c2:
            et_lbl = st.selectbox("Employment Type", ["All", *VALID_EMPLOYMENT_TYPES], key="avail_et")
        with c3:
            wk_pick = st.date_input("Week Containing Date", value=date.today(), key="avail_wk")
            wk_start = _monday_of(wk_pick)

        st.markdown(availability_legend_html(), unsafe_allow_html=True)
        matrix = get_availability_matrix(
            branch_id=br_id,
            week_start_date=wk_start,
            employment_type=None if et_lbl == "All" else et_lbl,
        )

        if not matrix:
            st.info("No active employees match the selected filters.")
        else:
            day_headers = "".join(
                f"<th>{d[:3]}<br><span style='font-weight:400;font-size:0.75rem;'>{(wk_start + timedelta(days=i)).strftime('%d %b')}</span></th>"
                for i, d in enumerate(WEEKDAY_NAMES)
            )
            rows_html = []
            for row in matrix:
                cells = [
                    f"<td><strong>{html.escape(row['full_name'])}</strong><br>"
                    f"<span style='color:#64748B;font-size:0.74rem;'>{html.escape(row['employee_code'])} · {html.escape(row['employment_type'])} · {html.escape(row['position_name'])}</span></td>"
                ]
                for d_name in WEEKDAY_NAMES:
                    cell = row["days"][d_name]
                    bg, fg = AVAIL_COLORS.get(cell["status"], ("#F1F5F9", "#64748B"))
                    ovr = " *" if cell.get("is_override") else ""
                    cells.append(
                        f"<td><span class='sw-cell-pill' style='background:{bg};color:{fg};font-weight:600;'>"
                        f"{html.escape(cell['label'])}{ovr}</span></td>"
                    )
                rows_html.append("<tr>" + "".join(cells) + "</tr>")

            table_html = (
                "<table class='sw-grid'>"
                f"<thead><tr><th>Employee</th>{day_headers}</tr></thead>"
                f"<tbody>{''.join(rows_html)}</tbody></table>"
                "<p style='font-size:0.76rem;color:#64748B;margin-top:6px;'>* Indicates a date-specific availability override for that week.</p>"
            )
            st.markdown(table_html, unsafe_allow_html=True)

    with tab_edit:
        emps = list_employees(active_only=True)
        if not emps:
            st.info("No active employees available.")
        else:
            emp_map = {f"{e['employee_code']} - {e['full_name']} ({e['branch_name']} / {e['employment_type']})": e["id"] for e in emps}
            sel_emp = st.selectbox("Select Employee", list(emp_map.keys()), key="avail_edit_emp")
            emp_id = emp_map[sel_emp]

            existing_rules = get_employee_availability(emp_id)
            if existing_rules:
                st.caption("Current Availability Rules:")
                disp = [
                    {
                        "Scope": r["specific_date"] if r["specific_date"] else WEEKDAY_NAMES[r["day_of_week"]],
                        "Status": r["status"],
                        "Shift Period": r["shift_period"],
                        "From": r["available_from"] or "-",
                        "Until": r["available_until"] or "-",
                        "Notes": r["notes"] or "",
                    }
                    for r in existing_rules
                ]
                st.dataframe(pd.DataFrame(disp), use_container_width=True, hide_index=True)

            with st.form("edit_weekly_avail_form"):
                st.subheader("Update Recurring Weekday Availability")
                c1, c2, c3 = st.columns(3)
                with c1:
                    days_sel = st.multiselect("Weekdays", WEEKDAY_NAMES, default=["Monday"])
                with c2:
                    status_sel = st.selectbox("Availability Status", list(VALID_STATUSES))
                    period_sel = st.selectbox("Shift Period", list(VALID_SHIFT_PERIODS))
                with c3:
                    use_custom_time = st.checkbox("Specify exact time window (HH:MM)")
                    t_from = st.text_input("Available From", value="08:00")
                    t_until = st.text_input("Available Until", value="18:00")
                notes = st.text_input("Notes (Optional)")
                if st.form_submit_button("Save Weekday Availability", type="primary"):
                    all_conflicts = []
                    try:
                        for d_name in days_sel:
                            res = set_weekly_availability(
                                employee_id=emp_id,
                                day_of_week=WEEKDAY_NAMES.index(d_name),
                                shift_period=period_sel,
                                status=status_sel,
                                available_from=t_from if use_custom_time else None,
                                available_until=t_until if use_custom_time else None,
                                notes=notes,
                            )
                            all_conflicts.extend(res["conflicts"])
                        st.success(f"Updated availability for {len(days_sel)} day(s).")
                        if all_conflicts:
                            st.warning(
                                "Published Schedule Conflict Flagged! Existing published/approved shifts were NOT silently altered:"
                            )
                            st.dataframe(pd.DataFrame(all_conflicts), use_container_width=True, hide_index=True)
                    except ValueError as exc:
                        st.error(str(exc))

    with tab_date:
        emps = list_employees(active_only=True)
        if emps:
            emp_map = {f"{e['employee_code']} - {e['full_name']}": e["id"] for e in emps}
            with st.form("date_override_form"):
                c1, c2 = st.columns(2)
                with c1:
                    sel_emp_d = st.selectbox("Employee", list(emp_map.keys()))
                    spec_dt = st.date_input("Specific Date", value=date.today())
                    d_status = st.selectbox("Status", ["Unavailable", "Available", "Preferred", "Not Specified"])
                with c2:
                    d_period = st.selectbox("Shift Period", list(VALID_SHIFT_PERIODS))
                    use_t = st.checkbox("Custom Time Window")
                    d_from = st.text_input("From (HH:MM)", value="14:00")
                    d_until = st.text_input("Until (HH:MM)", value="22:00")
                d_notes = st.text_input("Reason / Notes")
                if st.form_submit_button("Save Date Override", type="primary"):
                    try:
                        res = set_date_availability(
                            employee_id=emp_map[sel_emp_d],
                            specific_date=spec_dt,
                            shift_period=d_period,
                            status=d_status,
                            available_from=d_from if use_t else None,
                            available_until=d_until if use_t else None,
                            notes=d_notes,
                        )
                        st.success(f"Saved date-specific availability for {spec_dt.isoformat()}.")
                        if res["conflicts"]:
                            st.warning("Conflict detected against existing Approved/Published shifts (schedule preserved):")
                            st.dataframe(pd.DataFrame(res["conflicts"]), use_container_width=True, hide_index=True)
                    except ValueError as exc:
                        st.error(str(exc))

    with tab_import:
        st.markdown("Upload `availability_import.xlsx` to batch-update employee availability.")
        up_file = st.file_uploader("Upload Availability Excel (.xlsx)", type=["xlsx"], key="avail_excel_upload")
        if up_file is not None and st.button("Validate & Import Availability", type="primary"):
            res = import_availability_from_excel(up_file)
            if res["imported_count"] > 0:
                st.success(f"Imported **{res['imported_count']}** availability rule(s).")
            if res["conflicts"]:
                st.warning("Published schedule conflicts detected (schedules were NOT auto-modified):")
                st.dataframe(pd.DataFrame(res["conflicts"]), use_container_width=True, hide_index=True)
            if res["errors"]:
                st.error(f"Found **{len(res['errors'])}** validation error(s):")
                st.dataframe(pd.DataFrame(res["errors"]), use_container_width=True, hide_index=True)
