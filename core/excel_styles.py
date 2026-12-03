"""Cell-styling helpers shared by the Excel builders (core/output_builder.py,
core/impact_output_builder.py).

openpyxl is imported inside each function, not at module level, so importing a builder stays as
cheap as it was before these helpers were extracted. Nothing here saves a workbook: every builder
still calls core.excel_safety.harden_workbook(wb) itself, immediately before wb.save(...).
"""
from functools import lru_cache
from typing import Any, Dict, Iterable, Optional

WHITE = "FFFFFF"


@lru_cache(maxsize=1)
def thin_border() -> Any:
    """The light-grey thin border used on every data and header cell."""
    from openpyxl.styles import Border, Side
    side = Side(style="thin", color="CCCCCC")
    return Border(left=side, right=side, top=side, bottom=side)


def solid(color: str) -> Any:
    """A solid PatternFill of the given hex colour."""
    from openpyxl.styles import PatternFill
    return PatternFill("solid", fgColor=color)


def style_header(cell: Any, fill: Any, size: int = 9, color: str = WHITE, bold: bool = True) -> None:
    """Style a table header cell: bold white text, centred, wrapped, bordered."""
    from openpyxl.styles import Alignment, Font
    cell.fill = fill
    cell.font = Font(bold=bold, size=size, color=color)
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    cell.border = thin_border()


def style_data(cell: Any, fill: Any = None, size: int = 9, bold: bool = False, align: str = "left") -> None:
    """Style a body cell: top-aligned, wrapped, bordered, with an optional row fill."""
    from openpyxl.styles import Alignment, Font
    if fill:
        cell.fill = fill
    cell.font = Font(size=size, bold=bold)
    cell.alignment = Alignment(horizontal=align, vertical="top", wrap_text=True)
    cell.border = thin_border()


def style_badge(cell: Any, fill_color: str, font_color: str = WHITE, wrap: bool = True) -> None:
    """Colour-coded status cell (severity, priority, evidence tier): bold, centred, top-aligned."""
    from openpyxl.styles import Alignment, Font
    cell.fill = solid(fill_color)
    cell.font = Font(bold=True, size=9, color=font_color)
    cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True if wrap else None)
    cell.border = thin_border()


def style_label(cell: Any, fill: Any, wrap: Optional[bool] = True) -> None:
    """Bold grey label cell on the left of a label/value row on a summary sheet."""
    from openpyxl.styles import Alignment, Font
    cell.fill = fill
    cell.font = Font(bold=True, size=9)
    cell.border = thin_border()
    cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=wrap)


def style_banner(cell: Any, fill_color: str, size: int, wrap: bool = False) -> None:
    """Full-width white-on-colour banner text (title, risk level, warnings), centred."""
    from openpyxl.styles import Alignment, Font
    cell.fill = solid(fill_color)
    cell.font = Font(bold=True, size=size, color=WHITE)
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True if wrap else None)


def write_stat_tile(ws: Any, column: int, label_row: int, label: str, value: Any, fill: Any,
                    value_size: int) -> None:
    """One summary tile: a label cell on `label_row` and a large value cell on the row below."""
    from openpyxl.styles import Alignment, Font
    centred = Alignment(horizontal="center", vertical="center")
    label_cell = ws.cell(row=label_row, column=column, value=label)
    label_cell.fill = fill
    label_cell.font = Font(bold=True, size=9, color=WHITE)
    label_cell.alignment = centred
    label_cell.border = thin_border()
    value_cell = ws.cell(row=label_row + 1, column=column, value=value)
    value_cell.fill = fill
    value_cell.font = Font(bold=True, size=value_size, color=WHITE)
    value_cell.alignment = centred
    value_cell.border = thin_border()


def set_col_widths(ws: Any, widths: Dict[int, float]) -> None:
    """Set column widths from a {1-based column index: width} mapping."""
    from openpyxl.utils import get_column_letter
    for col, width in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = width


def write_header_row(ws: Any, headers: Iterable[str], fill: Any, widths: Dict[int, float],
                     height: float = 28) -> None:
    """Write the row-1 header cells, set the header height and the column widths."""
    for col_idx, header in enumerate(headers, 1):
        style_header(ws.cell(row=1, column=col_idx, value=header), fill=fill)
    ws.row_dimensions[1].height = height
    set_col_widths(ws, widths)


def write_empty_row(ws: Any, col_count: int, message: str = "No items identified for this release.") -> None:
    """Write a graceful 'no data' row spanning all columns."""
    from openpyxl.styles import Alignment, Font
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=col_count)
    cell = ws.cell(row=2, column=1, value=message)
    cell.fill = solid("F9F9F9")
    cell.font = Font(italic=True, size=9, color="888888")
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    cell.border = thin_border()
    ws.row_dimensions[2].height = 28 if len(message) < 160 else 44


def write_styled_rows(ws: Any, entries: Iterable[tuple]) -> None:
    """Write body rows from (row_number, values, row_fill, height, overrides) tuples.

    `overrides` maps a 1-based column to a callable(cell) that replaces the default body
    styling for that column; every other column gets style_data with the row fill."""
    for row_idx, values, row_fill, height, overrides in entries:
        for col_idx, val in enumerate(values, 1):
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            override = overrides.get(col_idx)
            if override:
                override(cell)
            else:
                style_data(cell, fill=row_fill)
        ws.row_dimensions[row_idx].height = height


def filter_ref(ncols: int, last_row: int) -> str:
    """Auto-filter range A1:<last column><last_row> over a header row plus body."""
    from openpyxl.utils import get_column_letter
    return f"A1:{get_column_letter(ncols)}{last_row}"
