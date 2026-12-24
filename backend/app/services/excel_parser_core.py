import re
import io
from typing import Dict, List, Any, Optional, Tuple, Set
import openpyxl
from openpyxl.worksheet.worksheet import Worksheet


class CanonicalNameMatcher:
    """
    Algorithmic, zero-hardcoding faculty name normalizer and dynamic clustering registry.
    Unifies honorific variants (Dr./Mrs./Mr./Ms./Prof.), spacing/dot differences
    (e.g. 'Hima Bindu' vs 'Himabindu'), trailing dept tags ('(MATHS)'), and minor
    transliteration typos ('Firoz' vs 'Feroz') using token-skeleton + normalized
    Levenshtein similarity without any hardcoded faculty list.
    """

    _HONORIFIC_RE = re.compile(r"^(?:dr|mrs|mr|ms|prof|miss)\.?\s*", re.IGNORECASE)
    _TRAILING_TAG_RE = re.compile(r"\s*\([^)]*\)\s*$")

    def __init__(self) -> None:
        # Maps compact skeleton -> canonical display name for a single workbook parse
        self._registry: Dict[str, str] = {}

    @classmethod
    def clean_str(cls, val: Any) -> str:
        if val is None:
            return ""
        s = str(val).strip()
        s = re.sub(r"[\x00-\x1f\x7f-\x9f]", "", s)
        s = re.sub(r"\s+", " ", s)
        return s.strip()

    @classmethod
    def normalize_key(cls, val: str) -> str:
        s = cls.clean_str(val).lower()
        s = cls._TRAILING_TAG_RE.sub("", s).strip()
        s = re.sub(r"[^a-z0-9]", "", s)
        return s

    @classmethod
    def _strip_honorific(cls, name: str) -> Tuple[str, str]:
        s = cls._TRAILING_TAG_RE.sub("", cls.clean_str(name)).strip()
        m = cls._HONORIFIC_RE.match(s)
        if m:
            prefix = re.sub(r"[^a-zA-Z]", "", m.group(0)).capitalize() + "."
            rest = s[m.end():].strip(" .")
            return prefix, rest
        return "", s

    @classmethod
    def _person_tokens(cls, name: str) -> List[str]:
        _, rest = cls._strip_honorific(name)
        # Split on non-alpha and also camelCase/dot boundaries
        raw_toks = re.findall(r"[a-zA-Z]+", rest.lower())
        return [t for t in raw_toks if t]

    @classmethod
    def _skeleton(cls, name: str) -> str:
        return "".join(cls._person_tokens(name))

    @classmethod
    def _phonetic_skeleton(cls, name: str) -> str:
        sk = cls._skeleton(name)
        # Collapse common transliteration & doubled-vowel/consonant differences
        sk = re.sub(r"ee|ea|ie|ei|i|y", "i", sk)
        sk = re.sub(r"oo|ou|u", "u", sk)
        sk = re.sub(r"aa", "a", sk)
        sk = re.sub(r"(.)\1+", r"\1", sk)
        return sk

    @staticmethod
    def _levenshtein(a: str, b: str) -> int:
        if a == b:
            return 0
        if not a:
            return len(b)
        if not b:
            return len(a)
        prev = list(range(len(b) + 1))
        for i, ca in enumerate(a, 1):
            curr = [i]
            for j, cb in enumerate(b, 1):
                curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + (ca != cb)))
            prev = curr
        return prev[-1]

    @classmethod
    def format_display_name(cls, val: str) -> Optional[str]:
        clean = cls.clean_str(val)
        if not clean or clean.lower() in ["none", "null", "nil", "-"]:
            return None
        clean = cls._TRAILING_TAG_RE.sub("", clean).strip()
        if not clean:
            return None
        prefix, rest = cls._strip_honorific(clean)
        # Ensure single spaces after dots in initials: "G.B.Himabindu" -> "G. B. Himabindu"
        rest = re.sub(r"\.([A-Za-z])", r". \1", rest)
        rest = re.sub(r"\s+", " ", rest).strip()
        return f"{prefix} {rest}".strip() if prefix else rest

    def resolve(self, val: Optional[str]) -> Optional[str]:
        formatted = self.format_display_name(val or "")
        if not formatted:
            return None
        sk = self._skeleton(formatted)
        if not sk:
            return formatted

        # 1. Exact person-skeleton match (ignores honorific Dr./Mrs. & spaces/dots)
        if sk in self._registry:
            return self._registry[sk]

        # 2. Phonetic + normalized Levenshtein match against registered faculty in this workbook
        ph_q = self._phonetic_skeleton(formatted)
        toks_q = self._person_tokens(formatted)
        last_q = toks_q[-1] if toks_q else ""

        best_match: Optional[str] = None
        best_score = 0.0
        for reg_sk, canon in self._registry.items():
            ph_r = self._phonetic_skeleton(canon)
            max_len = max(len(ph_q), len(ph_r), 1)
            sim = 1.0 - (self._levenshtein(ph_q, ph_r) / max_len)
            if sim < 0.88:
                continue
            toks_r = self._person_tokens(canon)
            last_r = toks_r[-1] if toks_r else ""
            # Guard: require last name / surname token similarity >= 0.78 so distinct
            # people sharing a surname (e.g. Abbaireddy Divya vs Athipalli Divya) stay separate
            if toks_q and toks_r and len(toks_q[0]) > 2 and len(toks_r[0]) > 2:
                first_sim = 1.0 - (self._levenshtein(toks_q[0], toks_r[0]) / max(len(toks_q[0]), len(toks_r[0]), 1))
                if first_sim < 0.75:
                    continue
            last_sim = 1.0 - (self._levenshtein(last_q, last_r) / max(len(last_q), len(last_r), 1))
            if last_sim >= 0.78 and sim > best_score:
                best_score = sim
                best_match = canon

        if best_match:
            self._registry[sk] = best_match
            return best_match

        self._registry[sk] = formatted
        return formatted

    @classmethod
    def get_canonical_name(cls, val: str, matcher: Optional["CanonicalNameMatcher"] = None) -> Optional[str]:
        if matcher is not None:
            return matcher.resolve(val)
        return cls.format_display_name(val)


class MergeAwareSheet:
    """
    Wraps an openpyxl Worksheet to understand merged cell ranges,
    propagating logical values from the top-left master cell while avoiding
    unintentional duplicates.
    """
    def __init__(self, ws: Worksheet):
        self.ws = ws
        self.max_row = ws.max_row
        self.max_column = ws.max_column
        self.title = ws.title.strip()
        self.cell_to_range: Dict[Tuple[int, int], openpyxl.worksheet.cell_range.CellRange] = {}
        self.master_cells: Set[Tuple[int, int]] = set()
        self._build_merge_index()

    def _build_merge_index(self):
        for rng in self.ws.merged_cells.ranges:
            master = (rng.min_row, rng.min_col)
            self.master_cells.add(master)
            for r in range(rng.min_row, rng.max_row + 1):
                for c in range(rng.min_col, rng.max_col + 1):
                    self.cell_to_range[(r, c)] = rng

    def is_merged(self, r: int, c: int) -> bool:
        return (r, c) in self.cell_to_range

    def is_master_cell(self, r: int, c: int) -> bool:
        if (r, c) not in self.cell_to_range:
            return True
        return (r, c) in self.master_cells

    def get_merged_range(self, r: int, c: int) -> Optional[openpyxl.worksheet.cell_range.CellRange]:
        return self.cell_to_range.get((r, c))

    def get_logical_value(self, r: int, c: int) -> Any:
        if (r, c) in self.cell_to_range:
            rng = self.cell_to_range[(r, c)]
            return self.ws.cell(rng.min_row, rng.min_col).value
        return self.ws.cell(r, c).value


class SpecialActivityClassifier:
    """
    Identifies non-academic subjects and special university periods.
    """
    SPECIAL_PATTERNS = [
        (r"\b(?:break|tea\s*break|interval)\b", "BREAK", "BREAK"),
        (r"\b(?:lunch|lunch\s*break)\b", "LUNCH", "LUNCH"),
        (r"\b(?:sports|physical\s*activity|games)\b", "SPORTS", "SPORTS"),
        (r"\b(?:library|lib)\b", "LIBRARY", "LIBRARY"),
        (r"\b(?:mentoring|counseling|counselling)\b", "MENTORING", "MENTORING"),
        (r"\b(?:club|club\s*activities|cocurricular|extra[- ]curricular)\b", "ACTIVITY", "CLUB_ACTIVITY"),
    ]

    @classmethod
    def classify(cls, token: str) -> Optional[Tuple[str, str]]:
        clean = CanonicalNameMatcher.clean_str(token).upper()
        clean = re.sub(r"[<>\-\(\)]", " ", clean).strip()
        clean = re.sub(r"\s+", " ", clean)

        for pat, cat, name in cls.SPECIAL_PATTERNS:
            if re.search(pat, clean, re.IGNORECASE):
                return cat, name

        return None


class SubjectFacultyDirectoryParser:
    """
    Parses the Subject Reference Table at the bottom of a class worksheet (rows 15-35+).
    Builds direct and acronym-based mappings to canonical subject metadata and faculty.
    """

    @classmethod
    def generate_initials_acronym(cls, text: str) -> List[str]:
        raw_upper = text.upper()
        clean = re.sub(r"\(.*?\)", "", text).strip()
        words = [w for w in re.split(r"[\s\-_]+", clean) if w and w.lower() not in ["and", "for", "in", "of", "the", "to", "lab", "laboratory"]]
        
        initials = "".join(w[0].upper() for w in words if w[0].isalnum()) if words else ""
        acronyms = [initials] if initials else []
        
        # Domain-specific standard aliases
        if "PROGRAMMING FOR PROBLEM SOLVING" in raw_upper or "PROGRAMMING IN" in raw_upper:
            acronyms.extend(["PPS", "PPC"])
        if "LINEAR ALGEBRA" in raw_upper:
            acronyms.extend(["LA&MC", "LAMC", "LA-MC"])
        if "ENGINEERING PHYSICS" in raw_upper:
            acronyms.extend(["EP", "EP-LAB", "EPLAB", "EP LAB"])
        if "COMMUNICATIVE ENGLISH" in raw_upper:
            acronyms.extend(["CE", "CE-LAB", "CELAB", "CE LAB", "CE-LAB1", "CE-LAB2", "CE LAB1", "CE LAB2", "CE LAB CLASS", "CE-LAB CLASS"])
        if "DESIGN THINKING" in raw_upper:
            acronyms.extend(["DT", "DT LAB", "DT-LAB", "DESIGN THINKING", "DESIGN THINKING LAB"])
        if "TECHNICAL SEMINAR" in raw_upper:
            acronyms.extend(["TS", "SEMINAR", "TECHNICAL SEMINAR"])
        if "APTITUDE" in raw_upper:
            acronyms.extend(["APT", "APTITUDE"])
        if "IT WORKSHOP" in raw_upper:
            acronyms.extend(["ITW", "IT WORKSHOP", "IT WORKSHOP LAB", "IT WORKSHOP LAB1", "IT WORKSHOP LAB2"])
        if "UNIVERSITY ELECTIVE" in raw_upper:
            acronyms.extend(["UE", "OE"])
        if "MENTORING" in raw_upper:
            acronyms.extend(["MENTORING"])

        return list(set(acronyms))

    @classmethod
    def parse_directory(cls, sheet: MergeAwareSheet, name_matcher: Optional[CanonicalNameMatcher] = None) -> Dict[str, Any]:
        """
        Returns a dict containing:
        - 'theory': { key -> meta }
        - 'lab': { key -> meta }
        - 'all': { key -> meta }
        """
        theory_dir: Dict[str, Dict[str, Any]] = {}
        lab_dir: Dict[str, Dict[str, Any]] = {}
        all_dir: Dict[str, Dict[str, Any]] = {}
        ws = sheet.ws

        header_row = None
        col_code = 2
        col_name = 3
        col_faculty = 6
        col_phone = 9
        col_credits = None

        for r in range(10, min(ws.max_row + 1, 25)):
            row_vals = [CanonicalNameMatcher.clean_str(ws.cell(r, c).value).lower() for c in range(1, min(12, ws.max_column + 1))]
            for c_idx, val in enumerate(row_vals, 1):
                if "subject code" in val or "course code" in val:
                    header_row = r
                    col_code = c_idx
                if "subject name" in val or "course name" in val:
                    col_name = c_idx
                if "faculty" in val or "staff" in val or "instructor" in val:
                    col_faculty = c_idx
                if "phone" in val or "mobile" in val:
                    col_phone = c_idx
                if "credit" in val or "hrs" in val:
                    col_credits = c_idx

            if header_row:
                break

        if not header_row:
            header_row = 15

        start_row = header_row + 1
        for r in range(start_row, min(ws.max_row + 1, start_row + 25)):
            val_c1 = CanonicalNameMatcher.clean_str(ws.cell(r, 1).value).lower()
            if any(k in val_c1 for k in ["prepared by", "verified by", "approved by", "doc:", "revision:"]):
                break

            code_raw = CanonicalNameMatcher.clean_str(ws.cell(r, col_code).value)
            name_raw = CanonicalNameMatcher.clean_str(ws.cell(r, col_name).value)

            fac_raw = ""
            for fc in [col_faculty, col_faculty - 1, col_faculty + 1, col_faculty + 2]:
                if 1 <= fc <= ws.max_column:
                    fv = CanonicalNameMatcher.clean_str(sheet.get_logical_value(r, fc))
                    if fv and not any(d in fv for d in "0123456789") and len(fv) > 2 and fv.lower() != name_raw.lower() and not any(k in fv.lower() for k in ["faculty", "prepared", "approved", "elective", "activity"]):
                        fac_raw = fv
                        break

            phone_raw = ""
            if col_phone and 1 <= col_phone <= ws.max_column:
                phone_raw = CanonicalNameMatcher.clean_str(sheet.get_logical_value(r, col_phone))

            credits_val = 3
            if col_credits and 1 <= col_credits <= ws.max_column:
                try:
                    c_txt = CanonicalNameMatcher.clean_str(sheet.get_logical_value(r, col_credits))
                    credits_val = int(re.search(r"\d+", c_txt).group(0))
                except Exception:
                    pass

            if not (code_raw or name_raw):
                continue

            acronyms = []
            m_acronyms = re.findall(r"\(([A-Za-z0-9\&\-\+\s]+)\)", name_raw)
            for ac in m_acronyms:
                ac_clean = ac.strip().upper()
                if not any(k in ac_clean.lower() for k in ["university core", "core", "theory", "elective"]):
                    acronyms.append(ac_clean)

            acronyms.extend(cls.generate_initials_acronym(name_raw))

            is_lab = bool(re.search(r"\b(lab|workshop|language lab|practical)\b", name_raw, re.IGNORECASE)) or (
                code_raw and ("L" in code_raw or "LAB" in code_raw)
            )
            entry_type = "LAB" if is_lab else "THEORY"

            clean_name = re.sub(r"\(.*?\)", "", name_raw).strip()
            clean_name = re.sub(r"\s+", " ", clean_name)
            canonical_faculty = CanonicalNameMatcher.get_canonical_name(fac_raw, name_matcher) if fac_raw else None

            subject_info = {
                "subject_code": code_raw or f"SUB-{r}",
                "subject_name": clean_name or name_raw,
                "raw_subject_name": name_raw,
                "faculty_name": canonical_faculty,
                "phone": phone_raw,
                "credits": credits_val,
                "entry_type": entry_type,
                "acronyms": acronyms
            }

            target_bucket = lab_dir if is_lab else theory_dir

            if code_raw:
                target_bucket[code_raw.upper()] = subject_info
                all_dir[code_raw.upper()] = subject_info
            if clean_name:
                target_bucket[clean_name.upper()] = subject_info
                all_dir[clean_name.upper()] = subject_info
            if name_raw:
                target_bucket[name_raw.upper()] = subject_info
                all_dir[name_raw.upper()] = subject_info
            for ac in acronyms:
                ac_u = ac.upper().strip()
                if ac_u:
                    target_bucket[ac_u] = subject_info
                    target_bucket[ac_u.replace("-", "")] = subject_info
                    if ac_u not in all_dir or is_lab:
                        all_dir[ac_u] = subject_info

        return {
            "theory": theory_dir,
            "lab": lab_dir,
            "all": all_dir
        }


class ClassSheetParser:
    """
    Parses a single Class/Section worksheet (e.g. 'CSE-A', 'CSE-B', 'AIDS-A', 'CS CC & HT').
    Extracts metadata, subject directory table, and the merge-aware 6x6 schedule grid.
    """
    DAYS_MAP = {
        "monday": 0,
        "tuesday": 1,
        "wednesday": 2,
        "thursday": 3,
        "friday": 4,
        "saturday": 5,
        "sunday": 6
    }

    PERIOD_TIMES = {
        0: ("09:00", "10:00"),
        1: ("10:00", "11:00"),
        2: ("11:10", "12:10"),
        3: ("12:10", "13:00"),
        4: ("14:00", "15:00"),
        5: ("15:00", "16:00")
    }

    @staticmethod
    def _parse_header_time_range(hdr_top: str, hdr_time: str, prev_start_min: int = 0) -> Optional[Tuple[str, str]]:
        """
        Extracts normalized 24h (start_time, end_time) from Excel header text such as
        '09.00 To 10.00', '12.10 To 1.00', '2.00 to 3.00', or '14:00-15:00'.
        """
        combined = f"{hdr_top} {hdr_time}".strip()
        m = re.search(r"(\d{1,2})[:.](\d{2})\s*(?:to|\-|–|—)\s*(\d{1,2})[:.](\d{2})", combined, re.IGNORECASE)
        if not m:
            return None
        sh, sm, eh, em = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
        # College daytime shift: afternoon hours 1..6 (or <= 7) map to 13..18
        if 1 <= sh <= 7:
            sh += 12
        elif prev_start_min >= 12 * 60 and sh < 12:
            sh += 12
        if 1 <= eh <= 7:
            eh += 12
        elif eh < sh and eh < 12:
            eh += 12
        return f"{sh:02d}:{sm:02d}", f"{eh:02d}:{em:02d}"

    def __init__(self, sheet: MergeAwareSheet, name_matcher: Optional[CanonicalNameMatcher] = None):
        self.sheet = sheet
        self.ws = sheet.ws
        self.sheet_name = sheet.title
        self.class_name = self.sheet_name
        self.room_no = "Room 322"
        self.class_teacher = ""
        self.dept_code = "CSE"
        self.academic_year = "2026-27"
        self.year_level = 1
        self.semester = 1
        self.name_matcher = name_matcher

        self.directories: Dict[str, Any] = {"theory": {}, "lab": {}, "all": {}}
        self.entries: List[Dict[str, Any]] = []
        self.period_times: Dict[int, Tuple[str, str]] = {}
        self.has_schedule_grid = False

        self._parse()

    @property
    def subject_directory(self) -> Dict[str, Dict[str, Any]]:
        return self.directories.get("all", {})

    def _parse(self):
        self._parse_metadata()
        self.directories = SubjectFacultyDirectoryParser.parse_directory(self.sheet, self.name_matcher)
        self._parse_schedule_grid()

    def _parse_metadata(self):
        ws = self.ws
        for r in range(1, 10):
            for c in range(1, min(ws.max_column + 1, 12)):
                val = CanonicalNameMatcher.clean_str(ws.cell(r, c).value)
                if not val:
                    continue

                m_room = re.search(r"Room\s*no\.?\s*[:\-]?\s*([0-9A-Za-z\s]+)", val, re.IGNORECASE)
                if m_room:
                    self.room_no = f"Room {m_room.group(1).strip()}"

                m_teacher = re.search(r"Class\s*Teacher\s*[:\-]?\s*([A-Za-z\.\s]+)", val, re.IGNORECASE)
                if m_teacher:
                    self.class_teacher = CanonicalNameMatcher.get_canonical_name(m_teacher.group(1).strip(), self.name_matcher) or ""

                m_dept = re.search(r"Dept\s*[:\-]?\s*([A-Za-z\&\s]+)", val, re.IGNORECASE)
                if m_dept:
                    d_txt = m_dept.group(1).strip().upper()
                    for k in ["AIDS", "AIML", "CSE", "ECE", "MECH", "CIVIL", "CS CC & HT", "CS"]:
                        if k in d_txt:
                            self.dept_code = k
                            break

                s_up = self.sheet_name.upper()
                for k in ["AIDS", "AIML", "CSE", "ECE", "MECH", "CIVIL", "CS CC & HT", "CS"]:
                    if k in s_up:
                        self.dept_code = k
                        break

    def _detect_grid_columns(self) -> Tuple[int, Dict[int, int]]:
        ws = self.ws
        for r in range(5, 12):
            val_c1 = CanonicalNameMatcher.clean_str(ws.cell(r, 1).value).lower()
            if "day" in val_c1:
                period_map: Dict[int, int] = {}
                p_counter = 0
                prev_start_min = 0
                for c in range(2, min(ws.max_column + 1, 15)):
                    hdr_top = CanonicalNameMatcher.clean_str(ws.cell(r, c).value).upper()
                    hdr_time = CanonicalNameMatcher.clean_str(ws.cell(r + 1, c).value) if r + 1 <= ws.max_row else ""
                    combined = f"{hdr_top} {hdr_time}".lower()

                    if any(b in combined for b in ["break", "lunch", "11.00 to 11.10", "1.00 to 2.00", "13:00"]):
                        continue

                    parsed_range = self._parse_header_time_range(hdr_top, hdr_time, prev_start_min)
                    if hdr_top in ["I", "II", "III", "IV", "V", "VI", "1", "2", "3", "4", "5", "6"] or parsed_range is not None or (
                        any(t in hdr_time for t in ["09", "10", "11", "12", "01", "02", "03", "14", "15"])
                    ):
                        if p_counter < 6:
                            period_map[p_counter] = c
                            if parsed_range is not None:
                                self.period_times[p_counter] = parsed_range
                                sh, sm = map(int, parsed_range[0].split(":"))
                                prev_start_min = sh * 60 + sm
                            p_counter += 1

                if len(period_map) >= 4:
                    return r, period_map

        return 7, {0: 2, 1: 3, 2: 5, 3: 6, 4: 8, 5: 9}

    def _parse_schedule_grid(self):
        header_row, period_col_map = self._detect_grid_columns()
        ws = self.ws

        day_rows = {}
        for r in range(header_row + 1, min(header_row + 15, ws.max_row + 1)):
            day_text = CanonicalNameMatcher.clean_str(ws.cell(r, 1).value).lower()
            if day_text in self.DAYS_MAP:
                day_rows[day_text] = r

        if len(day_rows) >= 4:
            self.has_schedule_grid = True

        # Handle sheets where the vertical "Lunch" merge sits in Period IV's column (e.g. Col 6)
        # and the actual Period IV class slots are shifted into the adjacent column (Col 7).
        for p_idx, col_idx in list(period_col_map.items()):
            col_vals = [
                CanonicalNameMatcher.clean_str(self.sheet.get_logical_value(r_i, col_idx)).lower()
                for r_i in day_rows.values()
            ]
            if all(v in ("", "none", "-", "nil", "lunch", "break") for v in col_vals):
                adj_vals = [
                    CanonicalNameMatcher.clean_str(self.sheet.get_logical_value(r_i, col_idx + 1)).lower()
                    for r_i in day_rows.values()
                ]
                if any(v not in ("", "none", "-", "nil", "lunch", "break") for v in adj_vals):
                    period_col_map[p_idx] = col_idx + 1

        for day_name, r_idx in day_rows.items():
            day_int = self.DAYS_MAP[day_name]
            handled_periods: Set[int] = set()

            for p_idx, col_idx in period_col_map.items():
                if p_idx in handled_periods:
                    continue

                raw_val = self.sheet.get_logical_value(r_idx, col_idx)
                raw_str = CanonicalNameMatcher.clean_str(raw_val)
                
                if not raw_str or raw_str.lower() in ["none", "-", "nil", "break", "lunch", ""] or re.match(r"^[\->\s]+$", raw_str):
                    continue

                span_periods = [p_idx]
                rng = self.sheet.get_merged_range(r_idx, col_idx)
                if rng:
                    for other_p, other_col in period_col_map.items():
                        if other_p != p_idx and rng.min_col <= other_col <= rng.max_col:
                            span_periods.append(other_p)
                            handled_periods.add(other_p)
                else:
                    if raw_str.startswith("<") and not raw_str.endswith(">"):
                        for next_p in range(p_idx + 1, 6):
                            next_col = period_col_map.get(next_p)
                            if next_col:
                                next_v = CanonicalNameMatcher.clean_str(ws.cell(r_idx, next_col).value)
                                if re.match(r"^[\->\s]+$", next_v) or ">" in next_v:
                                    span_periods.append(next_p)
                                    handled_periods.add(next_p)
                                    if ">" in next_v:
                                        break
                                else:
                                    break

                span_periods.sort()
                start_p = span_periods[0]
                end_p = span_periods[-1]

                st, _ = self.period_times.get(start_p) or self.PERIOD_TIMES.get(start_p, ("09:00", "10:00"))
                _, et = self.period_times.get(end_p) or self.PERIOD_TIMES.get(end_p, ("15:00", "16:00"))

                resolved = self._resolve_grid_token(raw_str)

                entry = {
                    "day_name": day_name.capitalize(),
                    "day_of_week": day_int,
                    "period_index": start_p,
                    "period_range": f"Period {start_p + 1}" if start_p == end_p else f"Period {start_p + 1}-{end_p + 1}",
                    "start_time": st,
                    "end_time": et,
                    "class_name": self.class_name,
                    "room_number": resolved.get("room_number") or self.room_no,
                    "raw_token": raw_str,
                    "subject_name": resolved["subject_name"],
                    "subject_code": resolved["subject_code"],
                    "faculty_name": resolved["faculty_name"],
                    "entry_type": resolved["entry_type"],
                    "confidence": resolved["confidence"],
                    "is_lab": (resolved["entry_type"] == "LAB"),
                    "is_special_activity": resolved.get("is_special_activity", False),
                    "source_sheet": self.sheet_name
                }
                self.entries.append(entry)

    def _resolve_grid_token(self, token: str) -> Dict[str, Any]:
        clean = CanonicalNameMatcher.clean_str(token)

        # 1. Special Activities
        spec = SpecialActivityClassifier.classify(clean)
        if spec:
            cat, name = spec
            fac_for_act = self.class_teacher if cat == "MENTORING" else None
            for k, meta in self.directories["all"].items():
                if cat in k or name.upper() in k:
                    if meta["faculty_name"]:
                        fac_for_act = meta["faculty_name"]
                        break

            return {
                "subject_name": name,
                "subject_code": f"ACT-{cat}",
                "faculty_name": fac_for_act,
                "entry_type": cat,
                "confidence": "EXACT",
                "room_number": "Sports Ground" if cat == "SPORTS" else ("Central Library" if cat == "LIBRARY" else self.room_no),
                "is_special_activity": True
            }

        # 2. Lab Token Detection
        is_lab_token = bool(re.search(r"<.*>|lab|workshop", clean, re.IGNORECASE))
        room_candidate = self.room_no
        if is_lab_token:
            m_lab = re.search(r"(lab\s*\d+|it workshop\s*lab\s*\d*|ep[\s\-]lab|ce[\s\-]lab\s*\d*|ece lab)", clean, re.IGNORECASE)
            room_candidate = m_lab.group(1).upper() if m_lab else "LAB-1"

        clean_token = re.sub(r"[<>\-\(\)]", " ", clean).strip()
        clean_token = re.sub(r"\s+", " ", clean_token)
        token_upper = clean_token.upper()

        primary_bucket = self.directories["lab"] if is_lab_token else self.directories["theory"]
        fallback_bucket = self.directories["theory"] if is_lab_token else self.directories["lab"]

        # A. Exact Match in Primary Bucket
        if token_upper in primary_bucket:
            meta = primary_bucket[token_upper]
            return {
                "subject_name": meta["subject_name"],
                "subject_code": meta["subject_code"],
                "faculty_name": meta["faculty_name"],
                "entry_type": meta["entry_type"],
                "confidence": "EXACT",
                "room_number": room_candidate if meta["entry_type"] == "LAB" else self.room_no
            }

        # B. Prefix / Substring in Primary Bucket
        for key, meta in primary_bucket.items():
            if key == token_upper or token_upper.startswith(key + " ") or f" {key} " in f" {token_upper} " or key in token_upper:
                return {
                    "subject_name": meta["subject_name"],
                    "subject_code": meta["subject_code"],
                    "faculty_name": meta["faculty_name"],
                    "entry_type": meta["entry_type"],
                    "confidence": "NORMALIZED_EXACT",
                    "room_number": room_candidate if meta["entry_type"] == "LAB" else self.room_no
                }

        # C. Match in Fallback Bucket
        if token_upper in fallback_bucket:
            meta = fallback_bucket[token_upper]
            return {
                "subject_name": meta["subject_name"],
                "subject_code": meta["subject_code"],
                "faculty_name": meta["faculty_name"],
                "entry_type": meta["entry_type"],
                "confidence": "EXACT",
                "room_number": room_candidate if meta["entry_type"] == "LAB" else self.room_no
            }

        for key, meta in fallback_bucket.items():
            if key == token_upper or token_upper.startswith(key + " ") or f" {key} " in f" {token_upper} ":
                return {
                    "subject_name": meta["subject_name"],
                    "subject_code": meta["subject_code"],
                    "faculty_name": meta["faculty_name"],
                    "entry_type": meta["entry_type"],
                    "confidence": "CONTEXT_MATCH",
                    "room_number": room_candidate if meta["entry_type"] == "LAB" else self.room_no
                }

        # D. Fallback if not found
        entry_type = "LAB" if is_lab_token else "THEORY"
        return {
            "subject_name": clean_token or token,
            "subject_code": f"SUB-{re.sub(r'[^A-Z0-9]', '', token_upper)[:6]}",
            "faculty_name": None,
            "entry_type": entry_type,
            "confidence": "UNRESOLVED",
            "room_number": room_candidate
        }


class IndividualFacultyParser:
    """
    Parses stacked faculty schedule registers on 'INDIVIDUAL' or 'Sheet2' sheets.
    Deconstructs tokens such as 'III AIML-A (DAV)' or '<CSE-A ----PPS LAB1---->'.
    """
    DAYS_MAP = {
        "monday": 0,
        "tuesday": 1,
        "wednesday": 2,
        "thursday": 3,
        "friday": 4,
        "saturday": 5
    }

    PERIOD_TIMES = {
        0: ("09:00", "10:00"),
        1: ("10:00", "11:00"),
        2: ("11:10", "12:10"),
        3: ("12:10", "13:00"),
        4: ("14:00", "15:00"),
        5: ("15:00", "16:00")
    }

    @classmethod
    def parse_sheet(cls, sheet: MergeAwareSheet, name_matcher: Optional[CanonicalNameMatcher] = None) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        ws = sheet.ws
        faculties: List[Dict[str, Any]] = []
        entries: List[Dict[str, Any]] = []

        default_col_map = {0: 2, 1: 3, 2: 5, 3: 6, 4: 8, 5: 9}
        current_dept = "CSE"
        r = 1

        while r <= ws.max_row:
            val_c1 = CanonicalNameMatcher.clean_str(ws.cell(r, 1).value)
            val_c2 = CanonicalNameMatcher.clean_str(ws.cell(r, 2).value)

            if val_c1.upper() in ["CSE", "AIDS", "AIML", "ECE", "MECH", "CIVIL", "CS CC & HT", "CS"]:
                current_dept = val_c1.upper()
                r += 1
                continue

            if val_c1.lower() == "day" or (val_c1 == "" and val_c2.lower() == "day"):
                raw_name = ""
                declared_hours = 20

                for lookback in reversed(range(max(1, r - 3), r)):
                    lb_c1 = CanonicalNameMatcher.clean_str(ws.cell(lookback, 1).value).lower()
                    if lb_c1 in cls.DAYS_MAP:
                        break  # Hit the previous faculty's schedule grid; do not scan into it

                    # First pass: prefer explicit honorific titles (Dr., Mr., Ms., Mrs., Prof.)
                    for c in range(1, 6):
                        cell_v = CanonicalNameMatcher.clean_str(sheet.get_logical_value(lookback, c))
                        if any(title in cell_v for title in ["Dr.", "Mr.", "Ms.", "Mrs.", "Prof."]):
                            raw_name = cell_v
                            break
                    # Second pass: clean person-name cell (not a class/lab/header token)
                    if not raw_name:
                        for c in range(1, 6):
                            cell_v = CanonicalNameMatcher.clean_str(sheet.get_logical_value(lookback, c))
                            low = cell_v.lower()
                            if (
                                len(cell_v) > 3
                                and not any(ch in cell_v for ch in ["(", ")", "<", ">"])
                                and not any(k in low for k in ["day", "period", "sem", "year", "time", "sot", "b.tech", "hrs", "lab", "cse", "aids", "aiml", "m.tech", "ii ", "iii ", "iv "])
                            ):
                                raw_name = cell_v
                                break

                    for c in range(6, 12):
                        h_v = CanonicalNameMatcher.clean_str(sheet.get_logical_value(lookback, c))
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

                canonical_fac = CanonicalNameMatcher.get_canonical_name(raw_name, name_matcher) or raw_name
                faculties.append({
                    "name": canonical_fac,
                    "dept": current_dept,
                    "target_hours": declared_hours
                })

                # Dynamically detect period columns and timings from this block's header rows
                block_col_map: Dict[int, int] = {}
                block_period_times: Dict[int, Tuple[str, str]] = {}
                p_cnt = 0
                prev_s_min = 0
                for col_i in range(2, min(ws.max_column + 1, 15)):
                    h_top = CanonicalNameMatcher.clean_str(ws.cell(r, col_i).value).upper()
                    h_sub = CanonicalNameMatcher.clean_str(ws.cell(r + 1, col_i).value) if r + 1 <= ws.max_row else ""
                    comb = f"{h_top} {h_sub}".lower()
                    if any(b in comb for b in ["break", "lunch", "11.00 to 11.10", "1.00 to 2.00", "13:00"]):
                        continue
                    tr = ClassSheetParser._parse_header_time_range(h_top, h_sub, prev_s_min)
                    if h_top in ["I", "II", "III", "IV", "V", "VI", "1", "2", "3", "4", "5", "6"] or tr is not None:
                        if p_cnt < 6:
                            block_col_map[p_cnt] = col_i
                            if tr is not None:
                                block_period_times[p_cnt] = tr
                                sh, sm = map(int, tr[0].split(":"))
                                prev_s_min = sh * 60 + sm
                            p_cnt += 1
                active_col_map = block_col_map if len(block_col_map) >= 4 else default_col_map

                day_row = r + 1
                while day_row <= ws.max_row and day_row <= r + 4:
                    day_text = CanonicalNameMatcher.clean_str(ws.cell(day_row, 1).value).lower()
                    if day_text in cls.DAYS_MAP:
                        break
                    day_row += 1

                for d in range(6):
                    target_r = day_row + d
                    if target_r > ws.max_row:
                        break
                    d_name = CanonicalNameMatcher.clean_str(ws.cell(target_r, 1).value).lower()
                    day_int = cls.DAYS_MAP.get(d_name)
                    if day_int is None:
                        continue

                    for p_idx, col_idx in active_col_map.items():
                        cell_slot = CanonicalNameMatcher.clean_str(sheet.get_logical_value(target_r, col_idx))
                        if cell_slot and cell_slot.lower() not in ["none", "-", "nil", ""]:
                            decon = cls._deconstruct_individual_token(cell_slot)
                            st, et = block_period_times.get(p_idx) or cls.PERIOD_TIMES.get(p_idx, ("09:00", "10:00"))
                            entries.append({
                                "faculty_name": canonical_fac,
                                "class_name": decon["class_section"],
                                "subject_name": decon["subject_name"],
                                "subject_code": decon["subject_code"],
                                "acronym": decon["acronym"],
                                "entry_type": decon["entry_type"],
                                "room_number": decon["room_number"],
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

    @classmethod
    def _deconstruct_individual_token(cls, token: str) -> Dict[str, Any]:
        clean = CanonicalNameMatcher.clean_str(token)
        is_lab = bool(re.search(r"<.*>|lab|workshop", clean, re.IGNORECASE))
        # Strip angle brackets and runs of 2+ dashes without destroying single hyphens inside "CSE-A"
        clean_text = re.sub(r"[<>]|-{2,}", " ", clean).strip()
        clean_text = re.sub(r"\s*-\s*", "-", clean_text)
        clean_text = re.sub(r"\s+", " ", clean_text).strip(" -")

        room = "Room 322"
        if is_lab:
            m_lab = re.search(r"(lab\s*\d+|it workshop\s*lab\s*\d*|ep lab|ce[- ]?lab\s*\d*)", clean_text, re.IGNORECASE)
            room = m_lab.group(1).upper() if m_lab else "LAB"

        def _normalize_cls(raw_cls: str) -> str:
            c = re.sub(r"\s+", " ", raw_cls.strip(" -")).upper()
            # Collapse common typos: "IIICS" -> "III CS", "IV-CS" -> "IV CS", "IV-AMIL" -> "IV AIML"
            c = re.sub(r"^(I{1,3}|IV)[-\s]*(CSE|AIDS|AIML|CS|CC|AIHC)\b", r"\1 \2", c)
            c = c.replace("AMIL", "AIML")
            # Normalize CC & CS variants -> "II CC & CS"
            if re.match(r"^(I{1,3}|IV)\s*(?:CS\s*&\s*CC|CC\s*&\s*CS|CS&CC|CC&CS)$", c):
                yr = re.match(r"^(I{1,3}|IV)", c).group(1)
                return f"{yr} CC & CS"
            # Normalize I-year aliases to exact sheet names
            c_no_roman = re.sub(r"^I\s+", "", c)
            if re.match(r"^(CSE|AIDS|AIML)[-\s]+([A-C])$", c_no_roman):
                return re.sub(r"^(CSE|AIDS|AIML)[-\s]+([A-C])$", r"\1-\2", c_no_roman)
            if re.match(r"^CS[\s,&]*(?:CC|AIHT|HT)[\s,&]*(?:HT|AIHT|CC)?$", c_no_roman):
                return "CS CC & HT"
            # Normalize II/III/IV section spacing: "II CSE A" -> "II CSE-A"
            m_hi = re.match(r"^(II|III|IV)\s+(CSE|AIDS|AIML|CS|CC|AIHC)[-\s]+([A-C])$", c)
            if m_hi:
                return f"{m_hi.group(1)} {m_hi.group(2)}-{m_hi.group(3)}"
            # Reject bare Roman numerals or non-class activity names
            if c in {"I", "II", "III", "IV", "MENTORING", "PL-TRAINING", "UE", "LIBRARY", "LIB", "SPORTS", "APT", "TS"}:
                return "GENERAL-ACTIVITY"
            return c

        m_paren = re.search(r"^(.*?)\s*\((.*?)\)$", clean_text)
        if m_paren:
            cls_part = _normalize_cls(m_paren.group(1))
            sub_part = m_paren.group(2).strip()
        else:
            m_sec = re.match(
                r"^((?:(?:I|II|III|IV)\s+)?(?:CSE|AIDS|AIML|CS\s*,?\s*CC\s*(?:&|,)?\s*(?:AIHT|HT)|CC\s*&?\s*CS|CS\s*&?\s*CC|CS&CC|AIML\s*&\s*CS|CS|M\.?Tech(?:\s+CSE)?|UOL|AHS\s+BPT)(?:[-\s]+[A-C])?)(?:\s+(.*))?$",
                clean_text,
                re.IGNORECASE,
            )
            if m_sec:
                cls_part = _normalize_cls(m_sec.group(1))
                sub_part = (m_sec.group(2) or m_sec.group(1)).strip(" -")
            else:
                parts = clean_text.split(" ", 1)
                cls_part = _normalize_cls(parts[0])
                sub_part = parts[1].strip(" -") if len(parts) > 1 else parts[0]

        return {
            "class_section": cls_part,
            "subject_name": sub_part,
            "subject_code": f"SUB-{re.sub(r'[^A-Z0-9]', '', sub_part.upper())[:6]}",
            "acronym": sub_part,
            "entry_type": "LAB" if is_lab else "THEORY",
            "room_number": room
        }


class WorkbookStructureExtractor:
    """
    Main entry point for parsing full university Excel timetable workbooks.
    Processes all class sheets, builds subject masters, resolves section faculty mappings,
    extracts individual schedules, and cross-validates data.
    """

    @classmethod
    def parse_workbook(cls, file_bytes_or_path: Any) -> Dict[str, Any]:
        if isinstance(file_bytes_or_path, bytes):
            wb = openpyxl.load_workbook(io.BytesIO(file_bytes_or_path), data_only=True)
        elif hasattr(file_bytes_or_path, "read"):
            wb = openpyxl.load_workbook(file_bytes_or_path, data_only=True)
        else:
            wb = openpyxl.load_workbook(str(file_bytes_or_path), data_only=True)

        name_matcher = CanonicalNameMatcher()
        class_parsers: List[ClassSheetParser] = []
        individual_faculties: List[Dict[str, Any]] = []
        individual_entries: List[Dict[str, Any]] = []

        all_valid_entries: List[Dict[str, Any]] = []
        ambiguous_entries: List[Dict[str, Any]] = []
        unresolved_entries: List[Dict[str, Any]] = []

        # 1. Process Class Timetable Sheets
        for sheetname in wb.sheetnames:
            s_upper = sheetname.strip().upper()
            if any(k in s_upper for k in ["INDIVIDUAL", "SHEET2", "LABS & SPORTS", "LAB"]):
                continue

            ws = wb[sheetname]
            sheet = MergeAwareSheet(ws)
            cp = ClassSheetParser(sheet, name_matcher)
            if cp.has_schedule_grid:
                class_parsers.append(cp)
                for entry in cp.entries:
                    if entry["confidence"] == "UNRESOLVED":
                        unresolved_entries.append(entry)
                    elif entry["confidence"] == "AMBIGUOUS":
                        ambiguous_entries.append(entry)
                    else:
                        all_valid_entries.append(entry)

        # 2. Process Individual Faculty Sheets
        for sheetname in wb.sheetnames:
            s_upper = sheetname.strip().upper()
            if "INDIVIDUAL" in s_upper or "SHEET2" in s_upper:
                ws = wb[sheetname]
                sheet = MergeAwareSheet(ws)
                facs, entries = IndividualFacultyParser.parse_sheet(sheet, name_matcher)
                individual_faculties.extend(facs)
                individual_entries.extend(entries)

        # 3. Compile Master Subjects & Faculty mappings across all sections
        subject_master: Dict[str, Dict[str, Any]] = {}
        faculty_master: Dict[str, Dict[str, Any]] = {}

        for cp in class_parsers:
            for key, meta in cp.subject_directory.items():
                code = meta["subject_code"]
                if code not in subject_master:
                    subject_master[code] = {
                        "subject_code": code,
                        "subject_name": meta["subject_name"],
                        "entry_type": meta["entry_type"],
                        "credits": meta["credits"]
                    }
                if meta["faculty_name"]:
                    fac_name = meta["faculty_name"]
                    if fac_name not in faculty_master:
                        faculty_master[fac_name] = {
                            "name": fac_name,
                            "phone": meta["phone"],
                            "department": cp.dept_code,
                            "sections_taught": [cp.class_name]
                        }
                    elif cp.class_name not in faculty_master[fac_name]["sections_taught"]:
                        faculty_master[fac_name]["sections_taught"].append(cp.class_name)

        for fac in individual_faculties:
            fn = fac["name"]
            if fn not in faculty_master:
                faculty_master[fn] = {
                    "name": fn,
                    "phone": "",
                    "department": fac["dept"],
                    "sections_taught": []
                }

        classes_summary = []
        for cp in class_parsers:
            classes_summary.append({
                "class_name": cp.class_name,
                "room_no": cp.room_no,
                "class_teacher": cp.class_teacher,
                "department": cp.dept_code,
                "year_level": cp.year_level,
                "semester": cp.semester,
                "total_periods": len(cp.entries),
                "subject_directory_count": len(cp.subject_directory)
            })

        return {
            "total_sheets": len(wb.sheetnames),
            "total_classes": len(class_parsers),
            "total_entries": len(all_valid_entries) + len(unresolved_entries) + len(ambiguous_entries),
            "resolved_entries_count": len(all_valid_entries),
            "unresolved_entries_count": len(unresolved_entries),
            "ambiguous_entries_count": len(ambiguous_entries),
            "total_subjects": len(subject_master),
            "total_faculty": len(faculty_master),
            "classes": classes_summary,
            "all_valid_entries": all_valid_entries,
            "unresolved_entries": unresolved_entries,
            "ambiguous_entries": ambiguous_entries,
            "subject_master": list(subject_master.values()),
            "faculty_master": list(faculty_master.values()),
            "individual_faculties": individual_faculties,
            "individual_entries": individual_entries
        }
