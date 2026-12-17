"""Dry-run, session-bound confirmation and all-or-nothing writes for service items and prices."""

from datetime import date
import secrets
import frappe
from rehab import charge_access as A, charge_catalog_api as catalog, charge_price_api as P
from rehab.console.console_role_permissions import digest
from rehab.screening_api import atomic

PREFIX = "rehab-charge-preview:"
CODES = tuple(catalog.EXTERNAL_CODES)
ITEM = ("item_name", "item_group", "stock_uom", "description", *CODES)
RATE = ("price_list", "price_list_rate", "valid_from", "valid_upto", "note")
MODES = {
    "items": (*ITEM, *RATE, "disabled"),
    "price": ("item_code", *RATE),
    "adjust": ("item_code", "price_list", "price_list_rate", "valid_from", "note"),
    "codes": ("item_code", *CODES),
}


def iso(x):
    try:
        return date.fromisoformat(str(x)).isoformat()
    except ValueError:
        raise ValueError("日期请使用 YYYY-MM-DD 格式")


def normalize(mode, row, lock):
    row = {k: v for k, v in A.payload(row, set(MODES[mode])).items() if v not in ("", None)}
    op = {}
    result = {}
    if mode == "items":
        A.require("Item", "create")
        values = catalog.values_of({k: v for k, v in row.items() if k in (*ITEM, "disabled")}, True)
        if frappe.db.get_value(
            "Item", dict(item_name=values["item_name"], **catalog.SERVICE), "name", for_update=lock
        ):
            raise ValueError("存在同名收费项目，请先核对目录，必要时区分名称")
        op["values"] = values
        source = frappe._dict(name="", stock_uom=values["stock_uom"], uoms=[])
        result.update(label=values["item_name"], unit=source.stock_uom, group=values["item_group"])
    else:
        source = catalog.item(
            A.text(row.get("item_code")), "write" if mode == "codes" else "read", lock=lock
        )
        allowed = A.fields("Item", ["stock_uom", "item_name"])
        if "stock_uom" not in allowed:
            A.fail("缺少单位权限。", frappe.PermissionError)
        op.update(code=source.name, modified=str(source.modified))
        result.update(
            code=source.name,
            label=source.item_name if "item_name" in allowed else source.name,
            unit=source.stock_uom,
        )
    if mode == "codes":
        values = catalog.values_of({k: row[k] for k in CODES if k in row})
        names = A.fields("Item", list(CODES))
        if set(values) - set(names):
            A.fail("无权查看原对照码。", frappe.PermissionError)
        result["difference"] = [
            f"{catalog.EXTERNAL_CODES[k]} {source.get(k) or '—'} → {v}"
            for k, v in values.items()
            if source.get(k) != v
        ]
        if not result["difference"]:
            raise ValueError("没有需要更新的对照资料")
        op["values"] = values
    elif mode != "items" or any(k in row for k in RATE):
        A.require("Item Price", "create")
        A.require("Item Price", "read")
        if source.get("disabled") or row.get("disabled"):
            raise ValueError("请先启用项目后再定价")
        if not row.get("price_list") or "price_list_rate" not in row or not row.get("valid_from"):
            raise ValueError("请填写价目表、价格及生效日期")
        start = iso(row["valid_from"])
        end = iso(row["valid_upto"]) if row.get("valid_upto") else None
        if end and end < start:
            raise ValueError("截止日期早于生效日期")
        amount = str(A.number(row["price_list_rate"]))
        price_list = A.text(row["price_list"])
        currency = P.selling_list(price_list).currency
        result.update(rate=amount, price_list=price_list, currency=currency, start=start, end=end)
        if mode == "adjust":
            effective = P.current_prices(
                [frappe._dict(name=source.name, stock_uom=source.stock_uom)],
                price_list,
                start,
                lock=lock,
            )[source.name]
            if effective["status"] != "priced":
                raise ValueError("调价日没有唯一原价，请检查日期或改用批量定价")
            old = A.checked("Item Price", effective["name"], "write", lock=lock)
            if start < P.today() or start <= str(old.valid_from or "1900-01-01"):
                raise ValueError("调价日须晚于原价生效日且不可追溯")
            if not {"valid_from", "valid_upto", "price_list_rate"} <= set(
                A.fields("Item Price", P.PRICE_FIELDS, "write")
            ):
                A.fail("无权调整价格。", frappe.PermissionError)
            if A.number(amount) == A.number(old.price_list_rate):
                raise ValueError("新旧价格相同")
            result.update(
                old_rate=str(old.price_list_rate),
                end=str(old.valid_upto) if old.valid_upto else None,
            )
            op["adjust"] = dict(
                name=old.name,
                modified=str(old.modified),
                confirm_name=source.name,
                reason=A.text(row.get("note"), 2000),
                rate=amount,
                valid_from=start,
            )
        else:
            values = {k: v for k, v in row.items() if k in RATE}
            values.update(uom=source.stock_uom, valid_from=start, price_list_rate=amount)
            P.price_values(dict(values), source)
            if mode == "price":
                records = frappe.qb.get_query(
                    "Item Price",
                    filters=P.base_conditions(source.name)
                    | dict(price_list=price_list, uom=source.stock_uom),
                    fields=["valid_from", "valid_upto"],
                    ignore_permissions=True,
                    for_update=lock,
                ).run(as_dict=True)
                if any(
                    str(p.valid_from or "1900-01-01") <= (end or "9999-12-31")
                    and str(p.valid_upto or "9999-12-31") >= start
                    for p in records
                ):
                    raise ValueError("与现有有效期重叠，请核对价格或使用调价功能")
            op["price"] = values
    return op, result


def prepare(raw, lock=False):
    A.require("Item", "read")
    data = A.payload(raw, {"mode", "rows", "token"})
    mode = A.text(data.get("mode"))
    rows = data.get("rows")
    if mode not in MODES or not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        A.fail("请选择办理类型，每批 1 至 100 条。")
    if lock:
        frappe.db.get_value("User", frappe.session.user, "name", for_update=True)
    ops = []
    review = []
    seen = set()
    for i, row in enumerate(rows, 1):
        entry = {"index": i}
        try:
            op, result = normalize(mode, row, lock)
            entry.update(result)
            key = (
                (result.get("code") or result["label"]).casefold(),
                result.get("price_list", "").casefold(),
            )
            if mode == "items":
                key = key[0]
            if key in seen:
                raise ValueError("同批存在重复的项目或项目与价目表组合")
            seen.add(key)
            ops.append(op)
        except frappe.PermissionError:
            entry["error"] = "没有所需的项目、价格或字段权限"
        except frappe.DoesNotExistError:
            entry["error"] = "找不到对应项目或关联资料"
        except (frappe.ValidationError, ValueError) as exc:
            entry["error"] = str(exc)[:240]
        review.append(entry)
    stamp = (
        digest([frappe.session.user, frappe.session.sid, mode, rows, ops, review])
        if len(ops) == len(rows)
        else ""
    )
    return mode, ops, review, stamp


@frappe.whitelist(methods=["POST"])
def preview(data):
    mode, ops, rows, stamp = prepare(data)
    token = secrets.token_hex(32) if stamp else ""
    if token:
        frappe.cache.set_value(PREFIX + token, stamp, expires_in_sec=300)
    return A.no_store(dict(token=token, rows=rows, count=len(ops), mode=mode))


@frappe.whitelist(methods=["POST"])
@atomic
def confirm(data):
    mode, ops, rows, stamp = prepare(data, True)
    token = A.text((frappe.parse_json(data) if isinstance(data, str) else data).get("token"), 64)
    if not stamp or frappe.cache.get_value(PREFIX + token, use_local_cache=False) != stamp:
        A.fail("预览已过期或数据有变化，请重新核对。", frappe.TimestampMismatchError)
    names = []
    for op in ops:
        code = op.get("code")
        if mode == "items":
            code = catalog.create_item(dict(values=op["values"]))["name"]
        if mode == "codes":
            catalog.save_item(dict(item_code=code, modified=op["modified"], values=op["values"]))
        if op.get("price"):
            P.create_price(dict(item_code=code, values=op["price"]))
        if op.get("adjust"):
            P.change_price(op["adjust"])
        names.append(code)
    frappe.cache.delete_value(PREFIX + token)
    return A.no_store(dict(names=names, count=len(names)))
