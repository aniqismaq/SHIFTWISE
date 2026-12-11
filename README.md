# SHIFTWISE — Smart Staff Scheduling, Availability & Shift Replacement Automation

SHIFTWISE is a locally runnable staff scheduling and workforce automation system built with **Python**, **Streamlit**, **SQLite**, and **Google OR-Tools CP-SAT**. It is demonstrated using **Rasa Nusantara Kitchen**, a synthetic 3-branch Malaysian restaurant operation with 50 Full-time, Part-time, and Temporary employees (`RM` currency, `Asia/Kuala_Lumpur` time conventions).

---

## Core Capabilities
1. **Employee Registration (`modules/employees.py`):** Auto-generated IDs (`SW-XXXX`), duplicate checks, multi-position skills, branch assignment, target/max weekly hours, soft deactivation retaining history, and validated Excel imports.
2. **Availability Management (`modules/availability.py`):** Recurring weekday and date-specific availability (`Available`, `Preferred`, `Unavailable`, `Not Specified`), visual weekly calendar, strict exclusion of unconfirmed availability, and conflict flagging against published rosters.
3. **Branch & Shift Setup (`modules/branches.py`):** Configurable branches, shift templates (with unpaid break deductions and overnight/midnight crossing), weekday vs weekend staffing requirements, and week-to-week copying.
4. **CP-SAT Scheduling Engine (`scheduling_engine/`):** Automatically generates rosters respecting hard constraints (availability, approved leave, skill match, no overlaps, 11h minimum rest, max weekly hours, active status) while optimizing preferences, part-time targets, and fair shift distribution—with a confirmation gate protecting published schedules.
5. **Weekly Roster (`ui/pages_roster.py`):** Color-coded Monday–Sunday shift grid, Daily view, multi-criteria filters, and Shift Detail Inspector.
6. **Leave & Emergency Replacement (`modules/leave_management.py`, `modules/replacements.py`):** Pending leave risk detection, automatic flagging of affected shifts on approval, ranked replacement recommendations (`Recommended`, `Conditional`, `Not Eligible`) with transparent reasons, and audit trail logging.
7. **Working Hours & Overtime Tracking (`modules/attendance.py`, `modules/working_hours.py`):** Actual clock-in/out tracking with break deductions and overnight math, part-time target monitoring, and manager overtime review/approval.
8. **Dashboard & Reports (`modules/reporting.py`):** KPI cards, operational alerts, 5 Plotly visualizations, and styled Excel (`.xlsx`) & PDF (`.pdf`) exports.

---

## Quickstart (Windows PowerShell)

```powershell
# 1. Activate the project virtual environment & launch SHIFTWISE
C:\Users\USER\.gemini\antigravity\scratch\SHIFTWISE\.venv\Scripts\python.exe C:\Users\USER\.gemini\antigravity\scratch\SHIFTWISE\run_app.py
```

Or run Streamlit directly:
```powershell
cd C:\Users\USER\.gemini\antigravity\scratch\SHIFTWISE
.\.venv\Scripts\python.exe -m streamlit run app.py
```

To reset and re-seed the synthetic 50-employee Malaysian restaurant database:
```powershell
.\.venv\Scripts\python.exe database\seed_data.py
```

To run the automated QA test suite:
```powershell
.\.venv\Scripts\python.exe -m pytest -v tests
```

---

## Project Structure

```text
SHIFTWISE/
├── app.py                  # Streamlit application entrypoint
├── run_app.py              # Local launcher script
├── requirements.txt        # Python dependencies
├── config/settings.yaml    # Default operational & overtime rules
├── database/
│   ├── schema.sql          # 15-table normalized relational schema
│   ├── db.py               # SQLite connection & settings helpers
│   └── seed_data.py        # 50-employee Malaysian restaurant seeder
├── scheduling_engine/
│   ├── constraints.py      # Hard rules, interval math, overnight checks
│   ├── scoring.py          # Soft preference weights
│   ├── optimizer.py        # Google OR-Tools CP-SAT solver
│   └── validation.py       # Schedule & availability conflict validator
├── modules/                # Business logic & Excel/PDF reporting
├── ui/                     # 11 Streamlit interface modules
├── templates/              # Downloadable Excel import templates
├── data/                   # SQLite DB, synthetic CSV, imports, exports
├── tests/                  # Pytest unit & workflow test suites (16 tests)
└── docs/                   # Architecture, ERD, rules, QA & user docs
```

---

## Documentation
- [Business Requirements](file:///C:/Users/USER/.gemini/antigravity/scratch/SHIFTWISE/docs/business_requirements.md)
- [System Architecture](file:///C:/Users/USER/.gemini/antigravity/scratch/SHIFTWISE/docs/system_architecture.md)
- [Database Design & ERD](file:///C:/Users/USER/.gemini/antigravity/scratch/SHIFTWISE/docs/database_design.md)
- [Scheduling Rules & Algorithm](file:///C:/Users/USER/.gemini/antigravity/scratch/SHIFTWISE/docs/scheduling_rules.md)
- [User Guide & Excel Import/Export Manual](file:///C:/Users/USER/.gemini/antigravity/scratch/SHIFTWISE/docs/user_guide.md)
- [Testing & QA Report](file:///C:/Users/USER/.gemini/antigravity/scratch/SHIFTWISE/docs/testing_report.md)
- [Portfolio Case Study](file:///C:/Users/USER/.gemini/antigravity/scratch/SHIFTWISE/docs/portfolio_case_study.md)
