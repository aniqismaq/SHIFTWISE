"""SHIFTWISE - Smart Staff Scheduling, Availability & Shift Replacement Automation System."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from database.db import DEFAULT_DB_PATH, get_setting
from database.seed_data import seed_all
from ui import (
    pages_availability,
    pages_branches,
    pages_dashboard,
    pages_employees,
    pages_hours,
    pages_leave,
    pages_replacements,
    pages_reports,
    pages_roster,
    pages_scheduling,
    pages_settings,
)
from ui.styles import inject_custom_css

st.set_page_config(
    page_title="SHIFTWISE | Smart Staff Scheduling",
    page_icon="📅",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Ensure database exists & is seeded on first launch
if not DEFAULT_DB_PATH.exists():
    seed_all(reset=False)

inject_custom_css()

PAGES = {
    "Dashboard": pages_dashboard.render,
    "Weekly Roster": pages_roster.render,
    "Generate Schedule": pages_scheduling.render,
    "Employees": pages_employees.render,
    "Availability": pages_availability.render,
    "Branch and Shift Setup": pages_branches.render,
    "Leave Requests": pages_leave.render,
    "Emergency Replacement": pages_replacements.render,
    "Working Hours": pages_hours.render,
    "Reports": pages_reports.render,
    "Settings": pages_settings.render,
}

with st.sidebar:
    biz = get_setting("business_name", "Rasa Nusantara Kitchen")
    st.markdown("## 📅 SHIFTWISE")
    st.caption(f"{biz} · Malaysia (RM)")
    st.markdown("---")
    choice = st.radio("Navigation", list(PAGES.keys()), label_visibility="collapsed")
    st.markdown("---")
    st.caption("Automation Engine: OR-Tools CP-SAT")
    st.caption("Storage: SQLite (PostgreSQL-ready)")

PAGES[choice]()
