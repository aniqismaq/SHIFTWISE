-- SHIFTWISE Normalized Relational Schema (SQLite / PostgreSQL-portable)
PRAGMA foreign_keys = ON;

-- 1. Branches
CREATE TABLE IF NOT EXISTS branches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    branch_code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL UNIQUE,
    address TEXT DEFAULT '',
    operating_days TEXT NOT NULL DEFAULT 'Mon,Tue,Wed,Thu,Fri,Sat,Sun',
    opening_time TEXT NOT NULL DEFAULT '08:00',
    closing_time TEXT NOT NULL DEFAULT '22:00',
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 2. Positions
CREATE TABLE IF NOT EXISTS positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL UNIQUE,
    department TEXT NOT NULL DEFAULT 'Operations',
    description TEXT DEFAULT ''
);

-- 3. Employees
CREATE TABLE IF NOT EXISTS employees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_code TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    contact_number TEXT DEFAULT '',
    employment_type TEXT NOT NULL CHECK (employment_type IN ('Full-time', 'Part-time', 'Temporary')),
    primary_position_id INTEGER NOT NULL REFERENCES positions(id),
    assigned_branch_id INTEGER NOT NULL REFERENCES branches(id),
    start_date TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    target_weekly_hours REAL NOT NULL DEFAULT 40.0 CHECK (target_weekly_hours >= 0),
    max_weekly_hours REAL NOT NULL DEFAULT 45.0 CHECK (max_weekly_hours >= target_weekly_hours),
    preferred_days TEXT DEFAULT '',
    general_availability TEXT DEFAULT '',
    hourly_rate_rm REAL NOT NULL DEFAULT 10.0 CHECK (hourly_rate_rm >= 0),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 4. EmployeeSkills
CREATE TABLE IF NOT EXISTS employee_skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    position_id INTEGER NOT NULL REFERENCES positions(id),
    proficiency_level TEXT NOT NULL DEFAULT 'Qualified' CHECK (proficiency_level IN ('Trainee', 'Qualified', 'Senior')),
    is_primary INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0, 1)),
    UNIQUE (employee_id, position_id)
);

-- 5. EmployeeAvailability
CREATE TABLE IF NOT EXISTS employee_availability (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    day_of_week INTEGER CHECK (day_of_week BETWEEN 0 AND 6),
    specific_date TEXT,
    shift_period TEXT NOT NULL DEFAULT 'All Day' CHECK (shift_period IN ('All Day', 'Morning', 'Afternoon', 'Evening', 'Late Closing', 'Custom')),
    available_from TEXT,
    available_until TEXT,
    status TEXT NOT NULL CHECK (status IN ('Available', 'Preferred', 'Unavailable', 'Not Specified')),
    notes TEXT DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (day_of_week IS NOT NULL OR specific_date IS NOT NULL)
);

-- 6. ShiftTemplates
CREATE TABLE IF NOT EXISTS shift_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    branch_id INTEGER NOT NULL REFERENCES branches(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    shift_category TEXT NOT NULL CHECK (shift_category IN ('Morning', 'Afternoon', 'Evening', 'Late Closing')),
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    unpaid_break_minutes INTEGER NOT NULL DEFAULT 0 CHECK (unpaid_break_minutes >= 0),
    crosses_midnight INTEGER NOT NULL DEFAULT 0 CHECK (crosses_midnight IN (0, 1)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    UNIQUE (branch_id, name)
);

-- 7. StaffingRequirements
CREATE TABLE IF NOT EXISTS staffing_requirements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    branch_id INTEGER NOT NULL REFERENCES branches(id) ON DELETE CASCADE,
    shift_template_id INTEGER NOT NULL REFERENCES shift_templates(id) ON DELETE CASCADE,
    position_id INTEGER NOT NULL REFERENCES positions(id),
    day_type TEXT NOT NULL CHECK (day_type IN ('Weekday', 'Weekend')),
    week_start_date TEXT NOT NULL DEFAULT '',
    min_staff INTEGER NOT NULL DEFAULT 1 CHECK (min_staff >= 0),
    max_staff INTEGER NOT NULL DEFAULT 1 CHECK (max_staff >= min_staff),
    UNIQUE (branch_id, shift_template_id, position_id, day_type, week_start_date)
);

-- 8. Schedules
CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    branch_id INTEGER NOT NULL REFERENCES branches(id),
    week_start_date TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'Draft' CHECK (status IN ('Draft', 'Approved', 'Published', 'Archived')),
    generated_at TEXT NOT NULL DEFAULT (datetime('now')),
    generated_by TEXT NOT NULL DEFAULT 'System',
    approved_at TEXT,
    approved_by TEXT,
    published_at TEXT,
    published_by TEXT,
    solver_status TEXT DEFAULT '',
    solve_time_ms INTEGER DEFAULT 0,
    notes TEXT DEFAULT ''
);

-- 9. ScheduledShifts
CREATE TABLE IF NOT EXISTS scheduled_shifts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    schedule_id INTEGER NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
    branch_id INTEGER NOT NULL REFERENCES branches(id),
    shift_date TEXT NOT NULL,
    shift_template_id INTEGER REFERENCES shift_templates(id),
    shift_name TEXT NOT NULL,
    shift_category TEXT NOT NULL CHECK (shift_category IN ('Morning', 'Afternoon', 'Evening', 'Late Closing')),
    position_id INTEGER NOT NULL REFERENCES positions(id),
    employee_id INTEGER REFERENCES employees(id),
    original_employee_id INTEGER REFERENCES employees(id),
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    unpaid_break_minutes INTEGER NOT NULL DEFAULT 0,
    crosses_midnight INTEGER NOT NULL DEFAULT 0 CHECK (crosses_midnight IN (0, 1)),
    scheduled_hours REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'Assigned' CHECK (status IN ('Assigned', 'Unfilled', 'Needs Replacement', 'Replaced', 'Cancelled')),
    is_replacement INTEGER NOT NULL DEFAULT 0 CHECK (is_replacement IN (0, 1)),
    notes TEXT DEFAULT ''
);

-- 10. LeaveRequests
CREATE TABLE IF NOT EXISTS leave_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    leave_type TEXT NOT NULL CHECK (leave_type IN ('Annual Leave', 'Medical Leave', 'Emergency Leave', 'Unpaid Leave', 'Other')),
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    reason TEXT DEFAULT '',
    attachment_path TEXT DEFAULT '',
    submitted_at TEXT NOT NULL DEFAULT (datetime('now')),
    submitted_by TEXT NOT NULL DEFAULT 'Employee',
    status TEXT NOT NULL DEFAULT 'Pending' CHECK (status IN ('Pending', 'Approved', 'Rejected', 'Cancelled')),
    reviewed_by TEXT,
    reviewed_at TEXT,
    review_notes TEXT DEFAULT '',
    CHECK (end_date >= start_date)
);

-- 11. AttendanceRecords
CREATE TABLE IF NOT EXISTS attendance_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    branch_id INTEGER NOT NULL REFERENCES branches(id),
    scheduled_shift_id INTEGER REFERENCES scheduled_shifts(id),
    work_date TEXT NOT NULL,
    clock_in TEXT NOT NULL,
    clock_out TEXT NOT NULL,
    unpaid_break_minutes INTEGER NOT NULL DEFAULT 0 CHECK (unpaid_break_minutes >= 0),
    crosses_midnight INTEGER NOT NULL DEFAULT 0 CHECK (crosses_midnight IN (0, 1)),
    actual_hours REAL NOT NULL DEFAULT 0.0,
    source TEXT NOT NULL DEFAULT 'Manual' CHECK (source IN ('Manual', 'Excel Import', 'CSV Import', 'Seed')),
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 12. OvertimeRecords
CREATE TABLE IF NOT EXISTS overtime_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    branch_id INTEGER NOT NULL REFERENCES branches(id),
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    scheduled_hours REAL NOT NULL DEFAULT 0.0,
    actual_hours REAL NOT NULL DEFAULT 0.0,
    normal_hours REAL NOT NULL DEFAULT 0.0,
    additional_hours REAL NOT NULL DEFAULT 0.0,
    potential_overtime_hours REAL NOT NULL DEFAULT 0.0,
    approved_overtime_hours REAL NOT NULL DEFAULT 0.0,
    overtime_rate_multiplier REAL NOT NULL DEFAULT 1.5,
    status TEXT NOT NULL DEFAULT 'Pending Review' CHECK (status IN ('Pending Review', 'Approved', 'Rejected')),
    reviewed_by TEXT,
    reviewed_at TEXT,
    notes TEXT DEFAULT '',
    UNIQUE (employee_id, period_start, period_end)
);

-- 13. ScheduleChanges
CREATE TABLE IF NOT EXISTS schedule_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    schedule_id INTEGER NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
    scheduled_shift_id INTEGER REFERENCES scheduled_shifts(id) ON DELETE SET NULL,
    change_type TEXT NOT NULL CHECK (change_type IN ('Generated', 'Regenerated', 'Manual Edit', 'Approved', 'Published', 'Absence Flagged', 'Replacement', 'Marked Unfilled', 'Availability Conflict')),
    previous_employee_id INTEGER REFERENCES employees(id),
    new_employee_id INTEGER REFERENCES employees(id),
    reason TEXT DEFAULT '',
    changed_by TEXT NOT NULL DEFAULT 'Manager',
    changed_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 14. Users
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('Operations Manager', 'Branch Manager', 'Supervisor')),
    branch_id INTEGER REFERENCES branches(id),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

-- 15. Settings
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    description TEXT DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Performance Indexes
CREATE INDEX IF NOT EXISTS idx_employees_branch_active ON employees(assigned_branch_id, is_active);
CREATE INDEX IF NOT EXISTS idx_employees_type ON employees(employment_type);
CREATE INDEX IF NOT EXISTS idx_avail_emp_day ON employee_availability(employee_id, day_of_week);
CREATE INDEX IF NOT EXISTS idx_avail_emp_date ON employee_availability(employee_id, specific_date);
CREATE INDEX IF NOT EXISTS idx_schedules_branch_week ON schedules(branch_id, week_start_date, status);
CREATE INDEX IF NOT EXISTS idx_shifts_schedule_date ON scheduled_shifts(schedule_id, shift_date);
CREATE INDEX IF NOT EXISTS idx_shifts_emp_date ON scheduled_shifts(employee_id, shift_date);
CREATE INDEX IF NOT EXISTS idx_shifts_status ON scheduled_shifts(status);
CREATE INDEX IF NOT EXISTS idx_leave_emp_dates ON leave_requests(employee_id, start_date, end_date, status);
CREATE INDEX IF NOT EXISTS idx_att_emp_date ON attendance_records(employee_id, work_date);
CREATE INDEX IF NOT EXISTS idx_changes_schedule ON schedule_changes(schedule_id, changed_at);
