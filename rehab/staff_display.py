"""Display names for user identities already disclosed by an authorized Rehab API."""

import json

import frappe


USER_FIELDS = frozenset({
    "assigned_to", "assigned_by", "clinical_reviewer", "reviewer", "assigned_reviewer",
    "requested_by", "reviewed_by", "recorded_by", "last_edited_by", "created_by", "draft_editor",
    "actor", "performed_by", "recipient", "accepted_by", "completed_by", "verified_by",
    "submitted_by", "owner", "user", "therapist", "prepared_by", "updated_by", "changed_by",
    "activated_by", "checked_by", "closed_by", "granted_by", "care_contact",
})
JSON_FIELDS = frozenset({
    "before_json", "after_json", "before_snapshot", "after_snapshot", "policy_json", "schema_snapshot",
})


def referenced_users(value):
    """Read identity fields, never infer staff from narrative text or email fields."""
    users = set()

    def walk(item, depth=0):
        if depth > 30:
            return
        if isinstance(item, dict):
            for key, child in item.items():
                if key in USER_FIELDS and isinstance(child, str) and child:
                    users.add(child)
                elif key == "recipients" and isinstance(child, (list, tuple)):
                    users.update(v for v in child if isinstance(v, str) and v)
                elif key in JSON_FIELDS and isinstance(child, str):
                    try:
                        walk(json.loads(child), depth + 1)
                    except (ValueError, TypeError):
                        pass
                if isinstance(child, (dict, list, tuple)):
                    walk(child, depth + 1)
        elif isinstance(item, (list, tuple)):
            for child in item:
                walk(child, depth + 1)

    walk(value)
    return users


def after_request(response, request):
    """Attach presentation metadata without changing IDs, signatures or document data."""
    method = (getattr(frappe.local, "form_dict", None) or {}).get("cmd", "")
    if not method:
        method = request.path.rsplit("/method/", 1)[-1] if "/method/" in request.path else ""
    if (not method.startswith("rehab.") or frappe.session.user == "Guest"
            or response.status_code != 200 or response.mimetype != "application/json"):
        return
    data = response.get_json(silent=True)
    if not isinstance(data, dict) or "message" not in data or data.get("exc"):
        return
    users = referenced_users(data["message"])
    if not users:
        return
    ordered = sorted(users)
    if method.startswith(("rehab.knowledge_api.","rehab.education_api.")):
        # Knowledge responses must not recover restricted User fields through
        # this presentation hook or retain an older authorized name in the UI.
        from rehab.knowledge_sources import authorized_user_names
        names = authorized_user_names(ordered)
        data["_rehab_user_name_ids"] = ordered
    else:
        # Other Rehab APIs retain their existing minimal identity policy.
        names = {}
        for start in range(0, len(ordered), 500):
            for row in frappe.get_all("User", filters={"name": ["in", ordered[start:start + 500]]},
                                      fields=["name", "full_name"], limit_page_length=500):
                names[row.name] = row.full_name or ""
    data["_rehab_user_names"] = names
    response.set_data(frappe.as_json(data))
