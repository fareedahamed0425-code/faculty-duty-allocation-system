import io
import re
import uuid
import openpyxl
import pandas as pd
from typing import Dict, List, Any, Optional, Tuple
from sqlalchemy.orm import Session
from app.models.entities import (
    Faculty,
    ClassSection,
    Subject,
    Department,
    TimetableVersion,
    TimetableEntry,
    TimetableEntryFaculty,
    TimetablePeriod,
    Room,
    AuditLog,
    User,
    Role
)
from app.core.security import get_password_hash
from app.services.timetable_segregator import run_full_segregation


def normalize_header(h: Any) -> str:
    if not h or pd.isna(h):
        return ""
    s = str(h).strip().lower()
    s = re.sub(r"[_\-\s\.\(\)\/]+", " ", s).strip()
    return s


def find_matched_column(columns: List[Any], aliases: List[str]) -> Optional[Any]:
    for col in columns:
        norm = normalize_header(col)
        for alias in aliases:
            if alias == norm or alias in norm:
                return col
    return None


def normalize_time_str(val: Any) -> Optional[str]:
    if pd.isna(val) or val is None:
        return None
    s = str(val).strip()
    m = re.search(r"(\d{1,2})[:.](\d{2})(?:[:.]\d{2})?\s*(AM|PM)?", s, re.IGNORECASE)
    if m:
        hh = int(m.group(1))
        mm = int(m.group(2))
        ampm = m.group(3)
        if ampm:
            ampm = ampm.upper()
            if ampm == "PM" and hh < 12:
                hh += 12
            elif ampm == "AM" and hh == 12:
                hh = 0
        elif 1 <= hh <= 6:
            # College daytime hours (1:00-6:00 without AM/PM) -> 13:00-18:00
            hh += 12
        return f"{hh:02d}:{mm:02d}"
    return None


def parse_time_slot(val: Any) -> Tuple[Optional[str], Optional[str]]:
    if pd.isna(val) or val is None:
        return None, None
    s = str(val).strip()
    parts = re.split(r"[-–—to]+", s, flags=re.IGNORECASE)
    if len(parts) >= 2:
        st = normalize_time_str(parts[0])
        et = normalize_time_str(parts[1])
        return st, et
    return None, None


def parse_day_to_int(day_val: Any) -> Optional[int]:
    if pd.isna(day_val) or day_val is None:
        return None
    s = str(day_val).strip().lower()
    day_map = {
        "monday": 0, "mon": 0, "m": 0, "0": 0,
        "tuesday": 1, "tue": 1, "tues": 1, "tu": 1, "1": 1,
        "wednesday": 2, "wed": 2, "w": 2, "2": 2,
        "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "th": 3, "3": 3,
        "friday": 4, "fri": 4, "f": 4, "4": 4,
        "saturday": 5, "sat": 5, "sa": 5, "s": 5, "5": 5,
        "sunday": 6, "sun": 6, "6": 6
    }
    return day_map.get(s)


def normalize_academic_year(class_name: str) -> Optional[int]:
    c_upper = str(class_name).upper().strip()
    if re.search(r'\b(?:IV|4TH|4)\b|^IV(?:\s*[-_]|\b)|IV\s*YEAR', c_upper):
        return 4
    if re.search(r'\b(?:III|3RD|3)\b|^III(?:\s*[-_]|\b)|III\s*YEAR', c_upper):
        return 3
    if re.search(r'\b(?:II|2ND|2)\b|^II(?:\s*[-_]|\b)|II\s*YEAR', c_upper):
        return 2
    if re.search(r'\b(?:I|1ST|1)\b|^I(?:\s*[-_]|\b)|I\s*YEAR', c_upper):
        return 1
    return 1


def normalize_course_code(course_val: Any) -> Optional[str]:
    if not course_val or pd.isna(course_val):
        return None
    upper = str(course_val).strip().upper()
    for code in ["AIDS", "AIML", "CSE", "ECE", "MECH", "CIVIL", "CS CC & HT", "CS", "CC", "AIHC"]:
        if re.search(r'\b' + re.escape(code) + r'\b', upper):
            return code
    if "DATA SCIENCE" in upper or "DATA" in upper:
        return "AIDS"
    if "MACHINE LEARNING" in upper or "AIML" in upper or "AI & ML" in upper or "AI&ML" in upper or "AI/ML" in upper:
        return "AIML"
    if "CYBER" in upper or "SECURITY" in upper:
        return "CS"
    if "CLOUD" in upper:
        return "CC"
    if "HEALTH" in upper or "MEDICAL" in upper or "AIHC" in upper:
        return "AIHC"
    if "COMPUTER SCIENCE" in upper or "CSE" in upper:
        return "CSE"
    return "CSE"


def parse_and_validate_timetable_file(
    db: Session,
    file_bytes: bytes,
    filename: str
) -> Dict[str, Any]:
    """
    Parses CSV or Excel file with multi-stage merge-aware WorkbookStructureExtractor,
    section-specific subject-faculty directory mapping, individual faculty matrix detection,
    and flat column fallback.
    """
    from app.services.excel_parser_core import WorkbookStructureExtractor

    if filename.endswith((".xlsx", ".xls")):
        try:
            parsed_wb = WorkbookStructureExtractor.parse_workbook(file_bytes)
            all_valid_entries = parsed_wb.get("all_valid_entries", [])
            classes_summary = parsed_wb.get("classes", [])
            unresolved = parsed_wb.get("unresolved_entries", [])
            ambiguous = parsed_wb.get("ambiguous_entries", [])

            # Format warnings for unresolved / ambiguous entries
            warnings = []
            for u in unresolved:
                warnings.append(f"Unresolved entry in {u['source_sheet']} on {u['day_name']} ({u['period_range']}): '{u['raw_token']}'")
            for a in ambiguous:
                warnings.append(f"Ambiguous entry in {a['source_sheet']} on {a['day_name']} ({a['period_range']}): '{a['raw_token']}'")

            return {
                "filename": filename,
                "total_rows": len(all_valid_entries) + len(unresolved) + len(ambiguous),
                "valid_rows_count": len(all_valid_entries),
                "resolved_entries_count": len(all_valid_entries),
                "unresolved_entries_count": len(unresolved),
                "ambiguous_entries_count": len(ambiguous),
                "error_count": 0,
                "warning_count": len(warnings),
                "conflict_count": 0,
                "errors": [],
                "warnings": warnings,
                "conflicts": [],
                "preview_entries": all_valid_entries[:50],
                "all_valid_entries": all_valid_entries,
                "classes": classes_summary,
                "faculties_count": parsed_wb.get("total_faculty", len(set(e.get("faculty_name") for e in all_valid_entries if e.get("faculty_name")))),
                "suggested_version_name": f"Institutional TT - {filename.replace('.xlsx', '').replace('.xls', '')}",
                "detected_academic_year": "2026-2027",
                "detected_semester": 1,
                "is_multi_sheet": True,
                "individual_faculties_count": len(parsed_wb.get("individual_faculties", []))
            }
        except Exception as e:
            # Fallback to flat table parser below if multi-stage workbook parser encounters an error
            pass

    # Flat CSV / Excel Table Parser
    try:
        if filename.endswith(".csv"):
            df = pd.read_csv(io.BytesIO(file_bytes))
        else:
            df = pd.read_excel(io.BytesIO(file_bytes))
    except Exception as e:
        return {
            "filename": filename,
            "total_rows": 0,
            "valid_rows_count": 0,
            "error_count": 1,
            "warning_count": 0,
            "conflict_count": 0,
            "errors": [f"Could not open file: {str(e)}"],
            "warnings": [],
            "conflicts": [],
            "preview_entries": [],
            "all_valid_entries": [],
            "suggested_version_name": filename,
            "detected_academic_year": "2026",
            "detected_semester": 1,
            "is_multi_sheet": False
        }

    columns = list(df.columns)
    col_map = {str(c).strip().lower(): c for c in columns}

    fac_col = None
    class_col = None
    sub_col = None
    day_col = None
    start_col = None
    end_col = None
    room_col = None
    combined_time_col = None

    for k, orig in col_map.items():
        if not fac_col and any(x in k for x in ["faculty", "teacher", "prof", "instructor"]):
            fac_col = orig
        elif not class_col and any(x in k for x in ["class", "section", "sec", "batch"]):
            class_col = orig
        elif not sub_col and any(x in k for x in ["subject", "course", "paper", "sub"]):
            sub_col = orig
        elif not day_col and any(x in k for x in ["day", "weekday"]):
            day_col = orig
        elif not start_col and ("start" in k or "from" in k) and "time" in k:
            start_col = orig
        elif not end_col and ("end" in k or "to" in k) and "time" in k:
            end_col = orig
        elif not combined_time_col and any(x in k for x in ["time", "slot", "period", "timing"]):
            combined_time_col = orig
        elif not room_col and any(x in k for x in ["room", "venue", "hall", "lab"]):
            room_col = orig

    missing_fields = []
    if not fac_col: missing_fields.append("Faculty")
    if not class_col: missing_fields.append("Class / Section")
    if not sub_col: missing_fields.append("Subject")
    if not day_col: missing_fields.append("Day")
    if not (start_col and end_col) and not combined_time_col: missing_fields.append("Time Slots")

    if missing_fields:
        return {
            "filename": filename,
            "total_rows": len(df),
            "valid_rows_count": 0,
            "error_count": 1,
            "warning_count": 0,
            "conflict_count": 0,
            "errors": [
                f"Could not identify required timetable columns in '{filename}'. "
                f"Missing: {', '.join(missing_fields)}. "
                f"Detected columns: {', '.join([str(c) for c in columns])}."
            ],
            "warnings": [],
            "conflicts": [],
            "preview_entries": [],
            "all_valid_entries": [],
            "suggested_version_name": filename,
            "detected_academic_year": "2026",
            "detected_semester": 1,
            "is_multi_sheet": False
        }

    parsed_rows: List[Dict[str, Any]] = []
    row_errors: List[str] = []
    day_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

    for idx, row in df.iterrows():
        row_num = idx + 2
        fac_val = str(row.get(fac_col, "") or "").strip()
        cls_val = str(row.get(class_col, "") or "").strip()
        sub_val = str(row.get(sub_col, "") or "").strip()
        day_raw = row.get(day_col, "")

        if not fac_val and not cls_val and not sub_val:
            continue

        day_int = parse_day_to_int(day_raw)
        if day_int is None:
            row_errors.append(f"Row {row_num}: Invalid day '{day_raw}'")
            continue

        if start_col and end_col:
            st = normalize_time_str(row.get(start_col))
            et = normalize_time_str(row.get(end_col))
        else:
            st, et = parse_time_slot(row.get(combined_time_col))

        if not st or not et:
            row_errors.append(f"Row {row_num}: Invalid time slot")
            continue

        room_val = str(row.get(room_col, "") or "").strip() if room_col else "Room 322"
        if not room_val or room_val.lower() == "nan":
            room_val = "Room 322"

        entry_type = "LAB" if "lab" in sub_val.lower() or "lab" in room_val.lower() else "THEORY"
        parsed_rows.append({
            "day_of_week": day_int,
            "day_name": day_names[day_int] if 0 <= day_int < len(day_names) else "Monday",
            "start_time": st,
            "end_time": et,
            "class_name": cls_val or "General",
            "subject_name": sub_val or "General Subject",
            "subject_code": f"SUB-{re.sub(r'[^A-Z0-9]', '', sub_val.upper())[:6] or 'GEN'}",
            "faculty_name": fac_val or "Assigned Faculty",
            "room_number": room_val,
            "entry_type": entry_type,
        })

    return {
        "filename": filename,
        "total_rows": len(df),
        "valid_rows_count": len(parsed_rows),
        "error_count": len(row_errors),
        "warning_count": 0,
        "conflict_count": 0,
        "errors": row_errors,
        "warnings": [],
        "conflicts": [],
        "preview_entries": parsed_rows[:50],
        "all_valid_entries": parsed_rows,
        "faculties_count": len(set(r["faculty_name"] for r in parsed_rows if r.get("faculty_name"))),
        "suggested_version_name": f"Institutional TT - {filename.replace('.csv', '').replace('.xlsx', '').replace('.xls', '')}",
        "detected_academic_year": "2026-2027",
        "detected_semester": 1,
        "is_multi_sheet": False
    }


def commit_timetable_version(
    db: Session,
    version_name: str,
    entries_data: List[Dict[str, Any]],
    academic_year: str = "2026-2027",
    semester: int = 1,
    activate_immediately: bool = True,
    created_by: str = "Admin"
) -> Dict[str, Any]:
    """
    Saves and creates a new immutable TimetableVersion with all valid entries.
    Batch-prepopulates any missing faculties, classes, and subjects in a single flush.
    """
    if activate_immediately:
        db.query(TimetableVersion).filter(TimetableVersion.is_active == True).update({"is_active": False})

    version = TimetableVersion(
        name=version_name,
        academic_year=academic_year,
        semester=semester,
        is_active=activate_immediately,
        created_by=created_by
    )
    db.add(version)
    db.flush()

    default_dept = db.query(Department).first()
    default_role = db.query(Role).filter(Role.name == "FACULTY").first()
    dept_map = {d.code.upper(): d for d in db.query(Department).all()}

    # Ensure standard TimetablePeriod rows exist so the normal Timetable Explorer grid renders
    if db.query(TimetablePeriod).count() == 0:
        default_periods = [
            TimetablePeriod(period_number=1, name="Period I", start_time="09:00", end_time="10:00", is_break=False, year_level=None),
            TimetablePeriod(period_number=2, name="Period II", start_time="10:00", end_time="11:00", is_break=False, year_level=None),
            TimetablePeriod(period_number=3, name="Break", start_time="11:00", end_time="11:10", is_break=True, year_level=None),
            TimetablePeriod(period_number=4, name="Period III", start_time="11:10", end_time="12:10", is_break=False, year_level=None),
            TimetablePeriod(period_number=5, name="Period IV", start_time="12:10", end_time="13:00", is_break=False, year_level=None),
            TimetablePeriod(period_number=6, name="Lunch", start_time="13:00", end_time="14:00", is_break=True, year_level=None),
            TimetablePeriod(period_number=7, name="Period V", start_time="14:00", end_time="15:00", is_break=False, year_level=None),
            TimetablePeriod(period_number=8, name="Period VI", start_time="15:00", end_time="16:00", is_break=False, year_level=None),
        ]
        db.add_all(default_periods)
        db.flush()

    def _resolve_dept_id(label: str) -> int:
        up = (label or "").upper()
        for code in ("AIDS", "AIML", "AIHC", "CC", "CS", "CSE"):
            if code in up and code in dept_map:
                return dept_map[code].id
        return default_dept.id if default_dept else 1

    fac_map = {f.name.lower(): f for f in db.query(Faculty).all()}
    cls_map = {c.name.upper(): c for c in db.query(ClassSection).all()}
    sub_map = {s.name.lower(): s for s in db.query(Subject).all()}
    sub_code_map = {s.code.upper(): s for s in db.query(Subject).all()}

    # 1. Pre-collect and create missing entities in bulk
    new_users = []
    new_faculties = []
    new_classes = []
    new_subjects = []

    # Pre-compute collision-safe FAC-NNN counter from existing faculty_id values
    max_fac_num = 0
    for existing_f in fac_map.values():
        m_num = re.search(r"(\d+)$", existing_f.faculty_id or "")
        if m_num:
            max_fac_num = max(max_fac_num, int(m_num.group(1)))

    def _next_fac_code() -> str:
        nonlocal max_fac_num
        max_fac_num += 1
        return f"FAC-{str(max_fac_num).zfill(3)}"

    # Cache rooms & periods for FK linkage
    room_map: Dict[str, Room] = {r.name.strip().upper(): r for r in db.query(Room).all()}
    period_rows = db.query(TimetablePeriod).all()
    period_by_yl_start: Dict[Tuple[int, str], TimetablePeriod] = {
        (p.year_level, p.start_time): p for p in period_rows
    }

    # Pre-compute password hash ONCE so creating 50+ faculty accounts is instantaneous
    default_pw_hash = get_password_hash("apollo123")

    for item in entries_data:
        c_name_hint = str(item.get("class_name") or "")
        inferred_dept_id = _resolve_dept_id(c_name_hint)

        f_name = str(item.get("faculty_name") or "").strip()
        if f_name and f_name.lower() not in fac_map:
            new_code = _next_fac_code()
            email_slug = "".join(c for c in f_name.lower() if c.isalnum())[:15]
            new_email = f"{email_slug or 'faculty'}.{new_code.lower()}@apollo.edu.in"
            u = User(
                email=new_email,
                full_name=f_name,
                hashed_password=default_pw_hash,
                role_id=default_role.id if default_role else 2
            )
            new_users.append(u)
            db.add(u)
            db.flush()

            f = Faculty(
                faculty_id=new_code,
                name=f_name,
                email=new_email,
                department_id=inferred_dept_id,
                designation="Assistant Professor",
                user_id=u.id
            )
            new_faculties.append(f)
            fac_map[f_name.lower()] = f
            db.add(f)

        r_name = str(item.get("room_number") or "Room 322").strip()
        r_key = r_name.upper()
        if r_key and r_key not in room_map:
            r_type = "LAB" if ("LAB" in r_key or "WORKSHOP" in r_key) else ("GROUND" if "SPORTS" in r_key else "CLASSROOM")
            rm = Room(name=r_name, room_type=r_type, department_id=inferred_dept_id)
            db.add(rm)
            room_map[r_key] = rm

        c_name = str(item.get("class_name") or "").strip()
        if c_name and c_name.upper() not in cls_map:
            rm_obj = room_map.get(r_key)
            c = ClassSection(
                name=c_name.upper(),
                department_id=inferred_dept_id,
                academic_year=academic_year,
                year_level=normalize_academic_year(c_name) or 1,
                semester=semester,
                capacity=60,
                default_room_no=r_name,
                room=rm_obj
            )
            new_classes.append(c)
            cls_map[c_name.upper()] = c
            db.add(c)

        s_name = str(item.get("subject_name") or "").strip()
        s_code = str(item.get("subject_code") or "").strip().upper()
        if s_code and s_code not in sub_code_map and s_name.lower() not in sub_map:
            s = Subject(
                code=s_code or f"SUB-{uuid.uuid4().hex[:6].upper()}",
                name=s_name or s_code or "General Subject",
                department_id=inferred_dept_id,
                acronym=item.get("acronym"),
                subject_type=str(item.get("entry_type") or "THEORY")
            )
            new_subjects.append(s)
            sub_map[s_name.lower()] = s
            sub_code_map[s.code.upper()] = s
            db.add(s)

    db.flush()

    # Re-index and ensure a neutral placeholder exists for unassigned general slots (e.g. Library/UE)
    has_unassigned = any(not str(item.get("faculty_name") or "").strip() for item in entries_data)
    unassigned_fac = fac_map.get("assigned faculty")
    if has_unassigned and not unassigned_fac:
        new_code = _next_fac_code()
        new_email = f"unassigned.{new_code.lower()}@apollo.edu.in"
        u_ph = User(
            email=new_email,
            full_name="Assigned Faculty",
            hashed_password=get_password_hash("apollo123"),
            role_id=default_role.id if default_role else 2
        )
        db.add(u_ph)
        db.flush()
        unassigned_fac = Faculty(
            faculty_id=new_code,
            name="Assigned Faculty",
            email=new_email,
            department_id=default_dept.id if default_dept else 1,
            designation="General / Unassigned",
            is_exempt=True,
            is_substitution_eligible=False,
            user_id=u_ph.id
        )
        db.add(unassigned_fac)
        db.flush()
        fac_map["assigned faculty"] = unassigned_fac

    fallback_fac = unassigned_fac or db.query(Faculty).first()
    fallback_cls = db.query(ClassSection).first()
    fallback_sub = db.query(Subject).first()

    # 2. Build entry objects
    entry_objs = []
    for item in entries_data:
        f_name = str(item.get("faculty_name") or "").strip()
        f_obj = fac_map.get(f_name.lower()) or fallback_fac
        f_id = f_obj.id if f_obj else 1

        co_f_name = str(item.get("co_faculty_name") or "").strip().lower()
        co_f_obj = fac_map.get(co_f_name)
        co_f_id = co_f_obj.id if co_f_obj else None

        c_name = str(item.get("class_name") or "").strip().upper()
        c_obj = cls_map.get(c_name) or fallback_cls
        c_id = c_obj.id if c_obj else 1

        s_code = str(item.get("subject_code") or "").strip().upper()
        s_name = str(item.get("subject_name") or "").strip().lower()
        s_obj = sub_code_map.get(s_code) or sub_map.get(s_name) or fallback_sub
        s_id = s_obj.id if s_obj else 1

        day_val = item.get("day_of_week", 0)
        if isinstance(day_val, str):
            day_val = parse_day_to_int(day_val) if parse_day_to_int(day_val) is not None else 0

        st_val = normalize_time_str(item.get("start_time")) or "09:00"
        et_val = normalize_time_str(item.get("end_time")) or "10:00"
        r_name = str(item.get("room_number") or "Room 322").strip()
        rm_obj = room_map.get(r_name.upper())
        yl = c_obj.year_level if c_obj and c_obj.year_level else 1
        p_obj = period_by_yl_start.get((yl, st_val)) or period_by_yl_start.get((1, st_val))

        entry = TimetableEntry(
            timetable_version_id=version.id,
            faculty_id=f_id,
            co_faculty_id=co_f_id,
            class_section_id=c_id,
            subject_id=s_id,
            day_of_week=int(day_val) if day_val is not None else 0,
            period_id=p_obj.id if p_obj else None,
            start_time=st_val,
            end_time=et_val,
            room_number=r_name,
            room_id=rm_obj.id if rm_obj else None,
            entry_type=str(item.get("entry_type") or "THEORY")
        )
        entry_objs.append(entry)

    db.add_all(entry_objs)
    db.flush()

    # Populate junction table for multi-faculty support
    fac_links = []
    for entry in entry_objs:
        if entry.faculty_id:
            fac_links.append(TimetableEntryFaculty(timetable_entry_id=entry.id, faculty_id=entry.faculty_id, role="PRIMARY"))
        if entry.co_faculty_id and entry.co_faculty_id != entry.faculty_id:
            fac_links.append(TimetableEntryFaculty(timetable_entry_id=entry.id, faculty_id=entry.co_faculty_id, role="CO_FACULTY"))
    if fac_links:
        db.add_all(fac_links)

    audit = AuditLog(
        event_type="TIMETABLE_VERSION_CREATED",
        actor_name=created_by,
        target_type="TIMETABLE_VERSION",
        target_id=version.id,
        details={
            "version_name": version_name,
            "total_entries": len(entries_data),
            "is_active": activate_immediately
        }
    )
    db.add(audit)
    db.commit()
    db.refresh(version)

    return {
        "success": True,
        "version_id": version.id,
        "version_name": version.name,
        "entries_count": len(entry_objs),
        "total_entries": len(entry_objs),
        "classes_created": len(new_classes),
        "subjects_created": len(new_subjects),
        "faculties_created": len(new_faculties),
        "faculties_updated": max(0, len(fac_map) - len(new_faculties)),
        "total_faculty_roster_count": len(fac_map),
        "is_active": version.is_active
    }
