"""Personal nursing report views stored with Frappe's existing user defaults."""
import json
import frappe
from rehab.care_catalog import require_access, rule
from rehab.nursing_rules import DIMENSION_LABELS, PERIODS, report_view
from rehab.scheduling_writes import controlled_write

KEY="rehab_nursing_report_views_v1"


def views(lock=False):
    rows=frappe.db.sql("select defvalue from `tabDefaultValue` where parent=%s and defkey=%s"+(" for update" if lock else ""),
        (frappe.session.user,KEY))
    if not rows:return []
    if len(rows)!=1:frappe.throw("个人护理统计配置存在冲突，请联系管理员处理。")
    try:
        value=json.loads(rows[0][0])
        if not isinstance(value,list) or len(value)>20:raise ValueError()
        result=[report_view(row['title'],row['period'],row['dimensions']) for row in value]
        if len({row['title'] for row in result})!=len(result):raise ValueError()
        return result
    except (ValueError,TypeError,KeyError):frappe.throw("个人护理统计配置无效，请联系管理员处理。")


@frappe.whitelist()
def get_options():
    require_access()
    return {"dimensions":[{"value":key,"label":label} for key,label in DIMENSION_LABELS.items()],
        "periods":list(PERIODS),"views":views(),"maximum_views":20}


@frappe.whitelist(methods=["POST"])
@controlled_write
def save_view(title,period,dimensions):
    require_access();value=rule(report_view,title,period,dimensions)
    frappe.db.sql("select name from `tabUser` where name=%s for update",(frappe.session.user,))
    current=views(lock=True);found=next((i for i,row in enumerate(current) if row['title']==value['title']),None)
    if found is None:
        if len(current)>=20:frappe.throw("最多保存 20 个个人护理统计视图。")
        current.append(value)
    else:current[found]=value
    frappe.defaults.set_user_default(KEY,json.dumps(current,ensure_ascii=False),user=frappe.session.user)
    return {"views":current}


@frappe.whitelist(methods=["POST"])
@controlled_write
def delete_view(title):
    require_access()
    if not isinstance(title,str) or not title or len(title)>80:frappe.throw("统计视图名称无效。")
    frappe.db.sql("select name from `tabUser` where name=%s for update",(frappe.session.user,))
    current=views(lock=True);remaining=[row for row in current if row['title']!=title]
    if len(current)==len(remaining):frappe.throw("该个人统计视图不存在。")
    frappe.defaults.set_user_default(KEY,json.dumps(remaining,ensure_ascii=False),user=frappe.session.user)
    return {"views":remaining}
