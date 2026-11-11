from rehab import charge_access as A


def execute(filters=None):
    A.require("Rehab Resource", "read")
    fields = A.fields(
        "Rehab Resource",
        [
            "display_label",
            "resource_name",
            "equipment_category",
            "company",
            "department",
            "enabled",
        ],
    )
    labels = {
        "display_label": "设备编号",
        "resource_name": "设备名称",
        "equipment_category": "设备类型",
        "company": "机构",
        "department": "医疗科室",
        "enabled": "启用",
    }
    columns = [dict(fieldname="name", label="记录编号", fieldtype="Data", width=180)]
    columns += [
        dict(
            fieldname=field,
            label=labels[field],
            fieldtype="Check" if field == "enabled" else "Data",
            width=160,
        )
        for field in fields
    ]
    return columns, A.query(
        "Rehab Resource",
        fields=["name", *fields],
        filters={"resource_type": "Equipment"},
        order_by="name",
        limit=None,
    )
