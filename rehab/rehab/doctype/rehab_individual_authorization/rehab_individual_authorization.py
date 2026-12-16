"""Individual authorizations for rehabilitation workflows, separate from Frappe roles."""
import hashlib

import frappe
from frappe.model.document import Document
from frappe.utils import getdate, today

from rehab.role_catalog import FUNCTIONS, WEBSITE_IDENTITIES

GRANT = "Rehab Individual Authorization"


def assigned_functions(user,company=None,*,include_scoped=False):
    if not user or user in ("Guest", "Administrator") or not frappe.db.table_exists(GRANT):
        return set()
    identity = frappe.db.get_value("User", user, ["enabled", "user_type"], as_dict=True)
    if not identity or not identity.enabled:
        return set()
    permitted = WEBSITE_IDENTITIES if identity.user_type == "Website User" else (
        FUNCTIONS.keys() - WEBSITE_IDENTITIES if identity.user_type == "System User" else set()
    )
    rows = frappe.get_all(GRANT, filters={"account": user, "enabled": 1}, fields=["function_key", "valid_until", "grant_company"])
    day = getdate(today())
    active = permitted.intersection(r.function_key for r in rows if (not r.grant_company or include_scoped or r.grant_company==company) and (not r.valid_until or getdate(r.valid_until) >= day))
    doctor_functions={"Rehab Chart Reviewer","Rehab Clinical Reviewer"}
    if active & doctor_functions and not physician(user):
        active.difference_update(doctor_functions)
    return active


def physician(user):
    return bool(frappe.db.exists("Role", {"name": "Rehab Physician", "disabled": 0}) and
                frappe.db.exists("Has Role", {"parenttype": "User", "parent": user, "role": "Rehab Physician"}))


class RehabIndividualAuthorization(Document):
    def autoname(self):
        self.name = hashlib.sha256(f"{self.account}\0{self.function_key}".encode()).hexdigest()

    def validate(self):
        actor = frappe.session.user
        if actor != "Administrator" and (
            actor == self.account or "System Manager" not in frappe.get_roles(actor)
        ):
            frappe.throw("需要系统管理授权，且不得为本人办理专项授权。", frappe.PermissionError)
        if self.account in ("Guest", "Administrator") or self.function_key not in FUNCTIONS:
            frappe.throw("请选择有效的实名账号和专项功能。")
        old = self.get_doc_before_save()
        if old and (old.account, old.function_key) != (self.account, self.function_key):
            frappe.throw("请撤销原授权，再为新的账号或功能建立授权。")
        if not self.enabled:
            return
        if self.grant_company and self.function_key not in ("Rehab Chart Reviewer","Rehab Clinical Reviewer","Rehab Refund Reviewer"):
            frappe.throw("该专项沿用原有业务数据范围，不支持单独指定机构。")
        if self.function_key=="Rehab Chart Reviewer" and (not self.grant_company or not self.valid_until):
            frappe.throw("病历审核须指定机构和截止日期。")
        if self.valid_until and getdate(self.valid_until) < getdate(today()):
            frappe.throw("授权截止日期不能早于今天。")
        if self.valid_until and self.function_key in WEBSITE_IDENTITIES:
            frappe.throw("门户和终端身份请通过独立认证维护。")
        # Serialize competing grants and account type changes against the same user.
        rows = frappe.db.sql("select enabled, user_type from tabUser where name=%s for update", (self.account,), as_dict=True)
        if not rows or not rows[0].enabled:
            frappe.throw("该账号未启用。")
        website = self.function_key in WEBSITE_IDENTITIES
        if rows[0].user_type != ("Website User" if website else "System User"):
            frappe.throw("账号类型与所选专项功能不匹配。")
        if website:
            others = frappe.db.sql(
                "select name from `tabRehab Individual Authorization` where account=%s "
                "and function_key!=%s for update", (self.account, self.function_key)
            )
            roles = set(frappe.get_all("Has Role", filters={"parent": self.account, "parenttype": "User"}, pluck="role"))
            allowed = {"All", "Guest", self.function_key}
            if self.function_key == "Rehab Patient Portal":
                allowed.add("Patient")
            if others or roles - allowed:
                frappe.throw("患者门户和签到终端各自需要独立的专用账号。")
            if self.function_key == "Rehab Checkin Terminal" and (
                frappe.db.exists("Patient", {"user_id": self.account}) or
                frappe.db.exists("Rehab Patient Access", {"portal_user": self.account})
            ):
                frappe.throw("患者账号不能用于签到终端。")
            if self.function_key == "Rehab Patient Portal" and (
                frappe.db.exists("Rehab Checkin Station", {"kiosk_user": self.account}) or
                frappe.db.count("Patient", {"user_id": self.account}) > 1
            ):
                frappe.throw("请核对患者账号的唯一关联及终端登记。")
        elif self.function_key in ("Rehab Clinical Reviewer","Rehab Chart Reviewer"):
            if not physician(self.account):
                frappe.throw("临床复核或病历审核须由具有开单医师岗位的账号办理。")
            if self.grant_company:
                from rehab.medical_staff import doctor_account
                if not doctor_account(self.account,self.grant_company):frappe.throw("请核对专项授权机构内的医师档案。")

    def on_update(self):
        frappe.clear_cache(user=self.account)

    def on_trash(self):
        frappe.throw("请停用专项授权以保留授权和撤销记录。")

    def before_rename(self, *args, **kwargs):
        frappe.throw("专项授权记录不能更名。")
