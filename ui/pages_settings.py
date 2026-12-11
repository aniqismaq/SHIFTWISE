"""Configurable System Settings page for SHIFTWISE."""

from __future__ import annotations

import streamlit as st

from database.db import get_all_settings, update_setting
from database.seed_data import seed_all
from ui.styles import page_banner


def render() -> None:
    page_banner(
        "System Settings",
        "Configure scheduling constraints, rest periods, overtime thresholds, and Malaysian operational defaults.",
    )

    cfg = get_all_settings()

    with st.form("settings_form"):
        st.subheader("Business & Scheduling Constraints")
        c1, c2, c3 = st.columns(3)
        with c1:
            biz_name = st.text_input("Business Name", value=cfg.get("business_name", "Rasa Nusantara Kitchen"))
            currency = st.text_input("Currency Symbol", value=cfg.get("currency", "RM"))
            tz = st.text_input("Timezone", value=cfg.get("timezone", "Asia/Kuala_Lumpur"))
        with c2:
            min_rest = st.number_input("Minimum Rest Period (hours)", min_value=6.0, max_value=24.0, value=float(cfg.get("min_rest_hours", 11.0)), step=0.5)
            max_consec = st.number_input("Max Consecutive Working Days", min_value=3, max_value=7, value=int(float(cfg.get("max_consecutive_days", 6))))
            solver_lim = st.number_input("Solver Time Limit (seconds)", min_value=2, max_value=60, value=int(float(cfg.get("solver_time_limit_seconds", 10))))
        with c3:
            cross_def = st.checkbox("Allow Cross-Branch Transfers by Default", value=str(cfg.get("allow_cross_branch_default", "false")).lower() == "true")
            warn_pct = st.number_input("Hour Limit Warning Threshold (%)", min_value=50.0, max_value=100.0, value=float(cfg.get("hour_limit_warning_pct", 90.0)), step=5.0)

        st.subheader("Overtime & Weekly Hour Thresholds")
        o1, o2, o3 = st.columns(3)
        with o1:
            daily_norm = st.number_input("Daily Normal Hours", min_value=4.0, max_value=12.0, value=float(cfg.get("daily_normal_hours", 8.0)), step=0.5)
            ot_ft = st.number_input("Full-time Weekly OT Threshold", min_value=30.0, max_value=60.0, value=float(cfg.get("weekly_ot_threshold_ft", 45.0)), step=1.0)
        with o2:
            ot_pt = st.number_input("Part-time Weekly OT Threshold", min_value=15.0, max_value=48.0, value=float(cfg.get("weekly_ot_threshold_pt", 30.0)), step=1.0)
            ot_temp = st.number_input("Temporary Weekly OT Threshold", min_value=15.0, max_value=48.0, value=float(cfg.get("weekly_ot_threshold_temp", 36.0)), step=1.0)
        with o3:
            rate_norm = st.number_input("Normal OT Multiplier", min_value=1.0, max_value=3.0, value=float(cfg.get("ot_rate_normal", 1.5)), step=0.1)
            rate_rest = st.number_input("Rest Day OT Multiplier", min_value=1.0, max_value=4.0, value=float(cfg.get("ot_rate_rest_day", 2.0)), step=0.1)

        if st.form_submit_button("Save Settings", type="primary"):
            updates = {
                "business_name": biz_name,
                "currency": currency,
                "timezone": tz,
                "min_rest_hours": min_rest,
                "max_consecutive_days": max_consec,
                "solver_time_limit_seconds": solver_lim,
                "allow_cross_branch_default": str(cross_def).lower(),
                "hour_limit_warning_pct": warn_pct,
                "daily_normal_hours": daily_norm,
                "weekly_ot_threshold_ft": ot_ft,
                "weekly_ot_threshold_pt": ot_pt,
                "weekly_ot_threshold_temp": ot_temp,
                "ot_rate_normal": rate_norm,
                "ot_rate_rest_day": rate_rest,
            }
            for k, v in updates.items():
                update_setting(k, v)
            st.success("Settings saved to database.")

    st.markdown("---")
    with st.expander("Demonstration Data Controls (Reset Synthetic Restaurant Data)"):
        st.warning("Resetting demo data replaces the current SQLite database with the fresh 50-employee Rasa Nusantara Kitchen dataset.")
        confirm_reset = st.checkbox("Yes, reset database to initial synthetic demo state", key="confirm_demo_reset")
        if st.button("Reset Demo Database", disabled=not confirm_reset):
            summary = seed_all(reset=True)
            st.success(f"Demo dataset re-seeded: {summary['employees']} employees across {summary['branches']} branches.")
            st.rerun()
