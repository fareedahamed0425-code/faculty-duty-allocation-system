import re
import io
import os
import uuid
from typing import Dict, List, Any, Optional, Tuple
import openpyxl
from sqlalchemy.orm import Session
from app.models.entities import (
    Faculty,
    ClassSection,
    Subject,
    Department,
    TimetableVersion,
    TimetableEntry,
    AuditLog,
    User,
    Role
)
from app.core.security import get_password_hash


class CanonicalNameMatcher:
    CANONICAL_MAP = {
        "dr. jagadeesan": "Dr. Jagadeesan",
        "dr. g. b. himabindu": "Dr. G. B. Himabindu",
        "dr. b. nageswara rao": "Dr. B. Nageswara Rao",
        "dr. k. r. sekhar": "Dr. K. R. Sekhar",
        "dr. shaik jakeer": "Dr. Shaik Jakeer",
        "dr. abbaireddy divya": "Dr. Abbaireddy Divya",
        "dr. syed fazuruddin": "Dr. Syed Fazuruddin",
        "dr. c. shoba bindu": "Dr. C. Shoba Bindu",
        "dr. p. sujatha": "Dr. P. Sujatha",
        "dr. v. anantha natarajan": "Dr. V. Anantha Natarajan",
        "ms. k. hemalatha": "Ms. K. Hemalatha",
        "mrs sri priyanka": "Mrs Sri Priyanka",
        "dr. a. v. kishore babu": "Dr. A. V. Kishore Babu",
        "dr. m. deepa": "Dr. M. Deepa",
        "dr. b. sankara babu": "Dr. B. Sankara Babu",
        "dr. m. s. r. seshagiri": "Dr. M. S. R. Seshagiri",
    }

    @classmethod
    def clean_str(cls, val: Any) -> str:
        if val is None:
            return ""
        return str(val).strip()

    @classmethod
    def normalize_key(cls, val: str) -> str:
        s = cls.clean_str(val).lower()
        s = re.sub(r"[^a-z0-9]", "", s)
        return s

    @classmethod
    def get_canonical_name(cls, val: str) -> str:
        norm = cls.normalize_key(val)
        for k, canon in cls.CANONICAL_MAP.items():
            if cls.normalize_key(k) == norm:
                return canon
        s = cls.clean_str(val)
        s = re.sub(r"\s+", " ", s)
        return s

    @classmethod
    def normalize_faculty_name(cls, val: str) -> str:
        return cls.get_canonical_name(val)


class SubjectCodeDictionary:
    ACRONYM_TO_SUBJECT = {
        "PPS": ("CS101", "Programming for Problem Solving", "THEORY"),
        "PPS LAB": ("CS101P", "Programming for Problem Solving Lab", "LAB"),
        "PPS LAB1": ("CS101P", "Programming for Problem Solving Lab-1", "LAB"),
        "PPS LAB2": ("CS101P", "Programming for Problem Solving Lab-2", "LAB"),
        "EP": ("BS101", "Engineering Physics", "THEORY"),
        "EP LAB": ("BS101P", "Engineering Physics Lab", "LAB"),
        "LA&MC": ("BS102", "Linear Algebra and Matrix Calculus", "THEORY"),
        "CE": ("HS101", "Communicative English", "THEORY"),
        "CE LAB": ("HS101P", "Communicative English Lab", "LAB"),
        "CELAB1": ("HS101P", "Communicative English Lab-1", "LAB"),
        "CELAB2": ("HS101P", "Communicative English Lab-2", "LAB"),
        "DT": ("ES101", "Design Thinking", "THEORY"),
        "TS": ("HS102", "Technical Skills", "THEORY"),
        "APT": ("HS103", "Aptitude Training", "APTITUDE"),
        "APTITUDE": ("HS103", "Aptitude Training", "APTITUDE"),
        "MENTORING": ("MC101", "Mentoring / Counseling Session", "MENTORING"),
        "IT WORKSHOP": ("ES102P", "IT Workshop Lab", "LAB"),
        "SPORTS": ("MC102", "Sports and Physical Education", "SPORTS"),
        "LIBRARY": ("MC103", "Library Reading Period", "LIBRARY"),
        "VAC": ("MC104", "Value Added Course", "VAC"),
        "SEMINAR": ("MC105", "Technical Seminar", "SEMINAR"),
        "ELECTIVE": ("PE101", "Professional Elective", "ELECTIVE"),
    }

    @classmethod
    def resolve_subject(cls, acronym: str) -> Dict[str, str]:
        raw_clean = CanonicalNameMatcher.clean_str(acronym).upper()
        raw_clean = re.sub(r"[<>\(\)\[\]]", "", raw_clean).strip()
        raw_clean = re.sub(r"\s+", " ", raw_clean)

        for key, (code, name, entry_type) in cls.ACRONYM_TO_SUBJECT.items():
            if raw_clean == key or raw_clean.startswith(key + " ") or key in raw_clean:
                return {
                    "code": code,
                    "name": name,
                    "acronym": key,
                    "entry_type": entry_type
                }

        # Fallback
        code = f"SUB-{re.sub(r'[^A-Z0-9]', '', raw_clean)[:6]}"
        entry_type = "LAB" if "LAB" in raw_clean else "THEORY"
        return {
            "code": code,
            "name": raw_clean or "General Subject",
            "acronym": raw_clean,
            "entry_type": entry_type
        }


class TokenDeconstructor:
    @classmethod
    def deconstruct(cls, token: str, default_room: str = "Room 322") -> Dict[str, Any]:
        clean = CanonicalNameMatcher.clean_str(token)
        if not clean:
            return None

        # Check for Lab Spanning markers e.g. "<CSE-A ----PPS LAB1---->"
        is_lab = bool(re.search(r"<.*>|lab|workshop", clean, re.IGNORECASE))
        clean_text = re.sub(r"[<>\-]", " ", clean).strip()
        clean_text = re.sub(r"\s+", " ", clean_text)

        entry_type = "THEORY"
        room = default_room

        # Check for explicit entry types
        if re.search(r"\b(apt|aptitude)\b", clean_text, re.IGNORECASE):
            entry_type = "APTITUDE"
        elif re.search(r"\b(mentoring|counseling)\b", clean_text, re.IGNORECASE):
            entry_type = "MENTORING"
        elif re.search(r"\b(sports|games)\b", clean_text, re.IGNORECASE):
            entry_type = "SPORTS"
            room = "Sports Ground"
        elif re.search(r"\b(library)\b", clean_text, re.IGNORECASE):
            entry_type = "LIBRARY"
            room = "Central Library"
        elif is_lab:
            entry_type = "LAB"
            m_lab = re.search(r"(lab\s*\d+|it workshop\s*lab\s*\d*|ep lab|ce lab\s*\d*|ece lab)", clean_text, re.IGNORECASE)
            if m_lab:
                room = m_lab.group(1).upper()
            else:
                room = "LAB-1"

        # Separate class and subject token
        m_paren = re.search(r"^(.*?)\s*\((.*?)\)$", clean_text)
        if m_paren:
            cls_part = m_paren.group(1).strip()
            sub_part = m_paren.group(2).strip()
        else:
            parts = clean_text.split(" ", 1)
            cls_part = parts[0]
            sub_part = parts[1] if len(parts) > 1 else parts[0]

        sub_info = SubjectCodeDictionary.resolve_subject(sub_part)
        if entry_type == "THEORY" and sub_info["entry_type"] != "THEORY":
            entry_type = sub_info["entry_type"]

        return {
            "raw": token,
            "class_token": cls_part,
            "subject_token": sub_part,
            "subject_name": sub_info["name"],
            "subject_code": sub_info["code"],
            "acronym": sub_info["acronym"],
            "entry_type": entry_type,
            "room_number": room
        }


class ClassSheetParser:
    DAYS_ORDER = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday"]

    def __init__(self, ws: openpyxl.worksheet.worksheet.Worksheet):
        self.ws = ws
        self.sheet_name = ws.title.strip()
        self.class_name = self.sheet_name
        self.room_no = "Room 322"
        self.class_teacher = ""
        self.subject_directory = {}
        self.grid = {day: {p: None for p in range(6)} for day in self.DAYS_ORDER}
        self.has_schedule_grid = False
        self._parse()

    def get_period_mapping_for_row(self, r_idx: int) -> Dict[int, int]:
        mapping = {}
        for col_idx in range(1, min(self.ws.max_column + 1, 15)):
            val = CanonicalNameMatcher.clean_str(self.ws.cell(r_idx, col_idx).value).upper()
            if val in ["I", "1"]:
                mapping[0] = col_idx
            elif val in ["II", "2"]:
                mapping[1] = col_idx
            elif val in ["III", "3"]:
                mapping[2] = col_idx
            elif val in ["IV", "4"]:
                mapping[3] = col_idx
            elif val in ["V", "5"]:
                mapping[4] = col_idx
            elif val in ["VI", "6"]:
                mapping[5] = col_idx
        return mapping

    def _parse(self):
        self._parse_metadata()
        self._parse_subject_directory()
        self._parse_grid()

    def _parse_metadata(self):
        for r in range(1, 12):
            for c in range(1, min(self.ws.max_column + 1, 12)):
                val = CanonicalNameMatcher.clean_str(self.ws.cell(r, c).value)
                m_room = re.search(r"Room\s*No\.?\s*[:\-]?\s*([0-9A-Za-z\s]+)", val, re.IGNORECASE)
                if m_room:
                    self.room_no = f"Room {m_room.group(1).strip()}"
                m_teacher = re.search(r"Class\s*Teacher\s*[:\-]?\s*([A-Za-z\.\s]+)", val, re.IGNORECASE)
                if m_teacher:
                    self.class_teacher = CanonicalNameMatcher.get_canonical_name(m_teacher.group(1).strip())

    def _parse_subject_directory(self):
        start_row = None
        for r in range(10, self.ws.max_row + 1):
            for c in range(1, min(self.ws.max_column + 1, 6)):
                val = CanonicalNameMatcher.clean_str(self.ws.cell(r, c).value).lower()
                if "course code" in val or "subject code" in val or "s.no" in val:
                    start_row = r + 1
                    break
            if start_row:
                break

        if not start_row:
            return

        for r in range(start_row, min(self.ws.max_row + 1, start_row + 20)):
            val_sno = self.ws.cell(r, 1).value
            code = CanonicalNameMatcher.clean_str(self.ws.cell(r, 2).value)
            name = CanonicalNameMatcher.clean_str(self.ws.cell(r, 3).value)
            faculty_raw = ""
            phone = ""

            for fc in [5, 6, 7, 8]:
                fv = CanonicalNameMatcher.clean_str(self.ws.cell(r, fc).value)
                if fv and not any(digit in fv for digit in "0123456789") and len(fv) > 3:
                    faculty_raw = fv
                    break

            for pc in [8, 9, 10]:
                pv = CanonicalNameMatcher.clean_str(self.ws.cell(r, pc).value)
                if pv and re.search(r"\d{8,}", pv):
                    phone = pv
                    break

            if code or name or faculty_raw:
                canonical_fac = CanonicalNameMatcher.get_canonical_name(faculty_raw) if faculty_raw else "Faculty Full Name"
                subject_key = code or name
                self.subject_directory[subject_key] = {
                    "code": code or "SUB-GEN",
                    "subject_name": name or code,
                    "faculty_name": canonical_fac,
                    "phone": phone
                }

    def _parse_grid(self):
        day_row_map = {}
        period_col_map = {0: 2, 1: 3, 2: 5, 3: 6, 4: 8, 5: 9}

        for r in range(1, min(self.ws.max_row + 1, 20)):
            val_c1 = CanonicalNameMatcher.clean_str(self.ws.cell(r, 1).value).lower()
            val_c2 = CanonicalNameMatcher.clean_str(self.ws.cell(r, 2).value).lower()

            if val_c1 == "day" or val_c2 == "day":
                detected_map = self.get_period_mapping_for_row(r)
                if len(detected_map) >= 4:
                    period_col_map = detected_map

            if val_c1 in self.DAYS_ORDER:
                day_row_map[val_c1] = r

        if len(day_row_map) >= 4:
            self.has_schedule_grid = True

        for day_name, r_idx in day_row_map.items():
            for p_idx, col_idx in period_col_map.items():
                cell_val = CanonicalNameMatcher.clean_str(self.ws.cell(r_idx, col_idx).value)
                if cell_val and cell_val.lower() not in ["none", "-", "nil"]:
                    self.grid[day_name][p_idx] = self._resolve_token(cell_val)

    def _resolve_token(self, token: str) -> Dict[str, Any]:
        info = TokenDeconstructor.deconstruct(token, default_room=self.room_no)
        if not info:
            return None

        # Link faculty from subject directory
        matched_faculty = None
        matched_co_faculty = None

        for sub_key, sub_meta in self.subject_directory.items():
            if (
                info["acronym"].upper() in sub_key.upper()
                or sub_key.upper() in info["acronym"].upper()
                or info["subject_name"].lower() in sub_meta["subject_name"].lower()
            ):
                matched_faculty = sub_meta["faculty_name"]
                break

        return {
            "token": token,
            "subject": info["subject_name"],
            "subject_code": info["subject_code"],
            "entry_type": info["entry_type"],
            "room": info["room_number"],
            "faculty": matched_faculty or "Assigned Faculty",
            "co_faculty": matched_co_faculty
        }


def parse_individual_faculty_sheets(wb: openpyxl.Workbook) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Parses all stacked faculty timetable registers across any INDIVIDUAL sheet or individual timetable exports.
    Returns (faculties_list, timetable_entries_list).
    """
    faculties = []
    entries = []
    
    PERIOD_COL_MAP = {
        2: (0, "09:00", "10:00"),
        3: (1, "10:00", "11:00"),
        5: (2, "11:10", "12:10"),
        6: (3, "12:10", "13:00"),
        8: (4, "14:00", "15:00"),
        9: (5, "15:00", "16:00")
    }

    DAY_MAP = {
        "monday": 1,
        "tuesday": 2,
        "wednesday": 3,
        "thursday": 4,
        "friday": 5,
        "saturday": 6
    }

    for sheetname in wb.sheetnames:
        s_clean = sheetname.strip().lower()
        if not ("individual" in s_clean or "sheet" in s_clean or len(wb.sheetnames) == 1):
            continue

        ws = wb[sheetname]
        current_dept = "General"
        r = 1

        while r <= ws.max_row:
            val_c1 = CanonicalNameMatcher.clean_str(ws.cell(r, 1).value)
            val_c2 = CanonicalNameMatcher.clean_str(ws.cell(r, 2).value)

            if val_c1.upper() in ["CSE", "AIDS", "AIML", "ECE", "MECH", "CIVIL", "CS CC & HT"]:
                current_dept = val_c1.upper()
                r += 1
                continue

            if val_c1.lower() == "day" or (val_c1 == "" and val_c2.lower() == "day"):
                raw_name = ""
                designation = "Assistant Professor"
                declared_hours = 20

                for lookback in range(max(1, r - 3), r):
                    for c in range(1, 6):
                        cell_v = CanonicalNameMatcher.clean_str(ws.cell(lookback, c).value)
                        if any(title in cell_v for title in ["Dr.", "Mr.", "Ms.", "Mrs.", "Prof."]) or (
                            len(cell_v) > 3 and not any(k in cell_v.lower() for k in ["day", "period", "sem", "year", "time", "sot", "b.tech"])
                        ):
                            raw_name = cell_v
                            break

                    for c in range(6, 12):
                        h_v = CanonicalNameMatcher.clean_str(ws.cell(lookback, c).value)
                        m = re.search(r"(\d+)\s*(?:hrs|hours)?", h_v, re.IGNORECASE)
                        if m:
                            try:
                                declared_hours = int(m.group(1))
                            except ValueError:
                                pass
                    if raw_name:
                        break

                if not raw_name:
                    raw_name = f"Faculty {len(faculties) + 1}"

                canonical_fac = CanonicalNameMatcher.get_canonical_name(raw_name)
                faculties.append({
                    "name": canonical_fac,
                    "dept": current_dept,
                    "target_hours": declared_hours
                })

                day_row = r + 1
                while day_row <= ws.max_row and day_row <= r + 4:
                    day_text = CanonicalNameMatcher.clean_str(ws.cell(day_row, 1).value).lower()
                    if day_text in DAY_MAP:
                        break
                    day_row += 1

                for d in range(6):
                    target_r = day_row + d
                    if target_r > ws.max_row:
                        break
                    d_name = CanonicalNameMatcher.clean_str(ws.cell(target_r, 1).value).lower()
                    day_int = DAY_MAP.get(d_name)
                    if not day_int:
                        continue

                    for col_idx, (p_idx, st, et) in PERIOD_COL_MAP.items():
                        cell_slot = CanonicalNameMatcher.clean_str(ws.cell(target_r, col_idx).value)
                        if cell_slot and cell_slot.lower() not in ["none", "-", "nil"]:
                            decon = TokenDeconstructor.deconstruct(cell_slot)
                            entries.append({
                                "faculty_name": canonical_fac,
                                "class_name": decon["class_token"] if decon else "Class",
                                "subject_name": decon["subject_name"] if decon else cell_slot,
                                "subject_code": decon["subject_code"] if decon else "SUB-GEN",
                                "acronym": decon["acronym"] if decon else "",
                                "entry_type": decon["entry_type"] if decon else "THEORY",
                                "room_number": decon["room_number"] if decon else "Room 322",
                                "raw_token": cell_slot,
                                "day_of_week": day_int,
                                "start_time": st,
                                "end_time": et,
                                "dept": current_dept
                            })

                r = target_r + 1
                continue

            r += 1

    return faculties, entries


def _build_segregated_views(
    merged_entries: List[Dict[str, Any]],
    raw_classes: List[Dict[str, Any]],
    faculty_master: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Builds pre-segregated class grids, faculty roster schedules, lab occupancy grids,
    and clash reports directly from the merged entries so both UI and DB stay 100% consistent.
    """
    days_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]

    def _to_mins(t: str) -> int:
        parts = str(t or "09:00").split(":")
        try:
            return int(parts[0]) * 60 + int(parts[1])
        except (ValueError, IndexError):
            return 540

    # Lock to the canonical 6 teaching periods (0..5) per LOGIC.md:
    # P1: 09:00-10:00, P2: 10:00-11:00, (Break 11:00-11:10 ignored),
    # P3: 11:10-12:10, P4: 12:10-13:00, (Lunch 13:00-14:00 ignored),
    # P5: 14:00-15:00, P6: 15:00-16:00.
    time_to_pidx = [
        (540, 600, 0),  # 09:00 - 10:00
        (600, 660, 1),  # 10:00 - 11:00
        (670, 730, 2),  # 11:10 - 12:10
        (730, 780, 3),  # 12:10 - 13:00
        (840, 900, 4),  # 14:00 - 15:00
        (900, 960, 5),  # 15:00 - 16:00
    ]

    def _covered_periods(st: str, et: str) -> List[int]:
        s_m = _to_mins(st)
        e_m = _to_mins(et)
        if e_m <= s_m:
            e_m = s_m + 55
        # Ignore break (11:00-11:10) and lunch (13:00-14:00)
        if (660 <= s_m < 670 and e_m <= 675) or (780 <= s_m < 840 and e_m <= 840):
            return []
        covered = [p for ps, pe, p in time_to_pidx if max(s_m, ps) < min(e_m, pe)]
        return covered

    # 1. Faculty Roster & Schedules
    fac_meta_by_name: Dict[str, Dict[str, Any]] = {}
    for fm in faculty_master:
        nm = (fm.get("name") or "").strip()
        if nm:
            fac_meta_by_name[nm.lower()] = fm

    faculty_roster_map: Dict[str, Dict[str, Any]] = {}
    for fm in faculty_master:
        nm = (fm.get("name") or "").strip()
        if not nm:
            continue
        faculty_roster_map[nm.lower()] = {
            "faculty_name": nm,
            "designation": fm.get("designation") or "Faculty",
            "declared_hours": fm.get("declared_hours") or "-",
            "actual_hours": 0,
            "phone": fm.get("phone") or "",
            "subjects_expertise": set(),
            "classes_taught": set(fm.get("sections_taught") or []),
            "source_sheet": fm.get("source_sheet") or "Workbook",
            "schedule": {d: {} for d in days_order},
            "free_periods": {},
        }

    # 2. Class Grids
    class_map: Dict[str, Dict[str, Any]] = {}
    for rc in raw_classes:
        cn = rc.get("class_name") or "Section"
        class_map[cn.upper()] = {
            "class_name": cn,
            "room_no": rc.get("room_no") or "-",
            "class_teacher": rc.get("class_teacher") or "-",
            "department": rc.get("department") or "CSE",
            "year_level": rc.get("year_level") or 1,
            "semester": rc.get("semester") or 1,
            "grid": {d: {} for d in days_order},
            "subjects_map": {},
        }

    # 3. Lab Schedules & Clash Trackers
    lab_schedules: Dict[str, Dict[str, Dict[int, Any]]] = {
        "LAB-1": {d: {} for d in days_order},
        "LAB-2": {d: {} for d in days_order},
        "LAB-3": {d: {} for d in days_order},
        "SPORTS": {d: {} for d in days_order},
    }
    fac_slot_tracker: Dict[Tuple[str, str, int], set] = {}
    lab_slot_tracker: Dict[Tuple[str, str, int], set] = {}

    for entry in merged_entries:
        d_idx = entry.get("day_of_week", 0)
        day_name = days_order[d_idx] if 0 <= d_idx < len(days_order) else "Monday"
        st = entry.get("start_time") or "09:00"
        et = entry.get("end_time") or "10:00"
        periods = _covered_periods(st, et)
        cls_name = entry.get("class_name") or "General"
        fac_name = (entry.get("faculty_name") or "").strip()
        sub_name = entry.get("subject_name") or entry.get("subject_code") or "Subject"
        sub_code = entry.get("subject_code") or ""
        room = entry.get("room_number") or "Room 322"
        is_lab = bool(entry.get("is_lab") or entry.get("entry_type") == "LAB")

        # Populate Class Grid
        cls_key = cls_name.upper()
        if cls_key not in class_map:
            class_map[cls_key] = {
                "class_name": cls_name,
                "room_no": room,
                "class_teacher": "-",
                "department": "CSE",
                "year_level": 1,
                "semester": 1,
                "grid": {d: {} for d in days_order},
                "subjects_map": {},
            }
        for p in periods:
            class_map[cls_key]["grid"][day_name][p] = {
                "token": sub_code or sub_name,
                "subject": sub_name,
                "faculty": fac_name or "Assigned Faculty",
                "is_lab": is_lab,
                "lab_name": room if is_lab else None,
            }
        sub_key = f"{sub_code}-{sub_name}"
        if sub_key not in class_map[cls_key]["subjects_map"]:
            class_map[cls_key]["subjects_map"][sub_key] = {
                "code": sub_code,
                "subject_name": sub_name,
                "faculty_name": fac_name or "Assigned Faculty",
                "phone": fac_meta_by_name.get(fac_name.lower(), {}).get("phone", ""),
            }

        # Populate Faculty Roster Schedule
        if fac_name and fac_name.lower() not in ("assigned faculty", "general", "none"):
            fk = fac_name.lower()
            if fk not in faculty_roster_map:
                faculty_roster_map[fk] = {
                    "faculty_name": fac_name,
                    "designation": "Faculty",
                    "declared_hours": "-",
                    "actual_hours": 0,
                    "phone": "",
                    "subjects_expertise": set(),
                    "classes_taught": set(),
                    "source_sheet": entry.get("source_sheet") or "INDIVIDUAL",
                    "schedule": {d: {} for d in days_order},
                    "free_periods": {},
                }
            f_rec = faculty_roster_map[fk]
            f_rec["subjects_expertise"].add(sub_name)
            f_rec["classes_taught"].add(cls_name)
            for p in periods:
                if p not in f_rec["schedule"][day_name]:
                    f_rec["actual_hours"] += 1
                f_rec["schedule"][day_name][p] = {
                    "raw_token": f"{cls_name} ({sub_code or sub_name})",
                    "class_name": cls_name,
                    "subject": sub_name,
                }
                fac_slot_tracker.setdefault((fac_name, day_name, p), set()).add(cls_name)

        # Populate Lab Schedules
        up_room = room.upper()
        lab_key = None
        if "LAB1" in up_room or "LAB-1" in up_room or "LAB 1" in up_room:
            lab_key = "LAB-1"
        elif "LAB2" in up_room or "LAB-2" in up_room or "LAB 2" in up_room:
            lab_key = "LAB-2"
        elif "LAB3" in up_room or "LAB-3" in up_room or "LAB 3" in up_room:
            lab_key = "LAB-3"
        elif "SPORT" in up_room or "SPORT" in sub_name.upper():
            lab_key = "SPORTS"

        if lab_key:
            for p in periods:
                lab_schedules[lab_key][day_name][p] = {
                    "class_name": cls_name,
                    "subject": sub_name,
                    "faculty_name": fac_name or "Assigned Faculty",
                }
                lab_slot_tracker.setdefault((lab_key, day_name, p), set()).add(cls_name)

    faculty_roster = []
    for f_rec in sorted(faculty_roster_map.values(), key=lambda x: x["faculty_name"]):
        free_p = {
            d: [p for p in range(6) if p not in f_rec["schedule"][d]]
            for d in days_order
        }
        faculty_roster.append({
            "faculty_name": f_rec["faculty_name"],
            "designation": f_rec["designation"],
            "declared_hours": f_rec["declared_hours"] if f_rec["declared_hours"] != "-" else f"{f_rec['actual_hours']} Hrs",
            "actual_hours": f_rec["actual_hours"],
            "phone": f_rec["phone"],
            "subjects_expertise": sorted(f_rec["subjects_expertise"]),
            "classes_taught": sorted(f_rec["classes_taught"]),
            "source_sheet": f_rec["source_sheet"],
            "schedule": f_rec["schedule"],
            "free_periods": free_p,
        })

    classes_out = []
    for c_rec in class_map.values():
        classes_out.append({
            "class_name": c_rec["class_name"],
            "room_no": c_rec["room_no"],
            "class_teacher": c_rec["class_teacher"],
            "department": c_rec["department"],
            "year_level": c_rec["year_level"],
            "semester": c_rec["semester"],
            "grid": c_rec["grid"],
            "subjects": list(c_rec["subjects_map"].values()),
        })

    faculty_clashes = [
        {"faculty": fac, "day": d, "period": f"Period {p + 1}", "classes": sorted(cls_set)}
        for (fac, d, p), cls_set in fac_slot_tracker.items() if len(cls_set) > 1
    ]
    lab_clashes = [
        {"lab": lab, "day": d, "period": f"Period {p + 1}", "classes": sorted(cls_set)}
        for (lab, d, p), cls_set in lab_slot_tracker.items() if len(cls_set) > 1
    ]

    return {
        "classes": classes_out,
        "faculty_roster": faculty_roster,
        "lab_schedules": lab_schedules,
        "faculty_clashes": faculty_clashes,
        "lab_clashes": lab_clashes,
    }


def run_full_segregation(
    excel_path: Any,
    output_path: Optional[str] = None,
    db: Optional[Session] = None,
    save_to_db: bool = False,
    created_by: str = "Admin"
) -> Dict[str, Any]:
    """
    Intelligently parses master university workbooks OR individual faculty timetable sheets
    using the merge-aware multi-stage WorkbookStructureExtractor:
    - Parses all class timetable grids and directories if present.
    - Parses all faculty registers from INDIVIDUAL sheet(s).
    - Merges class + individual schedules cleanly, segregates every faculty timetable,
      and syncs immediately to the database when save_to_db=True.
    """
    from app.services.excel_parser_core import WorkbookStructureExtractor
    from app.services.timetable_service import commit_timetable_version, parse_day_to_int, parse_time_slot
    from app.services.document_pipeline import DocumentIngestionPipeline
    from datetime import datetime
    import os

    res = WorkbookStructureExtractor.parse_workbook(excel_path)
    class_entries = res.get("all_valid_entries", [])
    individual_entries = res.get("individual_entries", [])
    faculty_master = res.get("faculty_master", [])
    classes_list = res.get("classes", [])

    # Merge class_entries + individual_entries cleanly:
    # Class sheets (I-Year CSE-A..CS CC & HT) are authoritative for their time slots, so any
    # INDIVIDUAL-sheet slot for the same faculty/day whose time overlaps a class-sheet slot
    # is skipped rather than duplicated under abbreviated section names.
    def _time_to_mins(t: Any) -> int:
        parts = str(t or "09:00").split(":")
        try:
            return int(parts[0]) * 60 + int(parts[1])
        except (ValueError, IndexError):
            return 540

    merged_entries: List[Dict[str, Any]] = []
    seen_slots = set()
    class_fac_intervals: Dict[Tuple[str, Any], List[Tuple[int, int]]] = {}

    for e in class_entries:
        fac_key = (e.get("faculty_name") or "").strip().lower()
        cls_key = (e.get("class_name") or "").strip().upper()
        day_val = e.get("day_of_week")
        st = e.get("start_time") or "09:00"
        et = e.get("end_time") or "10:00"
        slot_key = (fac_key, cls_key, day_val, st)
        if slot_key in seen_slots:
            continue
        seen_slots.add(slot_key)
        merged_entries.append(e)
        if fac_key:
            s_m = _time_to_mins(st)
            e_m = _time_to_mins(et)
            if e_m <= s_m:
                e_m = s_m + 55
            class_fac_intervals.setdefault((fac_key, day_val), []).append((s_m, e_m))

    for e in individual_entries:
        fac_key = (e.get("faculty_name") or "").strip().lower()
        cls_key = (e.get("class_name") or "").strip().upper()
        day_val = e.get("day_of_week")
        st = e.get("start_time") or "09:00"
        et = e.get("end_time") or "10:00"
        s_m = _time_to_mins(st)
        e_m = _time_to_mins(et)
        if e_m <= s_m:
            e_m = s_m + 55

        # Skip if authoritative class sheet already covers this faculty at this day+time
        if fac_key and any(max(s_m, cs) < min(e_m, ce) for cs, ce in class_fac_intervals.get((fac_key, day_val), [])):
            continue

        slot_key = (fac_key, cls_key, day_val, st)
        if slot_key in seen_slots:
            continue
        seen_slots.add(slot_key)
        merged_entries.append(e)

    # Fallback: if WorkbookStructureExtractor found 0 entries (e.g. non-standard Excel layout),
    # use the hierarchical DocumentIngestionPipeline to extract slots and convert them.
    if not merged_entries:
        try:
            if isinstance(excel_path, (bytes, bytearray)):
                file_bytes = bytes(excel_path)
                fname = "upload.xlsx"
            else:
                with open(excel_path, "rb") as f:
                    file_bytes = f.read()
                fname = os.path.basename(str(excel_path))
            pipe_report = DocumentIngestionPipeline().execute(file_bytes, fname)
            if pipe_report.success and pipe_report.parsed_records:
                period_time_fallback = {
                    "I": ("09:00", "10:00"), "II": ("10:00", "11:00"),
                    "III": ("11:10", "12:10"), "IV": ("12:10", "13:00"),
                    "V": ("14:00", "15:00"), "VI": ("15:00", "16:00"),
                }
                seen_classes = set()
                seen_fac = set()
                for rec in pipe_report.parsed_records:
                    d_int = parse_day_to_int(rec.day)
                    if d_int is None:
                        continue
                    st, et = parse_time_slot(rec.time_range) if rec.time_range else (None, None)
                    if not st:
                        st, et = period_time_fallback.get(rec.period, ("09:00", "10:00"))
                    cls_name = rec.class_name or rec.source_sheet or "General"
                    fac_name = rec.faculty_name or "Assigned Faculty"
                    merged_entries.append({
                        "day_name": rec.day,
                        "day_of_week": d_int,
                        "start_time": st,
                        "end_time": et or "10:00",
                        "class_name": cls_name,
                        "room_number": rec.room or "Room 322",
                        "subject_name": rec.subject_name or "General Subject",
                        "subject_code": rec.subject_code or "SUB",
                        "faculty_name": fac_name,
                        "entry_type": "LAB" if rec.is_lab else "THEORY",
                        "is_lab": rec.is_lab,
                        "source_sheet": rec.source_sheet or "Main",
                    })
                    if cls_name not in seen_classes:
                        seen_classes.add(cls_name)
                        classes_list.append({"class_name": cls_name, "room_no": rec.room or "-", "class_teacher": "-"})
                    if fac_name not in seen_fac:
                        seen_fac.add(fac_name)
                        faculty_master.append({"name": fac_name, "phone": "", "department": "CSE"})
        except Exception as fallback_err:
            print(f"[run_full_segregation] Fallback pipeline warning: {fallback_err}")

    segregated = _build_segregated_views(merged_entries, classes_list, faculty_master)

    db_sync = None
    if save_to_db and db is not None and merged_entries:
        version_name = f"Master Timetable Sync ({datetime.now().strftime('%d-%b-%Y %H:%M')})"
        db_sync = commit_timetable_version(
            db=db,
            version_name=version_name,
            entries_data=merged_entries,
            academic_year="2026-2027",
            semester=1,
            activate_immediately=True,
            created_by=created_by,
        )
        # Update faculty phone numbers from the parsed legend/roster
        if faculty_master:
            phone_updated = False
            for f_item in faculty_master:
                f_name = (f_item.get("name") or "").strip()
                f_phone = (f_item.get("phone") or "").strip()
                if f_name and f_phone:
                    fac_row = db.query(Faculty).filter(Faculty.name.ilike(f_name)).first()
                    if fac_row and not fac_row.phone:
                        fac_row.phone = f_phone
                        phone_updated = True
            if phone_updated:
                db.commit()

    segregated_response = {
        "classes": segregated["classes"],
        "faculties": segregated["faculty_roster"],
        "faculty_roster": segregated["faculty_roster"],
        "faculty_cards": segregated["faculty_roster"],
        "lab_schedules": segregated["lab_schedules"],
        "faculty_clashes": segregated["faculty_clashes"],
        "lab_clashes": segregated["lab_clashes"],
        "unassigned_slots": [],
        "individual_entries": individual_entries,
        "all_valid_entries": merged_entries,
        "total_classes": len(segregated["classes"]),
        "total_classes_parsed": len(segregated["classes"]),
        "total_faculty": len(segregated["faculty_roster"]),
        "total_faculties_identified": len(segregated["faculty_roster"]),
        "is_individual_only": (len(class_entries) == 0 and len(individual_entries) > 0),
        "db_sync": db_sync,
    }

    if output_path:
        _write_segregated_excel(output_path, segregated)

    return segregated_response


def _write_segregated_excel(output_path: str, segregated: Dict[str, Any]) -> None:
    """Write segregated Class, Faculty, Lab, and Clash sheets to an Excel workbook."""
    import openpyxl

    wb = openpyxl.Workbook()
    days_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
    period_headers = ["Day", "P1 (09:00-10:00)", "P2 (10:00-11:00)", "P3 (11:10-12:10)", "P4 (12:10-13:00)", "P5 (14:00-15:00)", "P6 (15:00-16:00)"]

    # 1. Faculty Registers sheet
    ws_fac = wb.active
    ws_fac.title = "Faculty Registers"
    for fac in segregated.get("faculty_roster", []):
        ws_fac.append([fac.get("faculty_name"), fac.get("designation"), f"Actual: {fac.get('actual_hours', 0)} hrs", f"Declared: {fac.get('declared_hours', '-')}"])
        ws_fac.append(period_headers)
        sched = fac.get("schedule", {})
        for d in days_order:
            row = [d]
            day_slots = sched.get(d, {})
            for p_idx in range(6):
                slot = day_slots.get(p_idx) or day_slots.get(str(p_idx))
                if isinstance(slot, dict):
                    row.append(f"{slot.get('class_name', '')} - {slot.get('subject', slot.get('subject_code', ''))}".strip(" -"))
                elif isinstance(slot, list):
                    row.append(" / ".join(f"{s.get('class_name', '')} - {s.get('subject', '')}" for s in slot))
                else:
                    row.append("")
            ws_fac.append(row)
        ws_fac.append([])

    # 2. Class Timetables sheet
    ws_cls = wb.create_sheet("Class Timetables")
    for cls in segregated.get("classes", []):
        ws_cls.append([cls.get("class_name"), cls.get("department"), f"Room: {cls.get('room_no', '-')}", f"Class Teacher: {cls.get('class_teacher', '-')}"])
        ws_cls.append(period_headers)
        grid = cls.get("grid", {})
        for d in days_order:
            row = [d]
            day_slots = grid.get(d, {})
            for p_idx in range(6):
                slot = day_slots.get(p_idx) or day_slots.get(str(p_idx))
                if isinstance(slot, dict):
                    row.append(f"{slot.get('subject_code', slot.get('subject', ''))} ({slot.get('faculty_name', '')})".strip())
                else:
                    row.append("")
            ws_cls.append(row)
        ws_cls.append([])

    # 3. Lab Schedules sheet
    ws_lab = wb.create_sheet("Lab Schedules")
    for lab_name, lab_grid in segregated.get("lab_schedules", {}).items():
        ws_lab.append([lab_name])
        ws_lab.append(period_headers)
        for d in days_order:
            row = [d]
            day_slots = lab_grid.get(d, {})
            for p_idx in range(6):
                slot = day_slots.get(p_idx) or day_slots.get(str(p_idx))
                if isinstance(slot, dict):
                    row.append(f"{slot.get('class_name', '')} - {slot.get('subject', '')}".strip(" -"))
                elif isinstance(slot, list):
                    row.append(" / ".join(f"{s.get('class_name', '')} - {s.get('subject', '')}" for s in slot))
                else:
                    row.append("")
            ws_lab.append(row)
        ws_lab.append([])

    # 4. Clashes sheet
    ws_clash = wb.create_sheet("Clashes")
    ws_clash.append(["Type", "Entity", "Day", "Period", "Details"])
    for c in segregated.get("faculty_clashes", []):
        ws_clash.append(["Faculty Clash", c.get("faculty_name", ""), c.get("day", ""), c.get("period", ""), str(c.get("classes", ""))])
    for c in segregated.get("lab_clashes", []):
        ws_clash.append(["Lab Clash", c.get("lab_name", ""), c.get("day", ""), c.get("period", ""), str(c.get("classes", ""))])

    wb.save(output_path)

