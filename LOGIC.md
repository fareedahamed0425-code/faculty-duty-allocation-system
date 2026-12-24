# The Apollo University — Faculty Substitution, Timetable & Exam Duty System (`LOGIC.md`)

This document is the single source of truth for the core business logic, extraction algorithms, allocation rules, and database design of the application.

---

## 1. Core Institutional Roles & Exemptions

| Role | Default Exempt (`is_exempt`) | Substitution Eligible (`is_substitution_eligible`) | Primary Access |
|---|---|---|---|
| `ADMIN` | `true` | `false` | Full system control, uploads, rules, users, overrides |
| `DEAN` | `true` | `false` | Academic governance, reports, timetables, compliance |
| `HOD` | `true` | `false` | Department dashboard, workload, substitution management |
| `PC` | `true` | `false` | Program coordinator, class & timetable monitoring |
| `COMMITTEE_MEMBER` | `true` | `false` | Exam & academic committee governance |
| `INTERNAL_MEMBERS` | `true` | `false` | Institutional core committee (exempt from substitution) |
| `FACULTY` | `false` | `true` | Personal schedule, leave requests, assigned duties |
| `ADDITIONAL_MEMBERS` | `false` | `true` | Adjunct / extended eligible teaching staff |

---

## 2. Substitution Allocation Logic (Rules 1–7)

All configurable thresholds are stored in `system_rules` (DB) with `.env` fallbacks and **must** be read live from the database at allocation time.

### Hard Eligibility Constraints (Rules 1–6)
A candidate (excluding `original_faculty_id`) is eligible **only if all 6 pass**:
1. **Rule 1 — Free Period**: No `TimetableEntry` (as `PRIMARY`, `CO_FACULTY`, or `LAB_ASSISTANT` via `timetable_entry_faculty`) on `day_of_week` overlaps `[period_start, period_end)`.
2. **Rule 2 — Daily Regular Load Limit**: Total regular classes on `day_of_week` must be `<= MAX_DAILY_REGULAR_CLASSES` (default **`2`**; `0, 1, 2` eligible, `3+` disqualified).
3. **Rule 3 — Weekly Substitution Quota Cap**: Non-cancelled `SubstitutionDuty` count in the Monday–Sunday week (`WEEK_START_DAY=0`..`WEEK_END_DAY=6`) must be `< max_weekly_substitutions` (default **`4`**; `0, 1, 2, 3` eligible, `4+` disqualified).
4. **Rule 4 — Exemption & Active Status**: `faculty.is_exempt == False`, `faculty.is_substitution_eligible == True`, and `faculty.status == "ACTIVE"`.
5. **Rule 5 — Leave / Absence**: No non-cancelled `Absence` covering `target_date` (single-day or `[date, end_date]`) that is `is_full_day == True` or overlaps `[period_start, period_end)`.
6. **Rule 6 — No Double Booking**: No existing non-cancelled `SubstitutionDuty` (or conflicting `ExamDuty`) on `target_date` overlapping `[period_start, period_end)`.

*(Academic holidays in `academic_holidays` and Sundays do not generate substitution requirements.)*

### Deterministic Candidate Ranking (Rule 7)
Eligible candidates are sorted deterministically by:
1. `weekly_substitutions` **ascending** (lowest weekly substitution count first — strict fairness)
2. `department_match` (`faculty.department_id == target_class.department_id`, `True` first)
3. `subject_match` (`target_subject` in `faculty.subject_expertise`, `True` first)
4. `daily_regular_classes` **ascending** (fewest classes that day)
5. `faculty.id` **ascending** (deterministic tie-breaker)

---

## 3. Exam Duty Allocation Logic

### RBAC & Ownership
- Only `ADMIN` (or Exam Cell) can create (`POST /exam-duties`), dynamically allocate (`POST /exam-duties/dynamic-allocate`), bulk-import (`/exam-duties/import/*`), or cancel (`DELETE /exam-duties/{id}`) exam duties.
- Only the assigned faculty (or `ADMIN`) can acknowledge (`PATCH /exam-duties/{id}/acknowledge`) their own duty.

### Conflict & Fairness Rules (Applied to BOTH Manual and Dynamic/Batch Allocation)
1. **Active & Non-Exempt**: `Faculty.status == "ACTIVE"`, `is_exempt == False` (unless role/designation is explicitly included in `target_roles`).
2. **Holiday Check**: Reject or warn if `date` is in `academic_holidays` or is a Sunday.
3. **Leave / Absence Check**: Disqualify any faculty with a non-cancelled `Absence` covering `date`.
4. **Existing Exam Duty Overlap**: Disqualify if the faculty already has a `SCHEDULED` / `ACKNOWLEDGED` `ExamDuty` overlapping `[exam_start_time, exam_end_time)` on `date`.
5. **Regular Class Conflict**: When `strict_timetable_check=True`, disqualify if the faculty (including via `timetable_entry_faculty`) has a `TimetableEntry` on `date.weekday()` overlapping `[exam_start_time, exam_end_time)`.
6. **Fairness & Neutrality Scoring**:
   - Prioritize lowest cumulative `ExamDuty` count (`status != "CANCELLED"`).
   - Secondary: lowest `SubstitutionDuty` count, avoid >1 exam duty on the same calendar day (`-50` penalty), and department-neutrality bonus (`+20` when invigilator department != course department).
   - Batch import must explicitly report any understaffed/unallocated exam slots instead of silently succeeding.
7. **Venue Linkage**: Resolve `venue` to `rooms.id` (`Room` master table) when present or auto-create `Room(room_type="HALL")`.

---

## 4. Master Timetable Excel Extraction Algorithm

Workbooks contain 3 structural sheet types that must be classified before parsing:

1. **Class Sheets** (e.g. `CSE-A`, `AIDS-B`, `CS CC & HT`):
   - Header metadata: `Room no`, `Class Teacher`, `Course`, `Dept`, `Specialization`, `Section`, `Year`, `Sem`, `Academic Year`.
   - Grid: `Monday..Saturday` × **6 fixed teaching periods (`P1..P6`)**:
     - `P1`: `09:00–10:00`, `P2`: `10:00–11:00`, *(Break `11:00–11:10` ignored)*, `P3`: `11:10–12:10`, `P4`: `12:10–13:00`, *(Lunch `13:00–14:00` ignored)*, `P5`: `14:00–15:00`, `P6`: `15:00–16:00`.
   - **Merged cells** (`ws.merged_cells.ranges`) are expanded across the exact period columns they span (e.g., 2-hour labs spanning `P1–P2` or `P5–P6`).
   - **Legend Table (`Sl.No | Subject Code | Subject Name | Faculty Full Name | Phone No.`)**: Maps short cell acronyms (`PPS`, `EP`, `LA&MC`, `CE`) to canonical `Subject` codes, names, faculty names, and phone numbers.

2. **Faculty Schedule Sheets** (`INDIVIDUAL`, `Sheet2`):
   - Stacked blocks per faculty (`Faculty Name`, optional role `Dean-SOT`/`PC-...`/`Class Teacher: ...`, `XX Hrs` declared workload).
   - Cell tokens (e.g., `III AIML-A (DAV)`, `CSE-A(PPS)`, `II UOL SESD Lab`) are parsed into `(year_level, class_section, subject_acronym, entry_type)`.
   - Class names are normalized (`IIICS` → `III CS`, `II CS&CC` → `II CC & CS`) and non-class tokens (`Mentoring`, `UE`, `PL-Training`, bare `I`/`II`/`III`/`IV`) are never persisted as `class_sections`.

3. **Lab / Room Sheets** (`labs & sports`):
   - Stacked blocks per room (`LAB-1`, `LAB-2`, `LAB-3`, `SPORTS`, `ECE LAB`, etc.) dynamically discovered without hardcoding room names.
   - Cross-referenced against Class & Faculty entries to attach `room_id`.

4. **Cross-Sheet Reconciliation & Validation**:
   - Class sheet legend + faculty sheets + lab sheets are merged into canonical entries (`period_id`, `room_id`, `timetable_entry_faculty`).
   - AI (Nemotron) is used only for fuzzy faculty-name resolution, ambiguous tokens, or PDF/image extraction.
   - Preview returns a complete **Validation Report** (unmapped tokens, missing faculty, room/faculty clashes) before committing a `TimetableVersion`.

---

## 5. Database & Environment Rules

- **Database**: Neon PostgreSQL (`DATABASE_URL` in `.env`, SSL required). No local SQLite files in production/dev.
- **Ports**: Backend `8008`, Frontend `5174`.
- **Super Admin**: `SUPER_ADMIN_EMAIL`, `SUPER_ADMIN_PASSWORD`, `SUPER_ADMIN_NAME` loaded from `.env` via `app/core/config.py`.
