from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field

class TableBoundingBox(BaseModel):
    """Normalized spatial coordinates of a detected table [0.0 - 1.0] or pixel bounds."""
    ymin: float = 0.0
    xmin: float = 0.0
    ymax: float = 0.0
    xmax: float = 0.0

class TableCell(BaseModel):
    """Individual cell representation extracted within a detected table boundary."""
    row_index: int
    col_index: int
    row_span: int = 1
    col_span: int = 1
    text: str = ""
    confidence: float = 1.0

class TableGrid(BaseModel):
    """
    Standardized intermediate table representation output by nemotron-3.5-parse
    or the merge-aware hierarchical spreadsheet detector.
    Contains strictly structural table data without timetable domain entities.
    """
    table_id: str
    sheet_name: Optional[str] = None
    table_type: str = "timetable_grid"  # "timetable_grid" | "legend_table" | "general"
    block_title: Optional[str] = None
    page_number: int = 1
    bbox: Optional[TableBoundingBox] = None
    headers: List[str] = Field(default_factory=list)
    sub_headers: List[str] = Field(default_factory=list)
    rows: List[List[str]] = Field(default_factory=list)
    cells: List[TableCell] = Field(default_factory=list)
    raw_markdown: Optional[str] = None
    confidence: float = 1.0
    metadata: Dict[str, Any] = Field(default_factory=dict)

class TableDetectionResponse(BaseModel):
    """Top-level response produced by the dedicated TableDetectionService."""
    success: bool = True
    stage: str = "table_detection"
    filename: str
    model_used: str
    total_tables: int = 0
    tables: List[TableGrid] = Field(default_factory=list)
    execution_time_ms: float = 0.0
    error: Optional[str] = None
