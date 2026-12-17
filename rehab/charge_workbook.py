"""Bounded, formula-free XLSX exchanges. Binary content is never saved as a public File."""

import base64
from datetime import date, datetime
from io import BytesIO
from zipfile import ZipFile
import frappe
from rehab import charge_access as A, charge_batch as batch, charge_workspace as W

HEADERS = dict(
    item_code="收费编码",
    item_name="收费项目名称",
    item_group="项目分组",
    stock_uom="计价单位",
    description="项目说明",
    price_list="销售价目表",
    price_list_rate="单价",
    valid_from="生效日期",
    valid_upto="截止日期",
    note="价格依据或调价原因",
    disabled="项目状态",
    period="价格状态",
    currency="币种",
    **batch.catalog.EXTERNAL_CODES,
)
FORMATS = {k: [f for f in cols if f != "disabled"] for k, cols in batch.MODES.items()}


def workbook(columns, rows, headers=HEADERS, title="收费项目"):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = title
    ws.freeze_panes = "B2"
    for j, col in enumerate(columns, 1):
        ws.column_dimensions[get_column_letter(j)].width = (
            32
            if col in ("item_name", "note", "description")
            else max(18, len(headers[col]) * 2 + 4)
        )
    for i, record in enumerate([headers, *rows], 1):
        for j, key in enumerate(columns, 1):
            value = record.get(key)
            cell = ws.cell(i, j)
            if value is not None:
                cell.value = str(value)
                cell.data_type = "s"
            cell.alignment = Alignment(vertical="center")
            if i == 1:
                cell.fill = PatternFill("solid", fgColor="14786C")
                cell.font = Font(bold=True, color="FFFFFF")
        ws.row_dimensions[i].height = 26 if i == 1 else 21
    ws.auto_filter.ref = ws.dimensions
    out = BytesIO()
    wb.save(out)
    return A.no_store(dict(file=base64.b64encode(out.getvalue()).decode(), count=len(rows)))


def check_mode(mode):
    A.require("Item", "read")
    if mode not in FORMATS:
        A.fail("请选择正确的模板。")
    if mode == "items":
        A.require("Item", "create")
    if mode == "codes":
        A.require("Item", "write")
    if mode in ("price", "adjust"):
        A.require("Item Price", "read")
        A.require("Item Price", "create")
    if mode == "adjust":
        A.require("Item Price", "write")


@frappe.whitelist(methods=["POST"])
def download(data):
    data = A.payload(data, {"mode", "filters"})
    mode = A.text(data.get("mode"))
    if mode != "export":
        check_mode(mode)
        return workbook(FORMATS[mode], [])
    A.require("Item", "export")
    filters = A.payload(
        data.get("filters", {}),
        {
            "keyword",
            "item_group",
            "disabled",
            "price_list",
            "on_date",
            "focus",
            "sort_field",
            "sort_order",
        },
    )
    if filters.get("focus", "all") in ("review", "unlinked"):
        A.require(W.ORDER, "export")
        A.require(W.THERAPY, "export")
    rows, _ = W.select_rows(**filters, export=True)
    if len(rows) > 5000:
        A.fail("一次最多导出 5000 行，请缩小范围。")
    columns = ["item_code", *A.fields("Item", [*batch.ITEM, "disabled"])]
    if filters.get("price_list"):
        columns.extend(
            ("price_list", "price_list_rate", "currency", "period", "valid_from", "valid_upto")
        )
    for row in rows:
        row.item_code = row.name
        if "disabled" in row:
            row.disabled = "停用" if row.disabled else "启用"
        if row.get("price"):
            p = row.price
            row.update(
                price_list=filters["price_list"],
                price_list_rate=p.get("amount"),
                currency=p.get("currency"),
                period=W.PERIODS[p["period"]],
                valid_from=p.get("valid_from"),
                valid_upto=p.get("valid_upto"),
            )
    return workbook(columns, rows)


def parse_sheet(blob, columns, headers=HEADERS, *, numbered=False):
    from openpyxl import load_workbook

    if not isinstance(blob, str) or len(blob) > 1400000:
        raise ValueError
    stream = BytesIO(base64.b64decode(blob, validate=True))
    with ZipFile(stream) as z:
        if len(z.infolist()) > 120 or sum(i.file_size for i in z.infolist()) > 6000000:
            raise ValueError
        for entry in z.infolist():
            if entry.filename.lower().endswith((".xml", ".rels")):
                xml = z.read(entry).lower()
                if (
                    b"<!doctype" in xml
                    or b"<!entity" in xml
                    or b"\x00" in xml
                    or b'targetmode="external"' in xml
                ):
                    raise ValueError
            elif entry.filename.lower().endswith((".bin", ".vba")):
                raise ValueError
    stream.seek(0)
    wb = load_workbook(stream, read_only=True, keep_links=False, data_only=False)
    try:
        if len(wb.worksheets) != 1:
            raise ValueError
        ws = wb.active
        if (ws.max_column or 0) > len(columns) or (ws.max_row or 0) > 101:
            raise ValueError
        ws.reset_dimensions()
        result = []
        for i, row in enumerate(ws.iter_rows(max_col=len(columns) + 1, max_row=102)):
            if any(v.data_type in ("f", "e") for v in row) or row[-1].value is not None:
                raise ValueError
            cells = [
                (
                    str(v.value)[:10]
                    if isinstance(v.value, (date, datetime))
                    else str(v.value).strip()
                )
                if v.value is not None
                else ""
                for v in row[:-1]
            ]
            if not i:
                if cells != [headers[k] for k in columns]:
                    raise ValueError
            elif any(cells):
                if i > 100:
                    raise ValueError
                result.append(dict(zip(columns, cells)))
                if numbered:
                    result[-1]['line'] = i + 1
        if not result:
            raise ValueError
        return result
    finally:
        wb.close()


@frappe.whitelist(methods=["POST"])
def read_file(data):
    data = A.payload(data, {"mode", "file"})
    mode = A.text(data.get("mode"))
    check_mode(mode)
    try:
        rows = parse_sheet(data["file"], FORMATS[mode])
    except Exception:
        A.fail("请使用对应的单表 Excel 模板，保留表头，最多 100 行，不含公式、外部链接或宏。")
    return A.no_store(dict(rows=rows))
