"""Document categories are separate from the broader clinical source catalog."""

DOCUMENT_CATEGORIES=frozenset({'Assessment','Execution','Consent','Communication','Summary'})

def document_category(value):
    category='Assessment' if value=='AssessmentRevision' else value
    return category if category in DOCUMENT_CATEGORIES else None

def document_type_matches(value,selected=''):
    category=document_category(value)
    if not category:return False
    if not selected:return True
    if selected=='CommunicationSummary':return category in ('Communication','Summary')
    return category==document_category(selected)

def staff_display_rows(rows,names):
    """Build display copies; keep stored user IDs and fact digests untouched."""
    result=[]
    for row in rows:
        item=dict(row)
        if 'assigned_to' in item:
            user=item.pop('assigned_to');item['assigned_to_name']=names.get(user) or '姓名未登记'
        result.append(item)
    return result
