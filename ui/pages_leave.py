"""Leave & Unavailability Registration page for SHIFTWISE."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from database.db import PROJECT_ROOT
from modules.branches import list_branches
from modules.employees import list_employees
from modules.leave_management import (
    VALID_LEAVE_TYPES,
    find_shifts_affected_by_leave,
    get_pending_leave_risks,
    list_leave_requests,
    review_leave_request,
    submit_leave_request,
)
from ui.styles import page_banner


def render() -> None:
    page_banner(
        "Leave & Unavailability Requests",
        "Register employee leave, assess pending risks on published schedules, approve/reject requests, and trigger replacements.",
    )

    branches = list_branches(active_only=True)
    br_opts = {"All Branches": None} | {b["name"]: b["id"] for b in branches}

    # Pending Leave Risk Alert Banner
    risks = get_pending_leave_risks()
    if risks:
        st.warning(
            f"**{len(risks)} Published/Scheduled Shift(s) at Risk** from pending leave requests. "
            "Pending requests do NOT modify the roster until approved."
        )
        with st.expander("View Shifts Overlapping Pending Leave Requests", expanded=False):
            r_df = pd.DataFrame(risks)[["employee_name", "branch_name", "shift_date", "shift_name", "leave_type", "schedule_status"]]
            r_df.columns = ["Employee", "Branch", "Shift Date", "Shift", "Leave Type", "Schedule Status"]
            st.dataframe(r_df, use_container_width=True, hide_index=True)

    tab_queue, tab_submit = st.tabs(["Leave Requests & Approval Queue", "Submit Leave / Absence Request"])

    with tab_queue:
        c1, c2 = st.columns(2)
        with c1:
            br_lbl = st.selectbox("Filter by Branch", list(br_opts.keys()), key="lv_br")
            br_id = br_opts[br_lbl]
        with c2:
            st_filter = st.selectbox("Filter by Status", ["All", "Pending", "Approved", "Rejected"], key="lv_st")

        reqs = list_leave_requests(branch_id=br_id, status=None if st_filter == "All" else st_filter)
        if not reqs:
            st.info("No leave requests match the current filters.")
        else:
            df = pd.DataFrame([
                {
                    "ID": r["id"],
                    "Employee": f"{r['employee_code']} - {r['employee_name']}",
                    "Branch": r["branch_name"],
                    "Leave Type": r["leave_type"],
                    "Start": r["start_date"],
                    "End": r["end_date"],
                    "Reason": r["reason"],
                    "Status": r["status"],
                    "Submitted": r["submitted_at"],
                    "Reviewed By": r["reviewed_by"] or "-",
                }
                for r in reqs
            ])
            st.dataframe(df, use_container_width=True, hide_index=True)

            pending_reqs = [r for r in reqs if r["status"] == "Pending"]
            if pending_reqs:
                st.markdown("---")
                st.subheader("Approve or Reject Pending Request")
                pick_map = {
                    f"#{r['id']} | {r['employee_name']} ({r['leave_type']}: {r['start_date']} to {r['end_date']})": r
                    for r in pending_reqs
                }
                sel_lbl = st.selectbox("Select Pending Request", list(pick_map.keys()), key="lv_rev_pick")
                sel_lv = pick_map[sel_lbl]

                affected_preview = find_shifts_affected_by_leave(
                    sel_lv["employee_id"], sel_lv["start_date"], sel_lv["end_date"]
                )
                if affected_preview:
                    st.info(
                        f"Approving this leave will affect **{len(affected_preview)}** scheduled shift(s) and flag them as **Needs Replacement**:"
                    )
                    st.dataframe(
                        pd.DataFrame(affected_preview)[["shift_date", "branch_name", "shift_name", "position_name", "start_time", "end_time"]],
                        use_container_width=True,
                        hide_index=True,
                    )
                else:
                    st.caption("No existing scheduled shifts fall within these dates.")

                col_r1, col_r2 = st.columns([2, 1])
                reviewer = col_r1.text_input("Manager Name", value="Daniel Tan", key="lv_reviewer")
                rev_notes = col_r2.text_input("Review Notes", placeholder="Optional", key="lv_rev_notes")

                b1, b2 = st.columns(2)
                if b1.button("Approve Leave Request", type="primary", use_container_width=True):
                    res = review_leave_request(sel_lv["id"], "Approved", reviewed_by=reviewer, review_notes=rev_notes)
                    cnt = len(res["affected_shifts"])
                    st.success(
                        f"Leave #{sel_lv['id']} approved. {cnt} affected shift(s) marked as **Needs Replacement**."
                    )
                    st.rerun()
                if b2.button("Reject Leave Request", use_container_width=True):
                    review_leave_request(sel_lv["id"], "Rejected", reviewed_by=reviewer, review_notes=rev_notes)
                    st.warning(f"Leave #{sel_lv['id']} rejected. Published schedule remains unchanged.")
                    st.rerun()

    with tab_submit:
        emps = list_employees(active_only=True)
        if not emps:
            st.info("No active employees available.")
        else:
            emp_map = {f"{e['employee_code']} - {e['full_name']} ({e['branch_name']})": e["id"] for e in emps}
            with st.form("submit_leave_form"):
                c1, c2 = st.columns(2)
                with c1:
                    sel_e = st.selectbox("Employee *", list(emp_map.keys()))
                    l_type = st.selectbox("Leave Category *", list(VALID_LEAVE_TYPES))
                    sub_by = st.text_input("Submitted By", value="Employee / Manager")
                with c2:
                    d_start = st.date_input("Start Date *", value=date.today())
                    d_end = st.date_input("End Date *", value=date.today())
                    auto_app = st.checkbox("Approve immediately (Manager-recorded absence)")
                reason = st.text_area("Reason (Optional)", placeholder="e.g. Medical certificate / family matter")
                attachment = st.file_uploader("Supporting Attachment (Optional)", type=["pdf", "png", "jpg", "jpeg"])
                if st.form_submit_button("Submit Leave Request", type="primary"):
                    try:
                        att_path = ""
                        if attachment is not None:
                            up_dir = PROJECT_ROOT / "data" / "uploads"
                            up_dir.mkdir(parents=True, exist_ok=True)
                            target_up = up_dir / f"leave_{date.today().isoformat()}_{attachment.name}"
                            target_up.write_bytes(attachment.getvalue())
                            att_path = str(target_up)

                        res = submit_leave_request(
                            employee_id=emp_map[sel_e],
                            leave_type=l_type,
                            start_date=d_start,
                            end_date=d_end,
                            reason=reason,
                            attachment_path=att_path,
                            submitted_by=sub_by,
                            auto_approve=auto_app,
                            reviewed_by=sub_by if auto_app else None,
                        )
                        if auto_app:
                            st.success(
                                f"Leave approved immediately. {len(res['affected_shifts'])} scheduled shift(s) flagged for replacement."
                            )
                        else:
                            st.success("Leave request recorded as **Pending** (published roster unchanged until approved).")
                    except ValueError as exc:
                        st.error(str(exc))
