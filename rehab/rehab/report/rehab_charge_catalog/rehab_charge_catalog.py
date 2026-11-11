from rehab import charge_access as A


def execute(filters=None):
    A.require("Item", "read")
    columns = [
        dict(fieldname="name", label="收费编码", fieldtype="Link", options="Item", width=180),
        dict(fieldname="item_name", label="收费名称", fieldtype="Data", width=220),
    ]
    readable = A.fields("Item", ["item_name"])
    return columns, A.query(
        "Item",
        fields=["name", *readable],
        filters={"is_stock_item": 0, "is_sales_item": 1, "is_fixed_asset": 0},
        limit=None,
        order_by="name",
    )
