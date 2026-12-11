"""Weekly Staff Roster (visual calendar grid & daily view) for SHIFTWISE."""

from __future__ import annotations

import html
from collections import defaultdict
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from modules.branches import list_branches, list_positions
from modules.employees import VALID_EMPLOYMENT_TYPES, list_employees
from modules.leave_management import list_leave_requests
from modules.scheduling import get_active_schedule, get_schedule_shifts, list_schedule_changes
from ui.styles import SHIFT_COLORS, page_banner, shift_legend_html


def _monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _pill_style(shift: dict) -> tuple[str, str, str]:
    if shift["status"] in ("Unfilled", "Needs Replacement"):
        return SHIFT_COLORS["Needs Replacement"]
    if shift["is_replacement"]:
        return SHIFT_COLORS["Replacement"]
    return SHIFT_COLORS.get(shift["shift_category"], SHIFT_COLORS["Morning"])


def render() -> None:
    page_banner(
        "Weekly Staff Roster",
        "Visual shift grid across Monday–Sunday with filters, daily view, leave indicators, and shift details.",
    )

    branches = list_branches(active_only=True)
    positions = list_positions()
    br_map = {f"{b['name']} ({b['branch_code']})": b["id"] for b in branches}

    c1, c2, c3, c4, c5 = st.columns([2, 1.3, 1.4, 1.3, 1.2])
    with c1:
        br_lbl = st.selectbox("Branch", list(br_map.keys()), key="roster_br")
        branch_id = br_map[br_lbl]
    with c2:
        wk_pick = st.date_input("Week", value=date.today(), key="roster_wk")
        wk_start = _monday_of(wk_pick)
    with c3:
        emp_list = list_employees(branch_id=branch_id, active_only=True)
        emp_opts = {"All Employees": None} | {f"{e['employee_code']} - {e['full_name']}": e["id"] for e in emp_list}
        emp_lbl = st.selectbox("Employee", list(emp_opts.keys()), key="roster_emp")
        emp_filter = emp_opts[emp_lbl]
    with c4:
        et_filter = st.selectbox("Employment Type", ["All", *VALID_EMPLOYMENT_TYPES], key="roster_et")
    with c5:
        pos_opts = {"All Positions": None} | {p["name"]: p["id"] for p in positions}
        pos_lbl = st.selectbox("Position", list(pos_opts.keys()), key="roster_pos")
        pos_filter = pos_opts[pos_lbl]

    sched = get_active_schedule(branch_id, wk_start)
    if not sched:
        st.warning(f"No schedule found for **{br_lbl}** starting **{wk_start.isoformat()}**. Generate one in **Generate Schedule**.")
        return

    st.caption(
        f"Roster: **{sched['branch_name']}** · Week **{wk_start.isoformat()}** to **{(wk_start + timedelta(days=6)).isoformat()}** "
        f"· Status: **{sched['status']}** (v{sched['version']})"
    )
    st.markdown(shift_legend_html(), unsafe_allow_html=True)

    shifts = get_schedule_shifts(
        sched["id"],
        employee_id=emp_filter,
        employment_type=None if et_filter == "All" else et_filter,
        position_id=pos_filter,
    )

    view_mode = st.radio("View Mode", ["Weekly Grid View", "Daily View"], horizontal=True, key="roster_view_mode")
    week_dates = [(wk_start + timedelta(days=i)).isoformat() for i in range(7)]

    # Load approved leaves for this week to mark Leave days on the grid
    approved_leaves = list_leave_requests(branch_id=branch_id, status="Approved")
    leave_dates_by_emp: dict[int, set[str]] = defaultdict(set)
    for lv in approved_leaves:
        for d_str in week_dates:
            if lv["start_date"] <= d_str <= lv["end_date"]:
                leave_dates_by_emp[lv["employee_id"]].add(d_str)

    if view_mode == "Weekly Grid View":
        # Group shifts by employee (plus a row for Open / Unfilled Shifts)
        shifts_by_emp: dict[int, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
        open_by_day: dict[str, list[dict]] = defaultdict(list)

        for s in shifts:
            if s["employee_id"]:
                shifts_by_emp[s["employee_id"]][s["shift_date"]].append(s)
            else:
                open_by_day[s["shift_date"]].append(s)

        # Determine which employees to show
        visible_emps = emp_list
        if emp_filter is not None:
            visible_emps = [e for e in visible_emps if e["id"] == emp_filter]
        if et_filter != "All":
            visible_emps = [e for e in visible_emps if e["employment_type"] == et_filter]
        if pos_filter is not None:
            visible_emps = [e for e in visible_emps if pos_filter in e["skill_position_ids"]]

        day_headers = "".join(
            f"<th>{(wk_start + timedelta(days=i)).strftime('%a')}<br><span style='font-weight:400;font-size:0.74rem;'>{(wk_start + timedelta(days=i)).strftime('%d %b')}</span></th>"
            for i in range(7)
        )
        rows_html: list[str] = []

        # Open/Unfilled row on top if any exist
        if any(open_by_day.values()):
            cells = ["<td style='background:#FEF2F2;'><strong>[UNASSIGNED / NEEDS REPL.]</strong><br><span style='font-size:0.74rem;color:#991B1B;'>Action required</span></td>"]
            for d_str in week_dates:
                day_open = open_by_day.get(d_str, [])
                if not day_open:
                    cells.append("<td style='background:#FAFAFA;color:#94A3B8;'>-</td>")
                else:
                    pills = []
                    for s in day_open:
                        bg, fg, bd = SHIFT_COLORS["Needs Replacement"]
                        lbl = "Needs Repl." if s["status"] == "Needs Replacement" else "Unfilled"
                        pills.append(
                            f"<span class='sw-cell-pill' style='background:{bg};color:{fg};border:1px solid {bd};'>"
                            f"<strong>{html.escape(lbl)}</strong><br>{html.escape(s['shift_name'])} · {html.escape(s['position_name'])}</span>"
                        )
                    cells.append("<td>" + "".join(pills) + "</td>")
            cells.append("<td style='color:#991B1B;font-weight:700;'>Open</td>")
            rows_html.append("<tr>" + "".join(cells) + "</tr>")

        for e in visible_emps:
            emp_id = e["id"]
            total_hrs = round(
                sum(float(sh["scheduled_hours"]) for d_s in week_dates for sh in shifts_by_emp[emp_id].get(d_s, [])),
                1,
            )
            cells = [
                f"<td><strong>{html.escape(e['full_name'])}</strong><br>"
                f"<span style='color:#64748B;font-size:0.74rem;'>{html.escape(e['employee_code'])} · {html.escape(e['employment_type'])} · {html.escape(e['position_name'])}</span></td>"
            ]
            for d_str in week_dates:
                day_shifts = shifts_by_emp[emp_id].get(d_str, [])
                if day_shifts:
                    pills = []
                    for s in day_shifts:
                        bg, fg, bd = _pill_style(s)
                        repl_tag = " [REPL]" if s["is_replacement"] else ""
                        pills.append(
                            f"<span class='sw-cell-pill' style='background:{bg};color:{fg};border:1px solid {bd};'>"
                            f"<strong>{html.escape(s['shift_name'])}{repl_tag}</strong><br>"
                            f"{html.escape(s['start_time'])}-{html.escape(s['end_time'])} · {html.escape(s['position_name'])}</span>"
                        )
                    cells.append("<td>" + "".join(pills) + "</td>")
                elif d_str in leave_dates_by_emp.get(emp_id, set()):
                    bg, fg, bd = SHIFT_COLORS["Leave"]
                    cells.append(
                        f"<td><span class='sw-cell-pill' style='background:{bg};color:{fg};border:1px solid {bd};font-weight:600;'>Leave</span></td>"
                    )
                else:
                    bg, fg, bd = SHIFT_COLORS["Off"]
                    cells.append(
                        f"<td><span class='sw-cell-pill' style='background:{bg};color:{fg};border:1px solid {bd};'>Off</span></td>"
                    )
            cells.append(f"<td style='font-weight:700;text-align:right;'>{total_hrs:.1f}h</td>")
            rows_html.append("<tr>" + "".join(cells) + "</tr>")

        st.markdown(
            f"<table class='sw-grid'><thead><tr><th>Employee</th>{day_headers}<th>Hours</th></tr></thead>"
            f"<tbody>{''.join(rows_html)}</tbody></table>",
            unsafe_allow_html=True,
        )
    else:
        day_pick = st.selectbox(
            "Select Day",
            week_dates,
            format_func=lambda d: f"{date.fromisoformat(d).strftime('%A, %d %b %Y')}",
            key="roster_day_pick",
        )
        day_shifts = [s for s in shifts if s["shift_date"] == day_pick]
        if day_shifts:
            df_d = pd.DataFrame([
                {
                    "Shift ID": s["id"],
                    "Shift": s["shift_name"],
                    "Time": f"{s['start_time']} - {s['end_time']}",
                    "Position": s["position_name"],
                    "Employee": s["employee_name"] or "[UNASSIGNED]",
                    "Type": s["employment_type"] or "-",
                    "Hours": s["scheduled_hours"],
                    "Status": s["status"],
                    "Notes": s["notes"],
                }
                for s in day_shifts
            ])
            st.dataframe(df_d, use_container_width=True, hide_index=True)
        else:
            st.info("No shifts match the selected day and filters.")

    # Shift Detail Inspector
    st.markdown("---")
    st.subheader("Shift Detail Inspector")
    if shifts:
        shift_pick_map = {
            f"#{s['id']} | {s['shift_date']} | {s['shift_name']} ({s['position_name']}) → {s['employee_name'] or s['status']}": s
            for s in shifts
        }
        sel_key = st.selectbox("Select any shift to view full details & audit trail", list(shift_pick_map.keys()), key="roster_detail_pick")
        s_obj = shift_pick_map[sel_key]
        d1, d2, d3, d4 = st.columns(4)
        d1.metric("Assigned Staff", s_obj["employee_name"] or "Unassigned")
        d2.metric("Position", s_obj["position_name"])
        d3.metric("Time Window", f"{s_obj['start_time']} – {s_obj['end_time']}")
        d4.metric("Status", s_obj["status"])
        if s_obj["original_employee_name"] and s_obj["is_replacement"]:
            st.info(f"Originally assigned to **{s_obj['original_employee_name']}** before replacement.")
        if s_obj["notes"]:
            st.caption(f"Notes: {s_obj['notes']}")

        changes = [c for c in list_schedule_changes(schedule_id=sched["id"]) if c["scheduled_shift_id"] == s_obj["id"]]
        if changes:
            st.dataframe(
                pd.DataFrame(changes)[["changed_at", "change_type", "previous_employee_name", "new_employee_name", "reason", "changed_by"]],
                use_container_width=True,
                hide_index=True,
            )
