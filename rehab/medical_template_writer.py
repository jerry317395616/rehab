"""Associate an author-owned Writer draft with a Rehab template version."""

from html import escape
from urllib.parse import quote

import frappe

from rehab import medical_templates as templates
from rehab.care_catalog import check_version, rule
from rehab.care_rules import parse_object
from rehab.medical_template_format import validated_html
from rehab.scheduling_writes import atomic_task_action


def editable(data):
    if "suite" not in frappe.get_installed_apps():
        frappe.throw("此站点需要安装 Frappe Suite 才能使用 Writer。")
    data = rule(parse_object, data, "模板编辑请求")
    doc = templates.read(data.get("name"), lock=True)
    check_version(doc, data.get("expected"))
    if doc.authored_by != frappe.session.user or doc.status not in ("Draft", "Rejected"):
        templates.deny()
    return doc, data


def writer_for(doc):
    file = frappe.get_doc("File", doc.writer_file)
    if (not file.is_private or file.owner != doc.authored_by or file.content_doctype != "Writer Document"
            or not file.content_docname):
        templates.deny()
    from suite.drive.api.permissions import user_has_permission

    if not user_has_permission(file, "write"):
        templates.deny()
    writer = frappe.get_doc("Writer Document", file.content_docname)
    writer.check_permission("write")
    return writer


@frappe.whitelist(methods=["POST"])
@atomic_task_action
def open_editor(data):
    template, _ = editable(data)
    if not template.writer_file or not frappe.db.exists("File", template.writer_file):
        from suite.writer.api.docs import create_document

        # The default Suite location is the author's private home folder.
        file = create_document(title=f"病历模板 {template.name} V{template.revision}")
        template.writer_file = file.name
        writer = writer_for(template)
        # Author-only drafts use Writer's native HTML editor, including its native autosave.
        writer.collab = 0
        writer.html = template.rich_body or (
            "".join(f"<p>{escape(line)}</p>" for line in (template.body or "").splitlines()) or "<p></p>"
        )
        writer.save()
        templates.persist(template)
    else:
        writer_for(template)
    return dict(url=f"/writer/w/{quote(template.writer_file, safe='')}", modified=template.modified,
                timezone=frappe.utils.get_system_timezone())


@frappe.whitelist(methods=["POST"])
@atomic_task_action
def save_body(data):
    template, data = editable(data)
    if not template.writer_file:
        frappe.throw("请先打开此模板的 Writer 编辑器。")
    writer = writer_for(template)
    markup, body = rule(validated_html, data.get("html"))
    body = templates.verify_body(body, templates.document_kind(template.document_kind))
    writer.save_html(markup)
    template.update(dict(body=body, rich_body=markup, status="Draft"))
    templates.persist(template)
    return templates.detail(template.name)
