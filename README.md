# 🏛️ The Apollo University — Intelligent Faculty Duty Allocation & Timetable System

<div align="center">

[![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![React](https://img.shields.io/badge/React-19-61DAFB?style=for-the-badge&logo=react&logoColor=black)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.0%2B-3178C6?style=for-the-badge&logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Vite](https://img.shields.io/badge/Vite-8.0%2B-646CFF?style=for-the-badge&logo=vite&logoColor=white)](https://vitejs.dev/)
[![TailwindCSS](https://img.shields.io/badge/Tailwind_CSS-4.0-38B2AC?style=for-the-badge&logo=tailwind-css&logoColor=white)](https://tailwindcss.com/)
[![Neon Postgres](https://img.shields.io/badge/Neon_PostgreSQL-Serverless-00E599?style=for-the-badge&logo=postgresql&logoColor=black)](https://neon.tech/)
[![License](https://img.shields.io/badge/License-MIT-green.svg?style=for-the-badge)](LICENSE)

<br/>

**A production-grade, constraint-aware, multi-tiered institutional scheduling, faculty duty substitution, and role governance platform engineered for higher education institutions.**

[Admin Guide](ADMIN_GUIDE.md) • [Live Features](#-core-capabilities) • [System Architecture](#-system-architecture) • [Database Design](#-neon-postgresql-cloud-database) • [Getting Started](#-getting-started) • [Default Accounts](#-institutional-seed-credentials)

</div>

---

## 🌟 Overview

**The Apollo University Faculty Duty Allocation System** automates and optimizes university-wide academic scheduling. It eliminates manual timetable conflicts, chaotic leave coverage, and faculty burnout by enforcing strict institutional policies through a **deterministic 7-step constraint satisfaction engine** paired with **live operational intelligence**.

All operational data is persisted in **Neon Cloud PostgreSQL**, offering serverless database branching, real-time autoscaling, and relational integrity.

---

## 🚀 Core Capabilities

### ⚖️ 1. Deterministic 7-Rule Fairness Engine
The automated allocation engine solves substitution requirements using a strict 7-level constraint hierarchy:
1. **Rule 1 (Slot Conflict):** Verified that the candidate has zero regular classes or prior duties during the target lecture slot.
2. **Rule 2 (Daily Workload Cap):** Faculty with $\ge 2$ regular lectures on that day are protected from additional duties.
3. **Rule 3 (Weekly Substitution Cap):** Enforces a strict maximum of **4 substitution duties per week** per faculty member.
4. **Rule 4 (Role-Based Exemption):** Deans, HODs, Program Coordinators, and Committee Chairs are automatically exempted from routine class substitutions.
5. **Rule 5 (Department & Subject Affinity):** Prioritizes available professors from the same department (+50 pts) and subject domain (+30 pts).
6. **Rule 6 (Daily Duty Spacing):** Prioritizes faculty who currently have zero scheduled duties on the target day (+20 pts).
7. **Rule 7 (Fairness Equalizer):** Prioritizes candidates with the fewest cumulative weekly substitutions ($0 \text{ duties} > 1 \text{ duty} > 2 \text{ duties}$).

---

### 👥 2. User Registry & Role Governance
* **Multi-Role Assignment:** Assign and change user roles across **ADMIN**, **FACULTY**, **DEAN**, **PC** (Program Coordinator), **INTERNAL_MEMBERS**, and **ADDITIONAL_MEMBERS**.
* **Department Affiliation:** Inline re-assignment across academic departments (AIDS, AIML, CSE, CS, CC, AIHC).
* **Automatic Rule Synchronization:** Toggling role assignments instantly updates Rule 4 exemption and Rule 7 substitution eligibility flags across the live database.
* **Faculty Directory:** Detailed profile inspection including designation, official email, phone, weekly duty counters, and timetable schedules.

---

### 🗓️ 3. Absence Management & Instant Class Substitution
* **Single & Multi-Day Leave Filing:** Record Casual Leave (CL), Medical Leave (ML), On Duty (OD), or Emergency Leaves.
* **Automatic Class Identification:** The engine maps all timetable periods affected across the absent faculty's schedule.
* **1-Click Auto-Allocation:** Evaluates all eligible substitute professors and dispatches assignments with zero clashes in $<100\text{ms}$.
* **Manual Override Support:** Administrators and leadership can manually select candidates from a ranked eligibility leaderboard with full violation audit logs.

---

### 📝 4. Exam Invigilation Management
* **Exam Duty Scheduling:** Assign faculty to invigilation roles (*Room Invigilator*, *Hall Supervisor*, *Flying Squad*).
* **Venue & Timing Management:** Configure examination titles, course codes, halls (e.g. *Exam Hall B-204*), dates, reporting times, and exam durations.
* **Invigilator Alerts:** Dispatches notification cards directly to the assigned faculty member's portal.

---

### 📅 5. Academic Calendar & Holiday Controls
* **Holiday Governance:** Register national, state, and institutional holidays.
* **Timetable Freeze:** Automatically suspends routine class substitutions and exam scheduling during approved holidays.

---

### 🤖 6. AI Scheduling Advisor & Decoupled Document Ingestion
* **Contextual User Guide:** Guides faculty, coordinators, Deans, and Admins through portal operations with plain-language step-by-step instructions (`nvidia/nemotron-3-ultra-550b-a55b`).
* **Dedicated Table Detection (`nvidia/nemotron-3.5-parse`):** Isolated table boundary and grid detection for uploaded PDFs and images via `POST /api/v1/timetables/upload-and-parse`.
* **Hierarchical Merge-Aware Excel Parser:** Detects all sheets and stacked timetable blocks (`Class Sections`, `INDIVIDUAL`, `labs & sports`), preserves merged lab spans, and resolves subject/faculty legends without row shifting.
* **Live Database Grounding:** Queries real-time PostgreSQL/SQLite tables to report current absences, unallocated classes, active faculty counts, and weekly workload quotas.

---

### 📊 7. Interactive Timetable Grid & Workload Analytics
* **Weekly Matrix View:** Real-time timetable grid filterable by department, class section (e.g. *CSE-A Year 3*), and individual faculty.
* **Visual Clash Detection:** Color-coded period cards (blue = regular lecture, green = substituted duty, clear = free period).
* **Workload Distribution Charts:** Visual representation of weekly substitutions per faculty to guarantee equity.

---

## 🏗️ System Architecture

```mermaid
graph TD
    A[React 19 + TypeScript Frontend] -->|REST API / JWT Auth| B[FastAPI Gateway :8000]
    B --> C[7-Rule Deterministic Allocation Engine]
    B --> D[AI Scheduling & Operational Advisor]
    B --> E[User & Role Governance Service]
    B --> F[Absence & Exam Duty Service]
    C --> G[SQLAlchemy 2.0 ORM]
    D --> G
    E --> G
    F --> G
    G --> H[(Neon Cloud PostgreSQL)]
```

---

## 🗄️ Neon PostgreSQL Cloud Database

The system is configured to persist all institutional records on **Neon Serverless PostgreSQL**:

```
postgresql://<username>:<password>@<neon_subdomain>.aws.neon.tech/<dbname>?sslmode=require
```

### Relational Schema (16 Tables)
1. **`roles`**: System permission tiers (ADMIN, FACULTY, DEAN, PC, INTERNAL_MEMBERS, ADDITIONAL_MEMBERS).
2. **`users`**: Institutional user accounts with bcrypt-hashed credentials and role links.
3. **`departments`**: Academic divisions (AIDS, AIML, CSE, CS, CC, AIHC).
4. **`subjects`**: Course catalog with credits and department associations.
5. **`class_sections`**: Student cohorts and batches across academic years.
6. **`faculty`**: Faculty profiles, designations, subject expertise, weekly duty counters, and exemption flags.
7. **`timetable_versions`**: Active semester timetable versions with freeze status.
8. **`timetable_entries`**: Scheduled weekly lecture slots (day, start time, end time, room, faculty).
9. **`absences`**: Leave records with dates, reasons, and status tracking.
10. **`substitution_requirements`**: Uncovered class requirements generated from absences.
11. **`substitution_duties`**: Assigned substitute duties with candidate ranking score and allocation method.
12. **`academic_holidays`**: Institutional holidays and calendar pauses.
13. **`exam_duties`**: Invigilation duty assignments with hall, role, and reporting times.
14. **`system_rules`**: Configurable institutional constraints (weekly cap, daily regular class cap).
15. **`audit_logs`**: Immutable audit logs of all duty assignments, overrides, and role changes.
16. **`notifications`**: In-app notifications dispatched to faculty and administrators.

---

## 🛠️ Tech Stack

| Layer | Technology | Description |
| :--- | :--- | :--- |
| **Frontend** | React 19, TypeScript, Vite 8, Tailwind CSS 4 | Responsive UI with real-time state management |
| **Icons & UI** | Lucide React | Clean, modern iconography |
| **Backend API** | FastAPI (Python 3.10+ / 3.13), Pydantic v2 | High-performance asynchronous REST API |
| **Database** | Neon Cloud PostgreSQL, SQLAlchemy 2.0 | Serverless PostgreSQL with connection pooling |
| **Security** | OAuth2 Password Bearer, JWT, Passlib (Bcrypt) | Token-based authentication and role authorization |
| **Testing** | Pytest, AnyIO | Complete automated test coverage |

---

## 💻 How to Run This Project

### Prerequisites
* **Python 3.10+** (Tested on Python 3.13)
* **Node.js 18+** & **npm**
* **Git**
* *(Optional)* **Docker & Docker Compose** for containerized deployment

---

### 1. Clone the Repository
```bash
git clone https://github.com/fareedahamed0425-code/faculty-duty-allocation-system.git
cd faculty-duty-allocation-system
```

---

### 2. Environment Configuration
Copy `.env.example` to `.env`:
```bash
# Windows (PowerShell)
Copy-Item .env.example .env

# Linux / macOS
cp .env.example .env
```

Update `.env` with your database, JWT secret, and NVIDIA AI model settings:
```env
# Database (SQLite for quick local run, or Neon PostgreSQL URL)
DATABASE_URL=sqlite:///./faculty_scheduler.db
# DATABASE_URL=postgresql://<username>:<password>@<neon_host>/<dbname>?sslmode=require

SECRET_KEY=your_production_grade_secret_jwt_key
PORT=8008
VITE_API_URL=http://localhost:8008/api/v1

# Dedicated Single-Responsibility NVIDIA AI Models
NVIDIA_API_KEY=your_nvidia_api_key_here
NVIDIA_MODEL=nvidia/nemotron-3-ultra-550b-a55b
NVIDIA_TABLE_PARSE_MODEL=nvidia/nemotron-3.5-parse
NVIDIA_INVOKE_URL=https://integrate.api.nvidia.com/v1/chat/completions
```

---

### 3. Install Dependencies

**Backend (Python):**
```bash
python -m venv .venv

# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
source .venv/bin/activate

pip install -r backend/requirements.txt
```

**Frontend (Node.js):**
```bash
cd frontend
npm install
cd ..
```

---

### 4. Run Locally

#### Option A: 1-Command Unified Launcher (Recommended)
Starts both the FastAPI backend (port `8008`) and Vite React frontend (port `5174`) together:
```bash
python run_app.py
```

#### Option B: Standalone Servers (Two Terminals)

**Terminal 1 — Backend:**
```bash
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8008 --reload
```

**Terminal 2 — Frontend:**
```bash
cd frontend
npm run dev
```

Once running, open:
* **Frontend Application:** `http://localhost:5174`
* **Backend API:** `http://localhost:8008/api/v1`
* **FastAPI Swagger Docs:** `http://localhost:8008/docs`
* **API Health Check:** `http://localhost:8008/api/v1/health`

#### Option C: Docker Compose
```bash
docker compose up --build
```
* **Frontend (Nginx):** `http://localhost:3000`
* **Backend API:** `http://localhost:8000`

---

## 🔑 Institutional Administrator Credentials

Initial default login credentials:

| Role | Email | Password | Access Level |
| :--- | :--- | :--- | :--- |
| **⚙️ ADMIN** | `admin@apollouniversity.edu.in` | `Apollo@2026` | Full System & Governance Access |

> **Note:** You can register new faculty and assign roles directly via the **User Management** & **Faculty Directory** portals in the Admin dashboard.

---

## 🧪 Testing & Verification

Run the backend test suite (including allocation rules, multi-sheet workbook parsing, and `nemotron-3.5-parse` pipeline isolation tests):
```bash
# Windows (PowerShell)
$env:PYTHONPATH="backend"; pytest backend/tests -v

# Linux / macOS
PYTHONPATH=backend pytest backend/tests -v
```

Verify frontend TypeScript compilation, linting, and production bundle:
```bash
cd frontend
npm run lint
npm run build
```

---

## 📜 License

Distributed under the **MIT License**. See [`LICENSE`](LICENSE) for details.

<div align="center">
  <sub>The Apollo University — Advancing Excellence in Academic Governance.</sub>
</div>
