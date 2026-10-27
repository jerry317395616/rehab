"""Generate only the four private live-service DocTypes."""
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1] / 'rehab/rehab/doctype'


def f(name, kind='Data', options=None, **kwargs):
    result = dict(fieldname=name, label=name, fieldtype=kind, read_only=1, **kwargs)
    if options:
        result['options'] = options
    if name in ('title', 'reason', 'review_note', 'replay_note', 'state_reason', 'revoke_reason'):
        result['ignore_xss_filter'] = 1
    return result


def write(name, fields):
    slug = name.lower().replace(' ', '_')
    folder = ROOT / slug
    folder.mkdir(exist_ok=True)
    (folder / '__init__.py').touch()
    (folder / (slug+'.py')).write_text('from rehab.live_models import LiveDocument\n\nclass '+name.replace(' ', '')+'(LiveDocument):\n    pass\n', encoding='utf-8')
    data = dict(doctype='DocType', name=name, module='Rehab', custom=0, engine='InnoDB', autoname='hash',
        allow_rename=0, track_changes=1, field_order=[x['fieldname'] for x in fields], fields=fields, permissions=[])
    (folder / (slug+'.json')).write_text(json.dumps(data, ensure_ascii=False, indent=1)+'\n', encoding='utf-8')


base = [f('company','Link','Company',reqd=1), f('course','Link','Rehab Live Course',reqd=1,search_index=1)]
request = [f('request_key',unique=1,hidden=1), f('request_digest',hidden=1)]
write('Rehab Live Course', [f('company','Link','Company',reqd=1), f('project','Link','Rehab Discipline Project',reqd=1),
    f('work','Link','Rehab Discipline Work'), f('title',length=200), f('created_by','Link','User'),
    f('last_edited_by','Link','User'), f('status','Select','Draft\nIn Review\nReturned\nApproved\nLive\nEnded\nCancelled\nWithdrawn'),
    f('audience','Select','Public\nWhitelist'), f('starts_at','Datetime'), f('ends_at','Datetime'), f('review_due_on','Date'),
    f('content_json','Code','JSON'), f('content_digest'), *request,
    f('reviewer','Link','User'), f('reviewed_by','Link','User'), f('reviewed_at','Datetime'), f('review_note','Small Text'),
    f('started_by','Link','User'), f('started_at','Datetime'), f('ended_by','Link','User'), f('ended_at','Datetime'),
    f('state_reason','Small Text'), f('segment_count','Int'), f('total_bytes','Long Int'), f('total_duration','Float'),
    f('discontinuities','Int'), f('last_segment_at','Datetime'), f('replay_reviewed_by','Link','User'),
    f('replay_reviewed_at','Datetime'), f('replay_note','Small Text')])
write('Rehab Live Grant', [*base, f('user','Link','User',reqd=1), f('status','Select','Active\nRevoked'), f('valid_until','Date'),
    f('granted_by','Link','User'), f('reason','Small Text'), *request, f('revoked_by','Link','User'),
    f('revoked_at','Datetime'), f('revoke_reason','Small Text')])
write('Rehab Live Segment', [*base, f('sequence','Int'), f('sequence_key',unique=1,hidden=1), f('storage_key',hidden=1),
    f('sha256'), f('byte_size','Int'), f('duration','Float'), f('width','Int'), f('height','Int'),
    f('discontinuity','Check'), f('discontinuity_before','Int'), f('uploaded_by','Link','User'), f('received_at','Datetime')])
write('Rehab Live Event', [*base, f('actor','Link','User'), f('event_time','Datetime'), f('action'),
    f('reason','Small Text'), f('content_digest')])
