import io
from datetime import datetime
from typing import List, Dict, Any
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from fpdf import FPDF
from openpyxl.cell import WriteOnlyCell
from openpyxl.utils import get_column_letter
from app.config import FONTS_DIR
from app.utils import now_city


def _setup_pdf(orientation: str = "P") -> FPDF:
    pdf = FPDF(orientation=orientation, unit="mm", format="A4")
    reg_path = FONTS_DIR / "HelveticaRegular.ttf"
    bold_path = FONTS_DIR / "HelveticaBold.ttf"
    pdf.add_font("HelvCyr", "", str(reg_path))
    pdf.add_font("HelvCyr", "B", str(bold_path))
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    return pdf


def _excel_styles():
    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    header_fill = PatternFill("solid", fgColor="0EA5E9")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    title_font = Font(bold=True, size=13)
    return border, header_fill, header_font, title_font


def build_consumption_excel(title: str, rows: List[Dict[str, Any]], is_summary: bool) -> bytes:
    wb = Workbook(write_only=True)
    ws = wb.create_sheet(title="Потребление")
    border, header_fill, header_font, title_font = _excel_styles()

    if is_summary:
        headers = ["ШУНО №", "Объект", "Адрес", "Нач. показания (кВт·ч)", "Кон. показания (кВт·ч)", "Расход за период (кВт·ч)"]
        widths = [12, 20, 38, 24, 24, 26]
    else:
        headers = ["ШУНО №", "Адрес", "Время", "Показания (кВт·ч)", "Потребление (кВт·ч)"]
        widths = [12, 36, 22, 22, 22]

    for col_idx, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = w

    t_cell = WriteOnlyCell(ws, value=title)
    t_cell.font = title_font
    ws.append([t_cell])
    ws.append([])

    hdr_cells = []
    for h in headers:
        c = WriteOnlyCell(ws, value=h)
        c.fill = header_fill
        c.font = header_font
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border
        hdr_cells.append(c)
    ws.append(hdr_cells)

    for r in rows:
        if is_summary:
            vals = [
                r.get("shuno_number", ""),
                r.get("object_name", ""),
                r.get("address", ""),
                r.get("min_reading", 0),
                r.get("max_reading", 0),
                r.get("total_consumption", 0),
            ]
        else:
            vals = [
                r.get("shuno_number", ""),
                r.get("address", ""),
                r.get("time", ""),
                r.get("reading", 0),
                r.get("consumption", 0),
            ]
        row_cells = []
        for v in vals:
            cell = WriteOnlyCell(ws, value=v)
            cell.border = border
            row_cells.append(cell)
        ws.append(row_cells)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_consumption_pdf(title: str, rows: List[Dict[str, Any]], is_summary: bool) -> bytes:
    pdf = _setup_pdf(orientation="L" if is_summary else "P")
    pdf.set_font("HelvCyr", "B", 13)
    pdf.multi_cell(0, 7, title, align="L")
    pdf.ln(3)

    pdf.set_font("HelvCyr", "B", 9)
    pdf.set_fill_color(14, 165, 233)
    pdf.set_text_color(255, 255, 255)

    if is_summary:
        cols = [("ШУНО", 20), ("Объект", 38), ("Адрес", 95), ("Нач. кВт·ч", 38), ("Кон. кВт·ч", 38), ("Расход кВт·ч", 42)]
    else:
        cols = [("ШУНО", 18), ("Адрес", 65), ("Время", 42), ("Показания", 32), ("Расход кВт·ч", 32)]

    for h, w in cols:
        pdf.cell(w, 8, h, border=1, align="C", fill=True)
    pdf.ln()

    pdf.set_font("HelvCyr", "", 8)
    pdf.set_text_color(20, 20, 20)
    for r in rows[:1500]:
        if is_summary:
            vals = [
                str(r.get("shuno_number", "")),
                str(r.get("object_name", ""))[:22],
                str(r.get("address", ""))[:52],
                f"{r.get('min_reading', 0):.2f}",
                f"{r.get('max_reading', 0):.2f}",
                f"{r.get('total_consumption', 0):.3f}",
            ]
        else:
            vals = [
                str(r.get("shuno_number", "")),
                str(r.get("address", ""))[:36],
                str(r.get("time", "")),
                f"{r.get('reading', 0):.2f}",
                f"{r.get('consumption', 0):.3f}",
            ]
        for val, (_, w) in zip(vals, cols):
            pdf.cell(w, 6.5, val, border=1)
        pdf.ln()

    return bytes(pdf.output())


def build_generic_excel(title: str, headers: List[str], widths: List[int], matrix: List[List[Any]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Отчет"
    border, header_fill, header_font, title_font = _excel_styles()

    ws["A1"] = title
    ws["A1"].font = title_font
    ws.append([])
    ws.append(headers)
    for idx, w in enumerate(widths, start=1):
        cell = ws.cell(row=3, column=idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[cell.column_letter].width = w

    for row in matrix:
        ws.append(row)
        r_idx = ws.max_row
        for c_idx in range(1, len(headers) + 1):
            ws.cell(row=r_idx, column=c_idx).border = border

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_generic_pdf(title: str, cols: List[tuple], matrix: List[List[str]]) -> bytes:
    pdf = _setup_pdf(orientation="L")
    pdf.set_font("HelvCyr", "B", 13)
    pdf.multi_cell(0, 7, title)
    pdf.ln(3)

    pdf.set_font("HelvCyr", "B", 9)
    pdf.set_fill_color(14, 165, 233)
    pdf.set_text_color(255, 255, 255)
    for h, w in cols:
        pdf.cell(w, 8, h, border=1, align="C", fill=True)
    pdf.ln()

    pdf.set_font("HelvCyr", "", 8)
    pdf.set_text_color(20, 20, 20)
    for row in matrix[:1500]:
        for val, (_, w) in zip(row, cols):
            max_chars = max(8, int(w * 0.55))
            pdf.cell(w, 6.5, str(val)[:max_chars], border=1)
        pdf.ln()

    return bytes(pdf.output())


def build_work_order_pdf(header_title: str, items: List[Dict[str, str]], assignee_name: str = "") -> bytes:
    """Печатная форма «Заявка на ремонт» (по наряду или выбранным инцидентам)."""
    pdf = _setup_pdf(orientation="P")
    now_str = now_city().strftime("%d.%m.%Y %H:%M")

    pdf.set_font("HelvCyr", "B", 15)
    pdf.cell(0, 9, header_title, align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("HelvCyr", "", 11)
    pdf.cell(0, 7, f"Дата формирования: {now_str}", align="C", new_x="LMARGIN", new_y="NEXT")
    if assignee_name:
        pdf.cell(0, 7, f"Назначено: {assignee_name}", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    cols = [("№", 12), ("ШУНО / Объект", 42), ("Адрес", 60), ("Описание неисправности", 76)]
    pdf.set_font("HelvCyr", "B", 10)
    pdf.set_fill_color(220, 38, 38)
    pdf.set_text_color(255, 255, 255)
    for h, w in cols:
        pdf.cell(w, 8, h, border=1, align="C", fill=True)
    pdf.ln()

    pdf.set_font("HelvCyr", "", 9)
    pdf.set_text_color(15, 15, 15)
    for idx, it in enumerate(items, start=1):
        pdf.cell(12, 8, str(idx), border=1, align="C")
        pdf.cell(42, 8, str(it.get("object", ""))[:24], border=1)
        pdf.cell(60, 8, str(it.get("address", ""))[:34], border=1)
        pdf.cell(76, 8, str(it.get("issue", ""))[:44], border=1)
        pdf.ln()

    pdf.ln(14)
    pdf.set_font("HelvCyr", "B", 10)
    pdf.cell(0, 8, "Ответственный за ремонт: ____________________________________ (ФИО / подпись)", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.cell(0, 8, "Оператор-диспетчер:        ____________________________________ (ФИО / подпись)", new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def build_readings_on_time_excel(title: str, rows: List[Dict[str, Any]]) -> bytes:
    """Формирует ведомость показаний счётчиков на момент времени (в точности по образцу Energy)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Показания на время"
    thin = Side(border_style="thin", color="000000")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    header_fill = PatternFill("solid", fgColor="F1F5F9")
    header_font = Font(bold=True, color="000000", size=11)
    title_font = Font(bold=True, size=12)

    ws["A1"] = title
    ws["A1"].font = title_font
    ws.append([])

    headers = ["Серийный номер", "Прибор", "Адрес", "Объект", "Показания", "Ед. измер.", "Дата"]
    widths = [22, 16, 38, 22, 18, 12, 22]
    ws.append(headers)

    for idx, w in enumerate(widths, start=1):
        cell = ws.cell(row=3, column=idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.border = border
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[cell.column_letter].width = w

    for r in rows:
        val = r.get("reading")
        ws.append(
            [
                r.get("serial_number", ""),
                r.get("device_name", "Меркурий 1"),
                r.get("address", ""),
                r.get("object_name", ""),
                val if val is not None else "—",
                r.get("unit", "кВтч"),
                r.get("reading_at", ""),
            ]
        )
        r_idx = ws.max_row
        for c_idx in range(1, 8):
            c = ws.cell(row=r_idx, column=c_idx)
            c.border = border
            if c_idx in (1, 2, 6, 7):
                c.alignment = Alignment(horizontal="center")
            elif c_idx == 5 and val is not None:
                c.number_format = "0.000"
                c.alignment = Alignment(horizontal="right")

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_readings_on_time_pdf(title: str, rows: List[Dict[str, Any]]) -> bytes:
    pdf = _setup_pdf(orientation="L")
    pdf.set_font("HelvCyr", "B", 12)
    pdf.cell(0, 8, title, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    cols = [
        ("Серийный номер", 38, "C"),
        ("Прибор", 28, "C"),
        ("Адрес", 82, "C"),
        ("Объект", 40, "C"),
        ("Показания", 32, "R"),
        ("Ед. изм.", 18, "C"),
        ("Дата", 38, "C"),
    ]
    pdf.set_font("HelvCyr", "B", 9)
    pdf.set_fill_color(241, 245, 249)
    pdf.set_text_color(0, 0, 0)
    for h, w, _ in cols:
        pdf.cell(w, 8, h, border=1, align="C", fill=True)
    pdf.ln()

    pdf.set_font("HelvCyr", "", 8.5)
    for r in rows[:2000]:
        val = r.get("reading")
        val_str = f"{val:.3f}".replace(".", ",") if val is not None else "—"
        vals = [
            str(r.get("serial_number", ""))[:22],
            str(r.get("device_name", "Меркурий 1"))[:16],
            str(r.get("address", ""))[:46],
            str(r.get("object_name", ""))[:22],
            val_str,
            str(r.get("unit", "кВтч")),
            str(r.get("reading_at", "")),
        ]
        for v_txt, (_, w, al) in zip(vals, cols):
            pdf.cell(w, 6.5, v_txt, border=1, align=al)
        pdf.ln()

    return bytes(pdf.output())
