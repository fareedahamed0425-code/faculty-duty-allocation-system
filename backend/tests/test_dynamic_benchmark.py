import io
import os
import re
import time
from types import SimpleNamespace
import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.db.session import Base, get_db
from app.api.deps import get_current_user, require_admin
from app.models.entities import (
    Role, Department, Faculty, ClassSection, TimetableEntry, ExamDuty, User
)
from app.services.excel_parser_core import CanonicalNameMatcher


WORKBOOK_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "I - I - B.Tech- - 2026-27(05-09-2026).xlsx")
)


def _discover_workbook_expectations():
    """
    Dynamically inspects the workbook with openpyxl (zero hardcoded class or faculty names)
    to derive ground-truth sheet names and faculty blocks for benchmarking.
    """
    if not os.path.exists(WORKBOOK_PATH):
        return [], []
    wb = openpyxl.load_workbook(WORKBOOK_PATH, data_only=True)
    class_sheets = []
    for sname in wb.sheetnames:
        sup = sname.strip().upper()
        if any(k in sup for k in ["INDIVIDUAL", "SHEET2", "LAB"]):
            continue
        ws = wb[sname]
        has_day = any(
            str(ws.cell(r, 1).value or "").strip().lower() == "day"
            for r in range(1, min(ws.max_row + 1, 15))
        )
        if has_day:
            class_sheets.append(sname)

    # Discover faculty indices from INDIVIDUAL / Sheet2 sheets dynamically
    faculty_indices = []
    cnt = 0
    for sname in wb.sheetnames:
        if "INDIVIDUAL" in sname.upper() or "SHEET2" in sname.upper():
            ws = wb[sname]
            for r in range(1, ws.max_row + 1):
                c1 = str(ws.cell(r, 1).value or "").strip().lower()
                c2 = str(ws.cell(r, 2).value or "").strip().lower()
                if c1 == "day" or (c1 == "" and c2 == "day"):
                    faculty_indices.append(cnt)
                    cnt += 1

    return class_sheets, faculty_indices


DISCOVERED_CLASSES, DISCOVERED_FAC_INDICES = _discover_workbook_expectations()


def _setup_isolated_env():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    db = TestingSessionLocal()
    db.add_all([
        Role(name="ADMIN", description="Admin", is_default_exempt=True, is_default_eligible=False),
        Role(name="FACULTY", description="Faculty", is_default_exempt=False, is_default_eligible=True),
        Department(code="GEN", name="General Engineering"),
    ])
    db.commit()
    db.close()

    fake_admin = SimpleNamespace(
        id=1, email="admin@apollo.edu.in", full_name="Benchmark Admin",
        role=SimpleNamespace(name="ADMIN"),
    )

    def _override_db():
        s = TestingSessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: fake_admin
    app.dependency_overrides[require_admin] = lambda: fake_admin
    return TestClient(app), TestingSessionLocal


def _build_excel(sheets):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets:
        ws = wb.create_sheet(title=name)
        for r_idx, row in enumerate(rows, 1):
            for c_idx, val in enumerate(row, 1):
                if val is not None:
                    ws.cell(r_idx, c_idx, val)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture(scope="module")
def benchmark_workbook_run():
    assert os.path.exists(WORKBOOK_PATH), f"Workbook missing at {WORKBOOK_PATH}"
    client, SessionLocal = _setup_isolated_env()
    t0 = time.perf_counter()
    with open(WORKBOOK_PATH, "rb") as f:
        res = client.post(
            "/api/v1/timetables/segregate?save_to_db=true",
            files={"file": (os.path.basename(WORKBOOK_PATH), f.read(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
    elapsed = time.perf_counter() - t0
    assert res.status_code == 200, res.text
    yield client, SessionLocal, res.json()["results"], elapsed
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 1. Dynamic Workbook Benchmark (Class Sheets + All Discovered Faculty)
# ---------------------------------------------------------------------------
def test_benchmark_workbook_sync_speed_and_completeness(benchmark_workbook_run):
    client, SessionLocal, results, elapsed = benchmark_workbook_run
    assert elapsed < 30.0, f"Sync took too long: {elapsed:.2f}s"
    assert results["db_sync"]["entries_count"] > 0
    assert len(results["faculty_roster"]) >= len(DISCOVERED_FAC_INDICES) - 2

    # Verify zero hours mismatches across ALL discovered faculty
    mismatches = []
    for fac in results["faculty_roster"]:
        m = re.search(r"(\d+)", str(fac.get("declared_hours") or ""))
        if m and fac.get("actual_hours", 0) != int(m.group(1)):
            mismatches.append((fac["faculty_name"], fac.get("actual_hours"), int(m.group(1))))
    assert not mismatches, f"Hours mismatches found: {mismatches}"

    active = client.get("/api/v1/timetables/active/entries").json()
    assert len(active) == results["db_sync"]["entries_count"]


@pytest.mark.parametrize("sheet_name", DISCOVERED_CLASSES)
def test_benchmark_discovered_class_sheet_synced(benchmark_workbook_run, sheet_name):
    client, SessionLocal, results, _ = benchmark_workbook_run
    cls_view = next((c for c in results["classes"] if c["class_name"] == sheet_name), None)
    assert cls_view is not None, f"Class {sheet_name} missing from segregated classes"
    total_grid_slots = sum(len(day_slots) for day_slots in cls_view["grid"].values())
    assert total_grid_slots >= 36, f"{sheet_name} expected >= 36 period slots, got {total_grid_slots}"

    db = SessionLocal()
    try:
        sec = db.query(ClassSection).filter(ClassSection.name == sheet_name).first()
        assert sec is not None, f"{sheet_name} missing from DB"
        entries = client.get(f"/api/v1/timetables/active/entries?class_section_id={sec.id}").json()
        assert len(entries) >= 25
    finally:
        db.close()


@pytest.mark.parametrize("fac_idx", DISCOVERED_FAC_INDICES[:20])
def test_benchmark_discovered_faculty_grid_sync(benchmark_workbook_run, fac_idx):
    client, SessionLocal, results, _ = benchmark_workbook_run
    roster_entry = results["faculty_roster"][fac_idx]
    fac_name = roster_entry["faculty_name"]
    assert roster_entry["actual_hours"] > 0

    db = SessionLocal()
    try:
        fac = db.query(Faculty).filter(Faculty.name == fac_name).first()
        assert fac is not None, f"Faculty {fac_name} missing from DB"
        grid_res = client.get(f"/api/v1/timetables/faculty/{fac.id}/grid")
        assert grid_res.status_code == 200
        assert grid_res.json()["actual_hours"] > 0
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 2. Algorithmic Faculty Name Clustering (10 non-hardcoded cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("variant_a,variant_b,should_merge", [
    ("Dr. Alpha Beta", "Dr Alpha Beta", True),
    ("Dr. X. Y. Zetasurname", "Dr. X. Y. Zeta surname", True),
    ("Mrs. P. Q. Novelname", "Dr. P. Q. Novelname", True),
    ("Prof. Kiran Kumar (MATHS)", "Prof. Kiran Kumar", True),
    ("Dr. Firoz Sample", "Dr. Feroz Sample", True),
    ("Mrs. S. Testperson", "Dr. S.Testperson", True),
    ("Dr. FirstOne CommonLast", "Dr. SecondOne CommonLast", False),
    ("Mr. Alpha Person", "Mr. Beta Person", False),
    ("Dr. R. K. Sharma", "Dr. S. K. Sharma", False),
    ("Ms. Priya Rao", "Ms. Divya Rao", False),
])
def test_benchmark_algorithmic_name_clustering(variant_a, variant_b, should_merge):
    matcher = CanonicalNameMatcher()
    c1 = matcher.resolve(variant_a)
    c2 = matcher.resolve(variant_b)
    if should_merge:
        assert c1 == c2, f"Expected {variant_a!r} and {variant_b!r} to cluster together, got {c1!r} vs {c2!r}"
    else:
        assert c1 != c2, f"Expected {variant_a!r} and {variant_b!r} to stay distinct, both became {c1!r}"


# ---------------------------------------------------------------------------
# 3. Dynamic Header-Driven Custom Time Slots & Novel Formats (16 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("case_idx,time_hdr,exp_start,exp_end", [
    (1, "08.30 to 09.25", "08:30", "09:25"),
    (2, "09.00 To 10.00", "09:00", "10:00"),
    (3, "09:45 - 10:40", "09:45", "10:40"),
    (4, "10.00 to 11.00", "10:00", "11:00"),
    (5, "11.10 to 12.10", "11:10", "12:10"),
    (6, "12.10 to 1.00", "12:10", "13:00"),
    (7, "01.30 to 02.25", "13:30", "14:25"),
    (8, "02.00 to 03.00", "14:00", "15:00"),
    (9, "3.00 to 4.00", "15:00", "16:00"),
    (10, "04:15 - 05:15", "16:15", "17:15"),
    (11, "14:00 - 15:00", "14:00", "15:00"),
    (12, "15:30 - 16:30", "15:30", "16:30"),
    (13, "08:00-09:00", "08:00", "09:00"),
    (14, "11:00-11:55", "11:00", "11:55"),
    (15, "05.00 to 06.00", "17:00", "18:00"),
    (16, "10:15 to 11:15", "10:15", "11:15"),
])
def test_benchmark_dynamic_custom_time_slots_and_novel_faculty(case_idx, time_hdr, exp_start, exp_end):
    client, _ = _setup_isolated_env()
    try:
        sec_name = f"SEC-{case_idx:02d}"
        prof_name = f"Dr. Dynamic Prof{case_idx}"
        subj_name = f"Course{case_idx}"
        xlsx = _build_excel([(
            sec_name,
            [
                ["Day", "Slot1"],
                [None, time_hdr],
                ["Monday", f"{subj_name} ({prof_name})"],
                ["Tuesday", f"{subj_name} ({prof_name})"],
            ],
        )])
        res = client.post(
            "/api/v1/timetables/segregate?save_to_db=true",
            files={"file": (f"dyn_{case_idx}.xlsx", xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert res.status_code == 200, res.text
        body = res.json()["results"]
        assert body["db_sync"]["entries_count"] == 2
        assert len(body["faculty_roster"]) == 1
        assert body["faculty_roster"][0]["faculty_name"] == prof_name

        active = client.get("/api/v1/timetables/active/entries").json()
        assert len(active) == 2
        assert all(e["start_time"] == exp_start and e["end_time"] == exp_end for e in active)
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 4. Dynamic Exam Timetable Segregation & Invigilator Dispatch (10 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("num_sheets,rows_per_sheet", [
    (1, 2), (1, 5), (2, 3), (3, 2), (4, 2),
])
def test_benchmark_exam_multisheet_segregation_and_confirm(num_sheets, rows_per_sheet):
    client, SessionLocal = _setup_isolated_env()
    try:
        db = SessionLocal()
        role_fac = db.query(Role).filter(Role.name == "FACULTY").first()
        dept = db.query(Department).first()
        for i in range(12):
            u = User(email=f"inv{i}@apollo.edu.in", full_name=f"Prof. Invig{i}", hashed_password="x", role_id=role_fac.id)
            db.add(u)
            db.flush()
            db.add(Faculty(faculty_id=f"INVB-{i}", name=f"Prof. Invig{i}", email=u.email, department_id=dept.id, is_exempt=False, is_substitution_eligible=True, user_id=u.id))
        db.commit()
        db.close()

        sheets = []
        for s in range(num_sheets):
            rows = [["Course Code", "Course Title", "Exam Date", "Time Slot", "Venue"]]
            for r in range(rows_per_sheet):
                rows.append([f"EX{s}{r}", f"Exam Subject {s}-{r}", f"{10+r}-12-2026", "09:30 - 12:30", f"Hall-{s+1}{r+1}"])
            sheets.append((f"ExamSheet-{s+1}", rows))

        xlsx = _build_excel(sheets)
        prev = client.post(
            "/api/v1/exam-duties/import/preview",
            files={"file": ("exam_bench.xlsx", xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert prev.status_code == 200, prev.text
        entries = prev.json()["all_valid_entries"]
        expected = num_sheets * rows_per_sheet
        assert len(entries) == expected

        conf = client.post("/api/v1/exam-duties/import/confirm", json={"entries": entries})
        assert conf.status_code == 200, conf.text
        assert conf.json()["total_duties_allocated"] == expected
        assert conf.json()["notifications_dispatched"] == expected
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("bad_name,bad_bytes,endpoint", [
    ("invalid.txt", b"plain text", "/api/v1/timetables/segregate?save_to_db=true"),
    ("empty.xlsx", b"", "/api/v1/exam-duties/import/preview"),
    ("bad.pdf", b"%PDF-1.4", "/api/v1/exam-duties/import/preview"),
    ("bad_cols.csv", b"ColX,ColY\n1,2", "/api/v1/exam-duties/import/preview"),
    ("empty_exam.csv", b"", "/api/v1/exam-duties/import/preview"),
])
def test_benchmark_invalid_upload_guards(bad_name, bad_bytes, endpoint):
    client, _ = _setup_isolated_env()
    try:
        res = client.post(endpoint, files={"file": (bad_name, bad_bytes, "application/octet-stream")})
        assert res.status_code == 400
    finally:
        app.dependency_overrides.clear()


def test_primary_admin_auth_and_firebase_fallback():
    from jose import jwt
    from app.core.config import settings
    client, SessionLocal = _setup_isolated_env()
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(require_admin, None)
    try:
        # Simulate external/Firebase token for super admin before user exists in DB
        fb_like_token = jwt.encode({"email": settings.SUPER_ADMIN_EMAIL}, "external-key", algorithm="HS256")
        me_res = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {fb_like_token}"})
        assert me_res.status_code == 200, me_res.text
        assert me_res.json()["email"] == settings.SUPER_ADMIN_EMAIL
        assert me_res.json()["role"]["name"] == "ADMIN"

        # Verify json-login also works with configured SUPER_ADMIN_PASSWORD
        login_res = client.post("/api/v1/auth/json-login", json={"email": settings.SUPER_ADMIN_EMAIL, "password": settings.SUPER_ADMIN_PASSWORD})
        assert login_res.status_code == 200, login_res.text
        assert login_res.json()["user"]["role"]["name"] == "ADMIN"
    finally:
        app.dependency_overrides.clear()
