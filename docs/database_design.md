# SHIFTWISE — Database Design & Data Dictionary

## 1. Entity-Relationship Diagram (ERD)

```mermaid
erDiagram
    branches ||--o{ employees : "assigns"
    branches ||--o{ shift_templates : "defines"
    branches ||--o{ staffing_requirements : "configures"
    branches ||--o{ schedules : "owns"
    positions ||--o{ employees : "primary_role"
    positions ||--o{ employee_skills : "qualifies"
    positions ||--o{ staffing_requirements : "requires"
    employees ||--o{ employee_skills : "holds"
    employees ||--o{ employee_availability : "declares"
    employees ||--o{ leave_requests : "submits"
    employees ||--o{ attendance_records : "logs"
    employees ||--o{ overtime_records : "accrues"
    shift_templates ||--o{ staffing_requirements : "uses"
    schedules ||--o{ scheduled_shifts : "contains"
    schedules ||--o{ schedule_changes : "audits"
    scheduled_shifts ||--o{ schedule_changes : "tracks"
    employees ||--o{ scheduled_shifts : "assigned_to"
    branches ||--o{ users : "manages"
```

## 2. Data Dictionary (15 Normalized Tables)

| # | Table | Purpose | Key Columns & Constraints |
|---|---|---|---|
| 1 | `branches` | Restaurant outlet master | `id` (PK), `branch_code` (UNIQUE), `name` (UNIQUE), `operating_days`, `opening_time`, `closing_time`, `is_active` |
| 2 | `positions` | Job roles (Kitchen, Service, etc.) | `id` (PK), `code` (UNIQUE), `name` (UNIQUE), `department` |
| 3 | `employees` | Staff master record | `id` (PK), `employee_code` (UNIQUE `SW-XXXX`), `full_name`, `employment_type` (`Full-time`/`Part-time`/`Temporary`), `primary_position_id` (FK), `assigned_branch_id` (FK), `is_active`, `target_weekly_hours`, `max_weekly_hours` (`>= target`), `hourly_rate_rm` |
| 4 | `employee_skills` | Qualified roles per employee | `id` (PK), `employee_id` (FK CASCADE), `position_id` (FK), `proficiency_level`, `is_primary`, `UNIQUE(employee_id, position_id)` |
| 5 | `employee_availability` | Weekly & date-specific availability | `id` (PK), `employee_id` (FK CASCADE), `day_of_week` (0–6), `specific_date`, `shift_period`, `available_from`, `available_until`, `status` (`Available`/`Preferred`/`Unavailable`/`Not Specified`) |
| 6 | `shift_templates` | Branch shift definitions | `id` (PK), `branch_id` (FK CASCADE), `name`, `shift_category`, `start_time`, `end_time`, `unpaid_break_minutes`, `crosses_midnight`, `UNIQUE(branch_id, name)` |
| 7 | `staffing_requirements` | Headcount rules per weekday/weekend | `id` (PK), `branch_id` (FK), `shift_template_id` (FK), `position_id` (FK), `day_type` (`Weekday`/`Weekend`), `week_start_date`, `min_staff`, `max_staff` |
| 8 | `schedules` | Weekly schedule header & lifecycle | `id` (PK), `branch_id` (FK), `week_start_date`, `version`, `status` (`Draft`/`Approved`/`Published`/`Archived`), `generated_by`, `approved_by`, `published_by`, `solver_status`, `solve_time_ms` |
| 9 | `scheduled_shifts` | Individual shift slots & assignments | `id` (PK), `schedule_id` (FK CASCADE), `branch_id` (FK), `shift_date`, `position_id` (FK), `employee_id` (FK), `original_employee_id` (FK), `start_time`, `end_time`, `unpaid_break_minutes`, `crosses_midnight`, `scheduled_hours`, `status` (`Assigned`/`Unfilled`/`Needs Replacement`/`Replaced`/`Cancelled`), `is_replacement` |
| 10 | `leave_requests` | Leave & absence records | `id` (PK), `employee_id` (FK CASCADE), `leave_type`, `start_date`, `end_date` (`>= start_date`), `status` (`Pending`/`Approved`/`Rejected`/`Cancelled`), `reviewed_by` |
| 11 | `attendance_records` | Actual clock-in/clock-out logs | `id` (PK), `employee_id` (FK CASCADE), `branch_id` (FK), `scheduled_shift_id` (FK), `work_date`, `clock_in`, `clock_out`, `unpaid_break_minutes`, `crosses_midnight`, `actual_hours`, `source` |
| 12 | `overtime_records` | Manager OT review & approval | `id` (PK), `employee_id` (FK CASCADE), `branch_id` (FK), `period_start`, `period_end`, `potential_overtime_hours`, `approved_overtime_hours`, `overtime_rate_multiplier`, `status` (`Pending Review`/`Approved`/`Rejected`), `UNIQUE(employee_id, period_start, period_end)` |
| 13 | `schedule_changes` | Full audit trail of roster edits | `id` (PK), `schedule_id` (FK CASCADE), `scheduled_shift_id` (FK SET NULL), `change_type`, `previous_employee_id`, `new_employee_id`, `reason`, `changed_by`, `changed_at` |
| 14 | `users` | Manager / supervisor profiles | `id` (PK), `username` (UNIQUE), `full_name`, `role`, `branch_id` (FK) |
| 15 | `settings` | Configurable operational rules | `key` (PK), `value`, `description`, `updated_at` |

## 3. Historical Integrity Design
- `scheduled_shifts` stores a snapshot of `start_time`, `end_time`, `unpaid_break_minutes`, `crosses_midnight`, `scheduled_hours`, `branch_id`, and `position_id`. Editing a shift template later never corrupts historical rosters.
- Deactivating an employee sets `is_active = 0` without deleting any `scheduled_shifts`, `attendance_records`, `overtime_records`, or `schedule_changes`.
- Confirmed replacements update `employee_id` and `is_replacement = 1` while preserving `original_employee_id` and inserting a `Replacement` row into `schedule_changes`.
