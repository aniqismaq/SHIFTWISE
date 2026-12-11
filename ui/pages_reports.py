"""Excel & PDF Reports and Import Templates page for SHIFTWISE."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import streamlit as st

from database.db import PROJECT_ROOT
from modules.branches import list_branches
from modules.reporting import (
    export_schedule_excel,
    export_schedule_pdf,
    export_working_hours_excel,
    export_working_hours_pdf,
    generate_import_templates,
)
from ui.styles import page_banner


def _monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def render() -> None:
    page_banner(
        "Reports & Excel Templates",
        "Export weekly schedules and working-hour reports to styled Excel (.xlsx) or PDF, and download import templates.",
    )

    branches = list_branches(active_only=True)
    br_map = {f"{b['name']} ({b['branch_code']})": b["id"] for b in branches}

    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Weekly Schedule Export")
        if branches:
            sel_br = st.selectbox("Select Branch", list(br_map.keys()), key="rep_sched_br")
            wk_dt = _monday_of(st.date_input("Week Containing", value=date.today(), key="rep_sched_wk"))
            st.caption(f"Week starting: **{wk_dt.isoformat()}**")
            if st.button("Generate Schedule Excel & PDF", type="primary"):
                xl_path = export_schedule_excel(br_map[sel_br], wk_dt)
                pdf_path = export_schedule_pdf(br_map[sel_br], wk_dt)
                st.session_state["rep_sched_xl"] = str(xl_path)
                st.session_state["rep_sched_pdf"] = str(pdf_path)
                st.success(f"Generated {xl_path.name} and {pdf_path.name}")

            if st.session_state.get("rep_sched_xl") and Path(st.session_state["rep_sched_xl"]).exists():
                p_xl = Path(st.session_state["rep_sched_xl"])
                st.download_button(
                    "Download Schedule Excel (.xlsx)",
                    data=p_xl.read_bytes(),
                    file_name=p_xl.name,
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            if st.session_state.get("rep_sched_pdf") and Path(st.session_state["rep_sched_pdf"]).exists():
                p_pdf = Path(st.session_state["rep_sched_pdf"])
                st.download_button(
                    "Download Schedule PDF (.pdf)",
                    data=p_pdf.read_bytes(),
                    file_name=p_pdf.name,
                    mime="application/pdf",
                )

    with col2:
        st.subheader("Working Hours & Overtime Report")
        br_all = {"All Branches": None} | br_map
        sel_hr_br = st.selectbox("Branch Scope", list(br_all.keys()), key="rep_hr_br")
        c_d1, c_d2 = st.columns(2)
        p_start = c_d1.date_input("Period Start", value=_monday_of(date.today()), key="rep_p_start")
        p_end = c_d2.date_input("Period End", value=_monday_of(date.today()) + timedelta(days=6), key="rep_p_end")

        if st.button("Generate Working Hours Excel & PDF", type="primary"):
            try:
                xl_hr = export_working_hours_excel(p_start, p_end, branch_id=br_all[sel_hr_br])
                pdf_hr = export_working_hours_pdf(p_start, p_end, branch_id=br_all[sel_hr_br])
                st.session_state["rep_hr_xl"] = str(xl_hr)
                st.session_state["rep_hr_pdf"] = str(pdf_hr)
                st.success(f"Generated {xl_hr.name} and {pdf_hr.name}")
            except ValueError as exc:
                st.error(str(exc))

        if st.session_state.get("rep_hr_xl") and Path(st.session_state["rep_hr_xl"]).exists():
            p_xl2 = Path(st.session_state["rep_hr_xl"])
            st.download_button(
                "Download Working Hours Excel (.xlsx)",
                data=p_xl2.read_bytes(),
                file_name=p_xl2.name,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        if st.session_state.get("rep_hr_pdf") and Path(st.session_state["rep_hr_pdf"]).exists():
            p_pdf2 = Path(st.session_state["rep_hr_pdf"])
            st.download_button(
                "Download Working Hours PDF (.pdf)",
                data=p_pdf2.read_bytes(),
                file_name=p_pdf2.name,
                mime="application/pdf",
            )

    st.markdown("---")
    st.subheader("Download Excel Import Templates")
    tpl_dir = PROJECT_ROOT / "templates"
    if not (tpl_dir / "employee_import.xlsx").exists():
        generate_import_templates(tpl_dir)

    t1, t2, t3 = st.columns(3)
    for col, fname, label in [
        (t1, "employee_import.xlsx", "Employee Import Template"),
        (t2, "availability_import.xlsx", "Availability Import Template"),
        (t3, "attendance_import.xlsx", "Attendance Import Template"),
    ]:
        fpath = tpl_dir / fname
        if fpath.exists():
            col.download_button(
                label,
                data=fpath.read_bytes(),
                file_name=fname,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )
