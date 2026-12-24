import time
import re
from typing import List, Dict, Any, Optional, Tuple
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field

from app.schemas.table_detection import TableGrid, TableCell, TableDetectionResponse
from app.services.table_detection_service import TableDetectionService, _is_weekday_label

NON_TEACHING_TOKENS = {"free", "nil", "break", "lunch", "-", "—", "`", ""}
TIME_RANGE_RE = re.compile(r"^\d{1,2}[.:]\d{2}\s*(?:to|-)\s*\d{1,2}[.:]\d{2}$", re.IGNORECASE)


class StageResult(BaseModel):
    stage_name: str
    worker: str
    status: str = "success"
    execution_time_ms: float = 0.0
    details: Dict[str, Any] = Field(default_factory=dict)
    errors: List[str] = Field(default_factory=list)


class LegendEntry(BaseModel):
    subject_code: str = ""
    subject_name: str
    abbreviation: str = ""
    faculty_name: str = ""
    phone: str = ""
    hours: Optional[int] = None


class TimeSlotColumn(BaseModel):
    col_index: int
    period_label: str
    time_range: str = ""
    is_break: bool = False


class ParsedTimetableRecord(BaseModel):
    day: str
    period: str
    end_period: Optional[str] = None
    time_range: Optional[str] = None
    source_sheet: Optional[str] = None
    block_title: Optional[str] = None
    block_type: str = "class_schedule"  # "class_schedule" | "individual_faculty_schedule" | "lab_schedule"
    class_name: Optional[str] = None
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None
    faculty_name: Optional[str] = None
    room: Optional[str] = None
    is_lab: bool = False
    col_span: int = 1
    confidence: float = 1.0


class PipelineExecutionReport(BaseModel):
    success: bool = True
    filename: str
    total_pipeline_time_ms: float = 0.0
    stages: List[StageResult] = Field(default_factory=list)
    detected_tables: List[TableGrid] = Field(default_factory=list)
    legends_by_sheet: Dict[str, List[LegendEntry]] = Field(default_factory=dict)
    parsed_records: List[ParsedTimetableRecord] = Field(default_factory=list)
    unmapped_cells: List[Dict[str, Any]] = Field(default_factory=list)


class DocumentIngestionPipeline:
    """
    Decoupled Multi-Model Hierarchical Document Ingestion Pipeline.

    Architecture (Single Responsibility Principle):
    - Stage 1: Document Validator (File Integrity)
    - Stage 2: Table Detector (nemotron-3.5-parse for PDF/Images; Merge-Aware Multi-Sheet Detector for Excel/CSV)
    - Stage 3: Cell & Zone Structure Extractor (Separates TimeHeaders, TimetableGrids, and LegendTables)
    - Stage 4: Domain Entity Resolver (Maps slots using TimeSlotColumns, MergeSpans, and Sheet Legends)
    """

    def __init__(self, table_detector: Optional[TableDetectionService] = None):
        self.table_detector = table_detector or TableDetectionService()

    def execute(self, file_bytes: bytes, filename: str, db: Optional[Session] = None) -> PipelineExecutionReport:
        total_start = time.time()
        report = PipelineExecutionReport(filename=filename)

        # ---------------------------------------------------------
        # STAGE 1: File Validation (Validator Worker)
        # ---------------------------------------------------------
        s1_start = time.time()
        s1_errors = []
        ext = filename.lower().split(".")[-1] if "." in filename else ""
        allowed_exts = ["xlsx", "xls", "csv", "pdf", "png", "jpg", "jpeg"]

        if ext not in allowed_exts:
            s1_errors.append(f"Unsupported format .{ext}. Supported formats: {', '.join(allowed_exts)}")
        if len(file_bytes) == 0:
            s1_errors.append("Uploaded file is empty (0 bytes)")

        s1_elapsed = (time.time() - s1_start) * 1000.0
        report.stages.append(StageResult(
            stage_name="1_validation",
            worker="DocumentValidator",
            status="failed" if s1_errors else "success",
            execution_time_ms=s1_elapsed,
            details={"file_size_bytes": len(file_bytes), "extension": ext},
            errors=s1_errors
        ))
        if s1_errors:
            report.success = False
            report.total_pipeline_time_ms = (time.time() - total_start) * 1000.0
            return report

        # ---------------------------------------------------------
        # STAGE 2: Table Detection (nemotron-3.5-parse / Merge-Aware Detector)
        # ---------------------------------------------------------
        s2_start = time.time()
        det_response: TableDetectionResponse = self.table_detector.detect_tables(file_bytes, filename)
        s2_elapsed = (time.time() - s2_start) * 1000.0

        s2_errors = [det_response.error] if det_response.error else []
        sheets_detected = sorted({t.sheet_name for t in det_response.tables if t.sheet_name})
        report.stages.append(StageResult(
            stage_name="2_table_detection",
            worker=f"nemotron-table-detector ({det_response.model_used})",
            status="success" if det_response.success else "failed",
            execution_time_ms=s2_elapsed,
            details={
                "model": det_response.model_used,
                "tables_found": det_response.total_tables,
                "sheets_detected": sheets_detected,
                "table_ids": [t.table_id for t in det_response.tables]
            },
            errors=s2_errors
        ))
        report.detected_tables = det_response.tables

        if not det_response.success or not det_response.tables:
            report.success = False
            report.total_pipeline_time_ms = (time.time() - total_start) * 1000.0
            return report

        # ---------------------------------------------------------
        # STAGE 3: Cell & Zone Structure Extraction
        # Separates timetable grids from legend tables and builds column time maps.
        # ---------------------------------------------------------
        s3_start = time.time()
        timetable_grids = [t for t in det_response.tables if t.table_type != "legend_table"]
        legend_grids = [t for t in det_response.tables if t.table_type == "legend_table"]

        legends_by_sheet = self._extract_legends_by_sheet(legend_grids)
        slot_maps_by_table = {
            t.table_id: self._build_time_slot_columns(t)
            for t in timetable_grids
        }
        s3_elapsed = (time.time() - s3_start) * 1000.0

        report.legends_by_sheet = legends_by_sheet
        report.stages.append(StageResult(
            stage_name="3_cell_extraction",
            worker="CellStructureExtractor",
            status="success",
            execution_time_ms=s3_elapsed,
            details={
                "timetable_grids": len(timetable_grids),
                "legend_tables": len(legend_grids),
                "sheets_with_legends": sorted(legends_by_sheet.keys()),
            }
        ))

        # ---------------------------------------------------------
        # STAGE 4: Domain Entity Resolver (Entity Mapping Worker)
        # ---------------------------------------------------------
        s4_start = time.time()
        parsed_records, unmapped = self._map_to_domain_entities(
            timetable_grids=timetable_grids,
            slot_maps_by_table=slot_maps_by_table,
            legends_by_sheet=legends_by_sheet,
        )
        s4_elapsed = (time.time() - s4_start) * 1000.0

        report.stages.append(StageResult(
            stage_name="4_entity_mapping",
            worker="DomainEntityResolver",
            status="success",
            execution_time_ms=s4_elapsed,
            details={
                "parsed_records_count": len(parsed_records),
                "unmapped_cells_count": len(unmapped)
            }
        ))
        report.parsed_records = parsed_records
        report.unmapped_cells = unmapped
        report.total_pipeline_time_ms = (time.time() - total_start) * 1000.0
        return report

    def _extract_legends_by_sheet(self, legend_grids: List[TableGrid]) -> Dict[str, List[LegendEntry]]:
        """Parses Sl.No legend tables into structured LegendEntry dictionaries per sheet."""
        legends: Dict[str, List[LegendEntry]] = {}
        for lg in legend_grids:
            sheet = lg.sheet_name or "Main"
            entries: List[LegendEntry] = []
            for row in lg.rows:
                # Standard layout: Col0=Sl.No, Col1=Subject Code, Col2=Subject Name, Col5=Faculty, Col8=Phone, Col10=Hrs
                if len(row) < 3:
                    continue
                code = row[1].strip() if len(row) > 1 else ""
                name = row[2].strip() if len(row) > 2 else ""
                faculty = row[5].strip() if len(row) > 5 else ""
                phone = row[8].strip() if len(row) > 8 else ""
                hours_raw = row[10].strip() if len(row) > 10 else ""

                if not name:
                    continue

                abbr = ""
                abbr_match = re.search(r"\(([A-Za-z0-9&\- ]+)\)\s*$", name)
                if abbr_match:
                    abbr = abbr_match.group(1).strip()

                hours_val = int(hours_raw) if hours_raw.isdigit() else None
                entries.append(LegendEntry(
                    subject_code=code,
                    subject_name=name,
                    abbreviation=abbr,
                    faculty_name=faculty,
                    phone=phone,
                    hours=hours_val,
                ))
            legends[sheet] = entries
        return legends

    def _build_time_slot_columns(self, table: TableGrid) -> Dict[int, TimeSlotColumn]:
        """Builds exact column-index -> TimeSlotColumn mapping, flagging Break/Lunch columns."""
        cols: Dict[int, TimeSlotColumn] = {}
        num_cols = max(len(table.headers), len(table.sub_headers))

        for c_idx in range(num_cols):
            h = table.headers[c_idx].strip() if c_idx < len(table.headers) else f"Period {c_idx}"
            sh = table.sub_headers[c_idx].strip() if c_idx < len(table.sub_headers) else ""

            # Mark column as break/lunch only if every non-empty cell in that column is break/lunch
            col_vals = [
                row[c_idx].strip().lower()
                for row in table.rows
                if c_idx < len(row) and row[c_idx].strip()
            ]
            is_break = bool(col_vals) and all(v in ("break", "lunch") for v in col_vals)

            period_label = h or f"Period {c_idx}"
            time_range = sh if sh else (h if TIME_RANGE_RE.match(h) else "")
            cols[c_idx] = TimeSlotColumn(
                col_index=c_idx,
                period_label=period_label,
                time_range=time_range,
                is_break=is_break,
            )
        return cols

    def _map_to_domain_entities(
        self,
        timetable_grids: List[TableGrid],
        slot_maps_by_table: Dict[str, Dict[int, TimeSlotColumn]],
        legends_by_sheet: Dict[str, List[LegendEntry]],
    ) -> Tuple[List[ParsedTimetableRecord], List[Dict[str, Any]]]:
        """Maps each timetable grid using its exact TimeSlotColumns, merge spans, and sheet legend."""
        records: List[ParsedTimetableRecord] = []
        unmapped: List[Dict[str, Any]] = []

        for table in timetable_grids:
            sheet_name = table.sheet_name or "Main"
            slot_map = slot_maps_by_table.get(table.table_id, {})
            sheet_legend = legends_by_sheet.get(sheet_name, [])
            sheet_meta = table.metadata.get("sheet_metadata", {})
            is_class_sheet = table.metadata.get("is_class_sheet", False)
            block_type = self._classify_block_type(sheet_name, is_class_sheet, table.block_title)

            # Prefer merge-aware TableCell records when available; fallback to row iteration
            if table.cells:
                cells_by_row: Dict[int, List[TableCell]] = {}
                for cell in table.cells:
                    cells_by_row.setdefault(cell.row_index, []).append(cell)

                for r_idx in sorted(cells_by_row.keys()):
                    row_cells = sorted(cells_by_row[r_idx], key=lambda x: x.col_index)
                    day_cell = next((c for c in row_cells if c.col_index == 0), None)
                    day_val = day_cell.text.strip() if day_cell else (
                        table.rows[r_idx][0].strip() if r_idx < len(table.rows) and table.rows[r_idx] else "General"
                    )
                    is_weekday_row = _is_weekday_label(day_val)

                    for cell in row_cells:
                        if is_weekday_row and cell.col_index == 0:
                            continue
                        col_info = slot_map.get(cell.col_index)
                        if col_info and col_info.is_break:
                            continue

                        cleaned = self._clean_cell_token(cell.text)
                        if cleaned.lower() in NON_TEACHING_TOKENS:
                            continue

                        start_p = col_info.period_label if col_info else f"Period {cell.col_index}"
                        end_col_idx = cell.col_index + max(1, cell.col_span) - 1
                        end_col_info = slot_map.get(end_col_idx)
                        end_p = end_col_info.period_label if (end_col_info and cell.col_span > 1) else None
                        t_range = self._format_time_range(col_info, end_col_info, cell.col_span)

                        rec = self._build_record(
                            day=day_val if is_weekday_row else "General",
                            period=start_p,
                            end_period=end_p,
                            time_range=t_range,
                            token=cleaned,
                            col_span=cell.col_span,
                            sheet_name=sheet_name,
                            block_title=table.block_title,
                            block_type=block_type,
                            sheet_meta=sheet_meta,
                            legend=sheet_legend,
                        )
                        if rec:
                            records.append(rec)
                        else:
                            unmapped.append({
                                "table_id": table.table_id,
                                "sheet": sheet_name,
                                "day": day_val,
                                "period": start_p,
                                "raw_content": cell.text
                            })
            else:
                for row in table.rows:
                    if not row:
                        continue
                    first_cell = row[0].strip().lower()
                    is_weekday_row = _is_weekday_label(first_cell)
                    day_val = row[0].strip() if is_weekday_row else "General"
                    start_c = 1 if is_weekday_row else 0

                    for c_idx in range(start_c, len(row)):
                        col_info = slot_map.get(c_idx)
                        if col_info and col_info.is_break:
                            continue
                        cleaned = self._clean_cell_token(row[c_idx])
                        if cleaned.lower() in NON_TEACHING_TOKENS:
                            continue
                        p_name = col_info.period_label if col_info else f"Period {c_idx}"
                        t_range = col_info.time_range if col_info else None
                        rec = self._build_record(
                            day=day_val,
                            period=p_name,
                            end_period=None,
                            time_range=t_range,
                            token=cleaned,
                            col_span=1,
                            sheet_name=sheet_name,
                            block_title=table.block_title,
                            block_type=block_type,
                            sheet_meta=sheet_meta,
                            legend=sheet_legend,
                        )
                        if rec:
                            records.append(rec)

        return records, unmapped

    @staticmethod
    def _classify_block_type(sheet_name: str, is_class_sheet: bool, block_title: Optional[str]) -> str:
        if is_class_sheet:
            return "class_schedule"
        low_sheet = sheet_name.lower()
        low_title = (block_title or "").lower()
        if "lab" in low_sheet or "sport" in low_sheet or low_title.startswith("lab-") or low_title == "sports":
            return "lab_schedule"
        if "individual" in low_sheet or "sheet" in low_sheet:
            return "individual_faculty_schedule"
        return "class_schedule"

    @staticmethod
    def _clean_cell_token(token: str) -> str:
        """Strips decorative merge arrows like <----PPS LAB1---->."""
        s = token.strip()
        s = re.sub(r"^[<\-]+", "", s)
        s = re.sub(r"[\->]+$", "", s)
        return re.sub(r"\s+", " ", s).strip()

    @staticmethod
    def _format_time_range(
        start_col: Optional[TimeSlotColumn],
        end_col: Optional[TimeSlotColumn],
        col_span: int
    ) -> Optional[str]:
        if not start_col or not start_col.time_range:
            return None
        if col_span <= 1 or not end_col or not end_col.time_range or end_col.col_index == start_col.col_index:
            return start_col.time_range
        start_part = re.split(r"\s*(?:to|-)\s*", start_col.time_range, flags=re.IGNORECASE)[0].strip()
        end_parts = re.split(r"\s*(?:to|-)\s*", end_col.time_range, flags=re.IGNORECASE)
        end_part = end_parts[-1].strip() if len(end_parts) > 1 else end_col.time_range
        return f"{start_part} to {end_part}"

    def _build_record(
        self,
        day: str,
        period: str,
        end_period: Optional[str],
        time_range: Optional[str],
        token: str,
        col_span: int,
        sheet_name: str,
        block_title: Optional[str],
        block_type: str,
        sheet_meta: Dict[str, Any],
        legend: List[LegendEntry],
    ) -> Optional[ParsedTimetableRecord]:
        if not token:
            return None

        # 1. Explicit "Subject (Faculty)" format
        match = re.search(r"^(.*?)\s*\((.*?)\)$", token)
        if match and block_type == "class_schedule" and not legend:
            sub = match.group(1).strip()
            fac = match.group(2).strip()
            is_lab = bool(re.search(r"\blab\b", sub, re.IGNORECASE))
            return ParsedTimetableRecord(
                day=day,
                period=period,
                end_period=end_period,
                time_range=time_range,
                source_sheet=sheet_name,
                block_title=block_title,
                block_type=block_type,
                class_name=sheet_name,
                subject_name=sub,
                faculty_name=fac,
                room=sheet_meta.get("room_no"),
                is_lab=is_lab,
                col_span=col_span,
                confidence=0.95,
            )

        # 2. Match against sheet's LegendTable (for class sheets)
        matched_legend = self._match_legend(token, legend)
        is_lab = bool(re.search(r"\blab\d*\b|\bworkshop\b", token, re.IGNORECASE)) or col_span > 1
        faculty_name = matched_legend.faculty_name if matched_legend and matched_legend.faculty_name else None
        if not faculty_name and block_type == "individual_faculty_schedule" and block_title:
            faculty_name = block_title.split("|")[0].strip()

        return ParsedTimetableRecord(
            day=day,
            period=period,
            end_period=end_period,
            time_range=time_range,
            source_sheet=sheet_name,
            block_title=block_title,
            block_type=block_type,
            class_name=sheet_name if block_type == "class_schedule" else None,
            subject_code=matched_legend.subject_code if matched_legend else None,
            subject_name=matched_legend.subject_name if matched_legend else token,
            faculty_name=faculty_name,
            room=sheet_meta.get("room_no"),
            is_lab=is_lab,
            col_span=col_span,
            confidence=0.95 if matched_legend else 0.85,
        )

    @staticmethod
    def _match_legend(token: str, legend: List[LegendEntry]) -> Optional[LegendEntry]:
        if not legend:
            return None
        norm_tok = re.sub(r"[^a-z0-9]", "", token.lower())
        # Exact abbreviation match first (e.g. "PPS" -> "Programming for Problem Solving (PPS)")
        for entry in legend:
            if entry.abbreviation and re.sub(r"[^a-z0-9]", "", entry.abbreviation.lower()) == norm_tok:
                return entry
        # Prefix / Lab match (e.g. "PPS LAB1" -> "PPS LAB", "IT WORKSHOP LAB2" -> "IT Workshop", "EP LAB" -> "EP-LAB")
        for entry in legend:
            if entry.abbreviation:
                abbr_norm = re.sub(r"[^a-z0-9]", "", entry.abbreviation.lower())
                if abbr_norm and abbr_norm in norm_tok and ("lab" in norm_tok) == ("lab" in abbr_norm):
                    return entry
            name_norm = re.sub(r"[^a-z0-9]", "", entry.subject_name.lower())
            if name_norm and (norm_tok in name_norm or name_norm in norm_tok):
                return entry
        return None
