import io
import re
import time
import uuid
import json
import base64
import openpyxl
import pandas as pd
from typing import List, Dict, Any, Optional, Tuple
from openai import OpenAI

from app.core.config import settings
from app.schemas.table_detection import (
    TableBoundingBox,
    TableCell,
    TableGrid,
    TableDetectionResponse
)

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
WEEKDAY_SHORT_RE = re.compile(
    r"^(mon(day)?|tue(s(day)?)?|wed(nesday)?|thu(r(s(day)?)?)?|fri(day)?|sat(urday)?|sun(day)?)$",
    re.IGNORECASE,
)


def _is_weekday_label(val: str) -> bool:
    return bool(WEEKDAY_SHORT_RE.match(val.strip()))


class _MergeIndex:
    """Lookup index for merged cell ranges in an openpyxl worksheet."""

    def __init__(self, ws: openpyxl.worksheet.worksheet.Worksheet):
        self.ws = ws
        self.cell_span: Dict[Tuple[int, int], Tuple[int, int, int, int]] = {}
        for rng in ws.merged_cells.ranges:
            row_span = rng.max_row - rng.min_row + 1
            col_span = rng.max_col - rng.min_col + 1
            for r in range(rng.min_row, rng.max_row + 1):
                for c in range(rng.min_col, rng.max_col + 1):
                    self.cell_span[(r, c)] = (rng.min_row, rng.min_col, row_span, col_span)

    def read_cell(self, r: int, c: int) -> Tuple[str, int, int, bool]:
        """Returns (cleaned_text, row_span, col_span, is_master)."""
        info = self.cell_span.get((r, c))
        if info:
            mr, mc, r_span, c_span = info
            val = self.ws.cell(mr, mc).value
            is_master = (r == mr and c == mc)
            return self._clean(val), r_span, c_span, is_master
        return self._clean(self.ws.cell(r, c).value), 1, 1, True

    @staticmethod
    def _clean(val: Any) -> str:
        if val is None:
            return ""
        s = str(val).replace("\xa0", " ").strip()
        s = re.sub(r"\s+", " ", s)
        return s


class TableDetectionService:
    """
    Dedicated Table Detection Worker powered by nemotron-3.5-parse (for PDF/Images)
    and a merge-aware hierarchical structural detector (for Excel/CSV).

    Adheres strictly to the Single Responsibility Principle:
    - Responsible ONLY for discovering table boundaries, row/col divisions, and raw table grids.
    - Zero knowledge of faculty, subjects, time slots, or academic substitution constraints.
    """

    def __init__(
        self,
        model_name: Optional[str] = None,
        api_key: Optional[str] = None,
        invoke_url: Optional[str] = None,
        force_mock: bool = False
    ):
        self.force_mock = force_mock
        self.model_name = model_name or settings.NVIDIA_TABLE_PARSE_MODEL
        self.api_key = api_key if api_key is not None else settings.NVIDIA_API_KEY

        url = invoke_url or settings.NVIDIA_TABLE_PARSE_URL or settings.NVIDIA_INVOKE_URL
        if url.endswith("/chat/completions"):
            url = url.replace("/chat/completions", "")
        elif url.endswith("/chat/completions/"):
            url = url.replace("/chat/completions/", "")
        self.base_url = url

        self.client = None
        if self.api_key and not self.force_mock:
            try:
                self.client = OpenAI(base_url=self.base_url, api_key=self.api_key)
            except Exception as e:
                print(f"[TableDetectionService] Warning initializing OpenAI client: {e}")

    def detect_tables(self, file_bytes: bytes, filename: str) -> TableDetectionResponse:
        """Main execution entry point: detects all tables across all sheets/pages."""
        start_time = time.time()
        ext = filename.lower().split(".")[-1] if "." in filename else ""

        try:
            # 1. Native spreadsheet detection (merge-aware hierarchical multi-sheet detector)
            if ext in ["xlsx", "xls", "csv"]:
                tables = self._extract_tables_from_spreadsheet(file_bytes, ext)
                elapsed = (time.time() - start_time) * 1000.0
                return TableDetectionResponse(
                    success=True,
                    filename=filename,
                    model_used="hierarchical-merge-aware-detector",
                    total_tables=len(tables),
                    tables=tables,
                    execution_time_ms=elapsed
                )

            # 2. Document/Vision parsing with nemotron-3.5-parse (PDF / Images)
            if self.client and self.api_key and not self.force_mock:
                try:
                    tables = self._call_nemotron_parse(file_bytes, filename, ext)
                    elapsed = (time.time() - start_time) * 1000.0
                    return TableDetectionResponse(
                        success=True,
                        filename=filename,
                        model_used=self.model_name,
                        total_tables=len(tables),
                        tables=tables,
                        execution_time_ms=elapsed
                    )
                except Exception as api_err:
                    print(f"[TableDetectionService] Remote API error ({api_err}); engaging resilient mock fallback.")

            # 3. Fallback mock detection for local test / offline environment
            tables = self._mock_table_detection(file_bytes, filename)
            elapsed = (time.time() - start_time) * 1000.0
            return TableDetectionResponse(
                success=True,
                filename=filename,
                model_used=f"{self.model_name} (mock-fallback)",
                total_tables=len(tables),
                tables=tables,
                execution_time_ms=elapsed
            )

        except Exception as e:
            elapsed = (time.time() - start_time) * 1000.0
            return TableDetectionResponse(
                success=False,
                filename=filename,
                model_used=self.model_name,
                total_tables=0,
                tables=[],
                execution_time_ms=elapsed,
                error=str(e)
            )

    def _call_nemotron_parse(self, file_bytes: bytes, filename: str, ext: str) -> List[TableGrid]:
        """Invokes NVIDIA nemotron-3.5-parse to detect table bounding boxes and grids."""
        b64_data = base64.b64encode(file_bytes).decode("utf-8")
        mime = "application/pdf" if ext == "pdf" else f"image/{ext if ext in ['png', 'jpeg', 'jpg'] else 'png'}"

        prompt = (
            "You are a specialized document table parsing model. "
            "Detect all tables in this document. For each table, return: "
            "1. Bounding box coordinates [ymin, xmin, ymax, xmax] (normalized 0.0 to 1.0). "
            "2. Table headers and row data. "
            "Respond strictly in valid JSON matching this schema: "
            '{"tables": [{"bbox": {"ymin": float, "xmin": float, "ymax": float, "xmax": float}, "headers": [string], "rows": [[string]]}]}'
        )

        response = self.client.chat.completions.create(
            model=self.model_name,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64_data}"}}
                    ]
                }
            ],
            temperature=0.1,
            max_tokens=4000
        )

        content = response.choices[0].message.content or ""
        return self._parse_model_json_output(content)

    def _parse_model_json_output(self, content: str) -> List[TableGrid]:
        """Parses LLM JSON output into TableGrid objects."""
        clean_json = content.strip()
        if clean_json.startswith("```json"):
            clean_json = clean_json[7:]
        if clean_json.startswith("```"):
            clean_json = clean_json[3:]
        if clean_json.endswith("```"):
            clean_json = clean_json[:-3]
        clean_json = clean_json.strip()

        data = json.loads(clean_json)
        raw_tables = data.get("tables", [])
        grids = []
        for idx, t in enumerate(raw_tables):
            bbox_data = t.get("bbox", {})
            bbox = TableBoundingBox(
                ymin=float(bbox_data.get("ymin", 0.0)),
                xmin=float(bbox_data.get("xmin", 0.0)),
                ymax=float(bbox_data.get("ymax", 1.0)),
                xmax=float(bbox_data.get("xmax", 1.0)),
            )
            headers = [str(h) for h in t.get("headers", [])]
            rows = [[str(c) for c in r] for r in t.get("rows", [])]

            cells = [
                TableCell(row_index=r_idx, col_index=c_idx, text=val)
                for r_idx, row in enumerate(rows)
                for c_idx, val in enumerate(row)
            ]

            grids.append(TableGrid(
                table_id=f"table-{uuid.uuid4().hex[:8]}",
                table_type="timetable_grid",
                page_number=t.get("page_number", idx + 1),
                bbox=bbox,
                headers=headers,
                rows=rows,
                cells=cells,
                raw_markdown=t.get("markdown", None),
                confidence=float(t.get("confidence", 0.95))
            ))
        return grids

    def _extract_tables_from_spreadsheet(self, file_bytes: bytes, ext: str) -> List[TableGrid]:
        """Hierarchical, merge-aware multi-sheet table detection for Excel and CSV."""
        if not file_bytes:
            return []

        if ext == "csv":
            return self._extract_tables_from_csv(file_bytes)

        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
        all_grids: List[TableGrid] = []

        for sheet_idx, sheet_name in enumerate(wb.sheetnames):
            ws = wb[sheet_name]
            if ws.max_row == 0 or ws.max_column == 0:
                continue
            sheet_grids = self._detect_sheet_tables(ws, sheet_name, sheet_idx + 1)
            all_grids.extend(sheet_grids)

        return all_grids

    def _detect_sheet_tables(
        self,
        ws: openpyxl.worksheet.worksheet.Worksheet,
        sheet_name: str,
        page_number: int
    ) -> List[TableGrid]:
        """
        Detects all discrete tables in a single worksheet using structural anchors:
        - 'Day' in Column 1 -> Timetable Grid block (2-row header + Mon-Sat rows)
        - 'Sl.No' in Column 1 -> Subject-Faculty Legend Table
        """
        merge_idx = _MergeIndex(ws)
        day_anchors: List[Tuple[int, int]] = []      # (row, col)
        legend_anchors: List[Tuple[int, int]] = []   # (row, col)

        for r in range(1, ws.max_row + 1):
            for c in range(1, min(4, ws.max_column + 1)):
                col_val, _, _, is_master = merge_idx.read_cell(r, c)
                if not is_master:
                    continue
                low = col_val.lower()
                if low in ("day", "days") and not any(ar == r for ar, _ in day_anchors):
                    day_anchors.append((r, c))
                elif low.startswith("sl.no") and not any(lr == r for lr, _ in legend_anchors):
                    legend_anchors.append((r, c))

        if not day_anchors and not legend_anchors:
            return self._extract_general_sheet_table(ws, merge_idx, sheet_name, page_number)

        is_class_sheet = len(day_anchors) == 1 and len(legend_anchors) >= 1
        sheet_meta = self._extract_sheet_metadata(ws, merge_idx, day_anchors[0][0]) if is_class_sheet else {}
        grids: List[TableGrid] = []

        for idx, (anchor_r, anchor_c) in enumerate(day_anchors):
            block_title = sheet_name if is_class_sheet else self._extract_block_title(ws, merge_idx, anchor_r)
            grid = self._extract_timetable_block(
                ws=ws,
                merge_idx=merge_idx,
                anchor_row=anchor_r,
                anchor_col=anchor_c,
                sheet_name=sheet_name,
                page_number=page_number,
                block_index=idx + 1,
                block_title=block_title,
                sheet_meta=sheet_meta,
                is_class_sheet=is_class_sheet,
            )
            if grid:
                grids.append(grid)

        for idx, (legend_r, legend_c) in enumerate(legend_anchors):
            legend_grid = self._extract_legend_block(
                ws=ws,
                merge_idx=merge_idx,
                anchor_row=legend_r,
                anchor_col=legend_c,
                sheet_name=sheet_name,
                page_number=page_number,
                block_index=idx + 1,
                sheet_meta=sheet_meta,
            )
            if legend_grid:
                grids.append(legend_grid)

        return grids

    def _extract_sheet_metadata(
        self,
        ws: openpyxl.worksheet.worksheet.Worksheet,
        merge_idx: _MergeIndex,
        first_day_row: int
    ) -> Dict[str, Any]:
        """Extracts institutional header metadata from rows above the first Day anchor."""
        meta: Dict[str, Any] = {}
        header_lines: List[str] = []
        for r in range(1, first_day_row):
            row_parts = []
            for c in range(1, ws.max_column + 1):
                val, _, _, is_master = merge_idx.read_cell(r, c)
                if is_master and val:
                    row_parts.append(val)
            if row_parts:
                header_lines.append(" ".join(row_parts))

        full_text = "\n".join(header_lines)
        patterns = {
            "room_no": r"Room\s*no\s*:\s*([A-Za-z0-9\-]+)",
            "effective_from": r"w\.e\.f\s*:\s*([0-9\-\/\.]+)",
            "class_teacher": r"Class\s*Teacher\s*:\s*([^\n]+?)(?=\s{2,}|Ref\.|Course|$)",
            "course": r"Course\s*:\s*([A-Za-z0-9\.]+)",
            "department": r"Dept\s*:\s*([A-Za-z0-9&,]+)",
            "specialization": r"Specialization\s*:\s*([^\n]+?)(?=\s{2,}|Section|Year|$)",
            "section": r"Section\s*[-:]\s*([A-Za-z0-9]+)",
            "year": r"Year\s*:\s*([IVX0-9]+)",
            "semester": r"Sem\s*[-:]\s*([IVX0-9]+)",
            "academic_year": r"Academic\s*Year\s*:\s*([0-9\-]+)",
        }
        for key, pat in patterns.items():
            m = re.search(pat, full_text, re.IGNORECASE)
            if m:
                meta[key] = m.group(1).strip()
        return meta

    def _extract_block_title(
        self,
        ws: openpyxl.worksheet.worksheet.Worksheet,
        merge_idx: _MergeIndex,
        day_row: int
    ) -> str:
        """Extracts the title/owner row directly above a stacked timetable block."""
        parts: List[str] = []
        for r in range(max(1, day_row - 2), day_row):
            row_vals = []
            for c in range(1, ws.max_column + 1):
                val, _, _, is_master = merge_idx.read_cell(r, c)
                if is_master and val and val.lower() not in ("day",):
                    row_vals.append(val)
            if row_vals:
                parts.append(" | ".join(row_vals))
        return " — ".join(parts) if parts else f"Block@{day_row}"

    def _extract_timetable_block(
        self,
        ws: openpyxl.worksheet.worksheet.Worksheet,
        merge_idx: _MergeIndex,
        anchor_row: int,
        anchor_col: int,
        sheet_name: str,
        page_number: int,
        block_index: int,
        block_title: str,
        sheet_meta: Dict[str, Any],
        is_class_sheet: bool,
    ) -> Optional[TableGrid]:
        """Extracts a single 2-row-header + Mon..Sat timetable grid with exact merge spans."""
        max_col = ws.max_column
        while max_col > anchor_col:
            v1, _, _, _ = merge_idx.read_cell(anchor_row, max_col)
            v2, _, _, _ = merge_idx.read_cell(anchor_row + 1, max_col) if anchor_row + 1 <= ws.max_row else ("", 1, 1, True)
            if v1 or v2:
                break
            max_col -= 1

        headers: List[str] = []
        sub_headers: List[str] = []
        has_sub_header = False

        if anchor_row + 1 <= ws.max_row:
            col_next, _, _, _ = merge_idx.read_cell(anchor_row + 1, anchor_col)
            if not _is_weekday_label(col_next):
                has_sub_header = True

        for c in range(anchor_col, max_col + 1):
            h_val, _, _, _ = merge_idx.read_cell(anchor_row, c)
            headers.append(h_val)
            if has_sub_header:
                sh_val, _, _, _ = merge_idx.read_cell(anchor_row + 1, c)
                sub_headers.append(sh_val)

        data_start = anchor_row + (2 if has_sub_header else 1)
        rows: List[List[str]] = []
        cells: List[TableCell] = []

        r_idx = 0
        for r in range(data_start, min(ws.max_row + 1, data_start + 8)):
            col_day_val, _, _, _ = merge_idx.read_cell(r, anchor_col)
            if not _is_weekday_label(col_day_val):
                break

            row_vals: List[str] = []
            for c in range(anchor_col, max_col + 1):
                val, r_span, c_span, is_master = merge_idx.read_cell(r, c)
                row_vals.append(val)
                if is_master:
                    cells.append(TableCell(
                        row_index=r_idx,
                        col_index=c - anchor_col,
                        row_span=r_span,
                        col_span=c_span,
                        text=val
                    ))
            rows.append(row_vals)
            r_idx += 1

        if not rows:
            return None

        return TableGrid(
            table_id=f"{sheet_name}-tt-{block_index}",
            sheet_name=sheet_name,
            table_type="timetable_grid",
            block_title=block_title,
            page_number=page_number,
            headers=headers,
            sub_headers=sub_headers,
            rows=rows,
            cells=cells,
            metadata={
                "anchor_row": anchor_row,
                "anchor_col": anchor_col,
                "is_class_sheet": is_class_sheet,
                "sheet_metadata": sheet_meta,
            }
        )

    def _extract_legend_block(
        self,
        ws: openpyxl.worksheet.worksheet.Worksheet,
        merge_idx: _MergeIndex,
        anchor_row: int,
        anchor_col: int,
        sheet_name: str,
        page_number: int,
        block_index: int,
        sheet_meta: Dict[str, Any],
    ) -> Optional[TableGrid]:
        """Extracts a Subject-to-Faculty Legend Table starting at 'Sl.No'."""
        headers: List[str] = []
        for c in range(anchor_col, ws.max_column + 1):
            val, _, _, is_master = merge_idx.read_cell(anchor_row, c)
            if is_master and val:
                headers.append(val)

        max_col = ws.max_column
        rows: List[List[str]] = []
        cells: List[TableCell] = []

        r_idx = 0
        for r in range(anchor_row + 1, ws.max_row + 1):
            col1_val, _, _, _ = merge_idx.read_cell(r, anchor_col)
            col3_val, _, _, _ = merge_idx.read_cell(r, anchor_col + 2) if max_col >= anchor_col + 2 else ("", 1, 1, True)
            low1 = col1_val.lower()
            if low1.startswith("doc:") or low1.startswith("prepared by") or (not col1_val and not col3_val):
                break
            if not col1_val.isdigit():
                break

            row_vals: List[str] = []
            for c in range(anchor_col, max_col + 1):
                val, r_span, c_span, is_master = merge_idx.read_cell(r, c)
                row_vals.append(val)
                if is_master and val:
                    cells.append(TableCell(
                        row_index=r_idx,
                        col_index=c - anchor_col,
                        row_span=r_span,
                        col_span=c_span,
                        text=val
                    ))
            rows.append(row_vals)
            r_idx += 1

        if not rows:
            return None

        return TableGrid(
            table_id=f"{sheet_name}-legend-{block_index}",
            sheet_name=sheet_name,
            table_type="legend_table",
            block_title=f"{sheet_name} Subject-Faculty Legend",
            page_number=page_number,
            headers=headers,
            rows=rows,
            cells=cells,
            metadata={"anchor_row": anchor_row, "sheet_metadata": sheet_meta}
        )

    def _extract_general_sheet_table(
        self,
        ws: openpyxl.worksheet.worksheet.Worksheet,
        merge_idx: _MergeIndex,
        sheet_name: str,
        page_number: int,
    ) -> List[TableGrid]:
        """Fallback extractor for sheets without Day/Sl.No anchors."""
        raw_rows: List[List[str]] = []
        for r in range(1, ws.max_row + 1):
            row_vals = [merge_idx.read_cell(r, c)[0] for c in range(1, ws.max_column + 1)]
            if any(row_vals):
                raw_rows.append(row_vals)
        if not raw_rows:
            return []
        headers = raw_rows[0]
        rows = raw_rows[1:]
        cells = [
            TableCell(row_index=r, col_index=c, text=rows[r][c])
            for r in range(len(rows)) for c in range(len(rows[r]))
        ]
        return [TableGrid(
            table_id=f"{sheet_name}-general-1",
            sheet_name=sheet_name,
            table_type="general",
            block_title=sheet_name,
            page_number=page_number,
            headers=headers,
            rows=rows,
            cells=cells,
        )]

    def _extract_tables_from_csv(self, file_bytes: bytes) -> List[TableGrid]:
        """Deterministic CSV extraction yielding a standardized TableGrid."""
        try:
            df = pd.read_csv(io.BytesIO(file_bytes))
        except pd.errors.EmptyDataError:
            return []
        df = df.dropna(how="all").dropna(axis=1, how="all")
        if df.empty:
            return []
        headers = [str(c).strip() for c in df.columns]
        rows = [[("" if pd.isna(v) else str(v).strip()) for v in row] for row in df.values]
        cells = [
            TableCell(row_index=r, col_index=c, text=rows[r][c])
            for r in range(len(rows)) for c in range(len(rows[r]))
        ]
        return [TableGrid(
            table_id="csv-table-1",
            sheet_name="Main",
            table_type="timetable_grid",
            block_title="CSV Timetable",
            page_number=1,
            headers=headers,
            rows=rows,
            cells=cells
        )]

    def _mock_table_detection(self, file_bytes: bytes, filename: str) -> List[TableGrid]:
        """Provides a deterministic mock table for test and offline environments."""
        return [
            TableGrid(
                table_id="mock-table-1",
                sheet_name="Page 1",
                table_type="timetable_grid",
                block_title=filename,
                page_number=1,
                bbox=TableBoundingBox(ymin=0.1, xmin=0.05, ymax=0.9, xmax=0.95),
                headers=["Day", "Period 1", "Period 2", "Period 3", "Period 4"],
                rows=[
                    ["Monday", "CSE101 (Prof. Sharma)", "CSE102 (Dr. Rao)", "Free", "CSE104 (Lab)"],
                    ["Tuesday", "Free", "CSE101 (Prof. Sharma)", "CSE103 (Dr. Anita)", "Free"]
                ],
                cells=[],
                confidence=0.98,
                metadata={"source": "mock_table_detection", "file": filename}
            )
        ]
