# Apollo University — Full Rebuild Specification (`REBUILD_SPEC.md`)

> Consolidated blueprint for rebuilding the frontend in **Next.js (App Router + TypeScript + Tailwind CSS)** backed by the **FastAPI + Neon PostgreSQL** API (`http://localhost:8008/api/v1`).

---

## 1. Environment & Infrastructure
- **Database**: Neon PostgreSQL (`DATABASE_URL` in `.env`, `sslmode=require&channel_binding=require`) with DoH IPv4 fallback in `backend/app/db/session.py`.
- **Super Admin (`.env`)**: `SUPER_ADMIN_EMAIL=admin@apollouniversity.edu.in`, `SUPER_ADMIN_PASSWORD=Admin@123`, `SUPER_ADMIN_NAME=Apollo Super Administrator`.
- **Ports**: FastAPI Backend `8008`, Next.js Frontend `5174` (with `/api/v1/*` rewrite proxy to `http://localhost:8008/api/v1/*`).
- **Auth**: Dual-supported JWT (`POST /api/v1/auth/json-login` + Firebase `POST /api/v1/users/sync-firebase`). `auth_token` stored in `localStorage` and attached via `Authorization: Bearer <token>`.

---

## 2. Database Schema (19 Tables in Neon PostgreSQL)
1. `roles` — 8 institutional roles (`ADMIN`, `DEAN`, `HOD`, `PC`, `COMMITTEE_MEMBER`, `INTERNAL_MEMBERS`, `FACULTY`, `ADDITIONAL_MEMBERS`).
2. `users` — Auth accounts (`email`, `hashed_password`, `full_name`, `role_id`, `is_active`).
3. `departments` — 6 approved departments (`AIDS`, `AIML`, `CSE`, `CS`, `CC`, `AIHC`).
4. `faculty` — Faculty profiles (`1:1` unique `user_id`, `faculty_id`, `department_id`, `designation`, `is_exempt`, `is_substitution_eligible`, `max_weekly_substitutions`, `target_workload_hours`, `declared_workload_hours`, `subject_expertise`).
5. `rooms` — Master rooms/labs/halls (`CLASSROOM`, `LAB`, `HALL`, `GROUND`).
6. `subjects` — Course catalog (`code`, `name`, `acronym`, `subject_type`, unique `(code, department_id)`).
7. `class_sections` — Sections (`name`, `department_id`, `academic_year`, `semester`, `year_level`, `room_id`, `class_teacher_id`, unique `(name, academic_year, semester)`).
8. `timetable_periods` — Fixed 6-period schedule (`P1..P6` for `year_level` 1–4: `09:00-10:00`, `10:00-11:00`, `11:10-12:10`, `12:10-13:00`, `14:00-15:00`, `15:00-16:00`).
9. `timetable_versions` — Versioned timetables (`is_active`, `academic_year`, `semester`).
10. `timetable_entries` — Slots (`timetable_version_id`, `faculty_id`, `co_faculty_id`, `class_section_id`, `subject_id`, `day_of_week` 0–5, `period_id`, `start_time`, `end_time`, `room_id`, `room_number`, `entry_type`).
11. `timetable_entry_faculty` — Multi-faculty junction (`PRIMARY`, `CO_FACULTY`, `LAB_ASSISTANT`).
12. `absences` — Single/multi-day & partial-day leaves.
13. `substitution_requirements` — Period slots needing coverage from absences.
14. `substitution_duties` — Allocated duties + audit snapshots.
15. `academic_holidays` — Non-working holidays.
16. `exam_duties` — Exam invigilation assignments (`exam_name`, `course_code`, `course_name`, `date`, `reporting_time`, `exam_start_time`, `exam_end_time`, `venue`, `room_id`, `assigned_faculty_id`, `role_type`, `status`).
17. `system_rules` — Live configurable constraints (`rule_2_daily_limit=2`, `rule_3_weekly_cap=4`, etc.).
18. `audit_logs` — Immutable event trail.
19. `notifications` — Real-time user alerts + acknowledgement metadata.

---

## 3. Core Backend API Endpoints (`/api/v1`)
- **Auth**: `POST /auth/json-login`, `GET /auth/me`, `POST /users/sync-firebase`
- **Timetables**: `POST /timetables/upload-and-parse`, `POST /timetables/segregate?save_to_db=&download=`, `POST /timetables/import/preview`, `POST /timetables/import/confirm`, `GET /timetables/active/entries`, `GET /timetables/hierarchy`, `GET /timetables/labs/grid`, `GET /timetables/faculty/{id}/grid`, `GET /timetables/versions`
- **Absences & Substitutions**: `GET/POST /absences`, `GET /substitutions/requirements`, `POST /substitutions/requirements/{id}/allocate`, `POST /substitutions/requirements/batch-allocate`, `POST /substitutions/requirements/{id}/override`, `GET /substitutions/duties`
- **Exam Duties**: `GET /exam-duties`, `POST /exam-duties`, `POST /exam-duties/dynamic-allocate`, `PATCH /exam-duties/{id}/acknowledge`, `DELETE /exam-duties/{id}`, `GET /exam-duties/template/csv`, `POST /exam-duties/import/preview`, `POST /exam-duties/import/confirm`
- **Faculty, Rules, Holidays, Users, Reports, Audit, Notifications**: `/faculty`, `/system-rules`, `/academic-calendar/holidays`, `/users`, `/reports/*`, `/audit`, `/notifications`

---

## 4. Next.js Application Pages
1. `/login` — Sign-in page (`admin@apollouniversity.edu.in` / `Admin@123` or Firebase).
2. `/dashboard` — Role-aware overview (Admin/Dean/HOD/Faculty).
3. `/upload-timetable` — Master Excel/CSV upload, 6-period Class/Faculty/Lab preview, clash report, DB sync, & Segregated Excel download.
4. `/timetables` — Active timetable explorer by Class, Faculty, or Lab/Room.
5. `/exam-duties` — Dedicated Exam Duties page: schedule table, manual/dynamic allocation, bulk CSV/Excel import wizard, and faculty acknowledgement.
6. `/absences` — Leave reporting (single/multi-day) & absence history.
7. `/substitutions` — Pending requirements, candidate eligibility/rejection breakdown (Rules 1–7), auto-allocate, batch-allocate, and manual override.
8. `/faculty` — Faculty directory, exemptions, workload hours, and expertise.
9. `/rules` — Live `SystemRule`s & `AcademicHoliday`s configuration.
10. `/users` — User & role management.
11. `/reports` & `/audit` — Utilization reports & audit trail.
