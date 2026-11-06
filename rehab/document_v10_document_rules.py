"""Document categories are separate from the broader clinical source catalog."""

DOCUMENT_CATEGORIES=frozenset({'Assessment','Execution','Consent','Communication','Summary'})
PAGE_SIZES=frozenset({20,50,100})

def document_page_size(value=20):
    if isinstance(value,bool) or str(value) not in ('20','50','100'):
        raise ValueError('每页数量仅支持20、50或100条。')
    return int(value)

def document_current_state(row):
    """A read-only label; never change clinical or signature/archive state."""
    if row.get('unavailable'):return 'Unavailable','来源不可用'
    if row.get('kind')=='Source':return 'SourcePending','待核对原始文书'
    archive=row.get('archive_status');signature=row.get('signature_status')
    if signature=='Failed':return 'SignatureFailed','签署核验失败'
    if signature=='Unknown':return 'SignatureUnknown','签署结果待核实'
    if archive=='Failed':return 'ArchiveFailed','归档失败'
    if archive=='Unknown':return 'ArchiveUnknown','归档结果待核实'
    if archive=='Archived':return 'Archived','已归档'
    if archive in ('Requested','Pending','Processing'):return 'Archiving','归档处理中'
    if signature=='Complete':return 'SignatureComplete','签署完整'
    state=row.get('workflow_status') or row.get('status')
    if state=='Draft':return 'Draft','草稿'
    if state=='Returned':return 'Returned','退回修改'
    pending=[r for r in row.get('chain',[]) if r.get('status')=='Pending']
    if any(r.get('role')!='Patient' for r in pending):return 'ClinicianPending','待医护签署'
    if any(r.get('role')=='Patient' for r in pending):return 'PatientPending','待患者确认'
    if state=='Pending Signature':return 'ClinicianPending','待医护签署'
    return state or 'Unknown',{'Completed':'已完成','Cancelled':'已作废'}.get(state,'待核对')

def document_status_matches(row,selected=''):
    if not selected:return True
    selected='Complete' if selected=='Signed' else selected
    if selected in {'Unavailable','SourcePending','Draft','Returned','ClinicianPending','PatientPending','SignatureComplete','SignatureFailed','SignatureUnknown','Archiving','ArchiveFailed','ArchiveUnknown','Archived'}:
        return selected==document_current_state(row)[0]
    return selected in (document_current_state(row)[0],row.get('status'),row.get('signature_status'),row.get('archive_status'))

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
