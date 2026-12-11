# SHIFTWISE — Testing & QA Report

## 1. Automated Pytest Suite Summary
- **Command Executed:** `C:\Users\USER\.gemini\antigravity\scratch\SHIFTWISE\.venv\Scripts\python.exe -m pytest -v C:\Users\USER\.gemini\antigravity\scratch\SHIFTWISE\tests`
- **Result:** **16 passed in 7.83s** (0 failed, 0 errors, 0 skipped).

| # | Test | Expected Result | Actual Result | Pass/Fail | Error | Resolution |
|---|---|---|---|---|---|---|
| 1 | `test_auto_employee_id_and_duplicate_prevention` | Auto-generates `SW-0001`, `SW-0002`; rejects duplicate ID & duplicate name+branch | Matches expected | Pass | None | - |
| 2 | `test_deactivation_retains_history_and_excludes_future` | Deactivated staff excluded from active list while attendance history retained | `is_active == 0`, 8.0h history kept | Pass | None | - |
| 3 | `test_invalid_employee_fields_and_excel_import_validation` | Rejects missing name, bad employment type, bad branch; reports Excel row errors | 1 valid imported, >=5 errors reported | Pass | None | - |
| 4 | `test_approved_leave_blocks_future_scheduling_and_validates_dates` | Rejects `end < start`; excludes approved leave dates from generated roster | Dates excluded cleanly | Pass | None | - |
| 5 | `test_pending_leave_does_not_alter_published_roster_until_approved` | Pending leave triggers risk alert only; approval flags `Needs Replacement` | Roster intact while pending; flagged on approval | Pass | None | - |
| 6 | `test_availability_change_flags_conflict_without_changing_published_schedule` | Changing availability to Unavailable flags conflict without altering published shift | 1 conflict logged, shift preserved | Pass | None | - |
| 7 | `test_replacement_ranking_all_eligibility_cases` | Ranks `Recommended`, `Conditional`, and `Not Eligible` (scheduled, limit, skill, leave); confirms replacement + audit trail | Initial test had non-deterministic Mon Service assignment between two candidates; fixed test fixture setup, then passed | Pass | Initial fixture ambiguity | Restricted non-target candidate during initial generation |
| 8 | `test_no_eligible_candidate_and_reject_leave_unfilled` | 0 eligible candidates reported; manager can mark shift `Unfilled` | Status updated to `Unfilled` | Pass | None | - |
| 9 | `test_full_available_vs_unavailable_vs_not_specified` | Schedules `Available`; excludes `Unavailable` and `Not Specified` | `Not Specified` excluded; slot marked `Unfilled` | Pass | None | - |
| 10 | `test_partial_availability_blocks_full_shift` | 10:00–14:00 availability does not cover 08:00–14:00 shift | Marked `Unfilled` with partial reason | Pass | None | - |
| 11 | `test_unqualified_position_and_inactive_excluded` | Unqualified and inactive staff excluded | Slot marked `Unfilled` | Pass | None | - |
| 12 | `test_overlapping_shifts_rest_period_and_overnight` | `18:00–01:00` w/ 30m break = 6.5h; blocks morning shift (<11h rest) | No rest violations in generated roster | Pass | None | - |
| 13 | `test_weekly_hour_limit_cross_branch_double_booking_and_pt_target` | PT capped at 12h max; cross-branch run respects 12h locked cap | 2 shifts (12.0h) in Branch A, 0 in Branch B | Pass | None | - |
| 14 | `test_regeneration_confirmation_gate_protects_published_schedule` | Raises `ScheduleOverwriteRequiredError` unless confirmed | Gate blocked overwrite, `confirm_overwrite=True` created v2 | Pass | None | - |
| 15 | `test_break_deduction_overnight_weekly_monthly_and_ot_review` | 49.0h actual (incl. 6.5h overnight), 9.0h addl, 4.0h potential OT, manager approval, monthly 49.0h | Exact match | Pass | None | - |
| 16 | `test_part_time_remaining_target_and_invalid_attendance_validation` | PT remaining target = 14.0h; rejects `25:99`; reports Excel import errors | 1 valid overnight imported, >=4 errors reported | Pass | None | - |

## 2. End-to-End Synthetic Data, Export & Live UI Verification
- **Synthetic Seeding (`database/seed_data.py`):** Seeded 3 Malaysian branches (`BR-KLCC`, `BR-PJ`, `BR-BGS`), 6 positions, 50 employees, 3 published weekly rosters via OR-Tools CP-SAT (`BR-KLCC` 89/104, `BR-PJ` 66/81, `BR-BGS` 58/72), approved & pending leaves, 1 emergency absence case, and attendance logs.
- **Exports (`modules/reporting.py`):** Generated and verified non-empty `.xlsx` and `.pdf` schedule and working-hours files in `data/exports/`.
- **Live Streamlit UI (`http://localhost:8501`):** Inspected **Dashboard**, **Weekly Roster**, **Generate Schedule**, **Emergency Replacement**, and **Working Hours** in a headless browser session; confirmed zero Streamlit exceptions (`[data-testid="stException"]` count = 0) and full rendering of KPIs, Plotly charts, color-coded shift grid, ranked replacement table, and OT review controls.

## 3. Known Limitations
1. **Single-machine SQLite concurrency:** Designed for standalone local operation; multi-user concurrent branch manager deployments should migrate `database/db.py` to PostgreSQL.
2. **No automated staff notifications or payroll:** Intentionally excluded per scope—managers approve and communicate schedules and use exported working-hour reports for external payroll.
3. **Weekly-scoped solver horizon:** Consecutive-day limits and weekly hour targets optimize within each 7-day Monday–Sunday week (with adjacent Sunday/Monday boundaries checked for minimum rest periods).
4. **Static demo users without authentication:** Includes manager role profiles in `users` for audit attribution without login/SSO walls, suited for local demonstration.
