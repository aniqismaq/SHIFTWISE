# SHIFTWISE — System Architecture

## 1. Layered Architecture Overview
SHIFTWISE is structured as a modular, locally runnable Python application with clear separation between presentation (`ui/`), domain business logic (`modules/`), mathematical optimization (`scheduling_engine/`), and persistence (`database/`).

```mermaid
flowchart TD
    UI["Streamlit Web UI (app.py & ui/*)"]
    MOD["Business Modules (modules/*)"]
    ENG["CP-SAT Scheduling Engine (scheduling_engine/*)"]
    DB["SQLite Persistence Layer (database/db.py + schema.sql)"]
    IO["Excel & PDF Engine (openpyxl, pandas, fpdf2)"]
    CFG["Configuration (config/settings.yaml)"]

    UI --> MOD
    UI --> IO
    MOD --> ENG
    MOD --> DB
    MOD --> IO
    CFG --> DB
```

## 2. Directory Responsibilities
- **`app.py` & `run_app.py`**: Streamlit entrypoint and launcher script.
- **`config/settings.yaml`**: Default Malaysian restaurant business rules, rest period, weekly hour defaults, and overtime multipliers.
- **`database/`**: Schema DDL (`schema.sql`), connection/settings helper (`db.py`), and idempotent synthetic dataset seeder (`seed_data.py`).
- **`scheduling_engine/`**:
  - `constraints.py`: Interval math, overnight crossing detection, availability evaluation, and hard eligibility checks.
  - `scoring.py`: Configurable CP-SAT integer objective weights.
  - `optimizer.py`: OR-Tools CP-SAT model builder, solver, and diagnostic reporter.
  - `validation.py`: Post-generation validation and published-schedule conflict detection.
- **`modules/`**: Stateless service functions accepting optional `db_path` for clean unit/integration testing (`employees`, `availability`, `branches`, `scheduling`, `leave_management`, `replacements`, `attendance`, `working_hours`, `reporting`).
- **`ui/`**: 11 focused Streamlit pages with shared CSS styling (`styles.py`).

## 3. PostgreSQL Migration Readiness
Although the standalone deployment uses SQLite (`data/shiftwise.db`), the schema is designed for straightforward migration to PostgreSQL:
1. All 15 tables use standard relational foreign keys, `CHECK` constraints, and `UNIQUE` constraints.
2. All SQL queries use parameterized placeholders and standard `JOIN` / `BETWEEN` / `COALESCE` semantics.
3. Replacing `sqlite3` in `database/db.py` with `psycopg` / SQLAlchemy connection pooling (changing `?` to `%s` and `INTEGER PRIMARY KEY AUTOINCREMENT` to `SERIAL PRIMARY KEY`) migrates the persistence layer without touching the scheduling engine or UI.
