"""Generate the private Frappe models for the specialty workspace."""
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / 'rehab' / 'rehab' / 'doctype'
SCHEMAS = {
    'Rehab Specialty Record': (
        'SpecialtyRecord',
        'kind menu_code title company department patient encounter_key episode source_doctype source_name '
        'project_key subject_key parent_key owner_actor responsible previous_key status binding_key content_digest',
        'content_json',
    ),
    'Rehab Specialty Event': (
        'SpecialtyAppend',
        'record actor action before_digest after_digest',
        'snapshot_json',
    ),
    'Rehab Specialty Operation': (
        'SpecialtyAppend',
        'actor request_id action request_digest record',
        'receipt_json',
    ),
    'Rehab Specialty Segment': (
        'SpecialtyAppend',
        'record actor external_key sequence capture_time unit payload_digest',
        'payload_json',
    ),
}
LINKS = {'company': 'Company', 'department': 'Medical Department', 'patient': 'Patient',
         'owner_actor': 'User', 'responsible': 'User', 'actor': 'User', 'record': 'Rehab Specialty Record',
         'project_key': 'Rehab Specialty Record', 'subject_key': 'Rehab Specialty Record',
         'parent_key': 'Rehab Specialty Record', 'previous_key': 'Rehab Specialty Record'}
INDEX = {'menu_code', 'kind', 'company', 'patient', 'source_name', 'project_key', 'subject_key',
         'parent_key', 'record', 'responsible', 'status', 'actor'}


def main():
    for name, (base, short, long) in SCHEMAS.items():
        slug = name.lower().replace(' ', '_')
        folder = ROOT / slug
        folder.mkdir(exist_ok=True)
        fields = []
        for key in short.split() + long.split():
            field = {'fieldname': key, 'label': key.replace('_', ' ').title(),
                     'fieldtype': 'Long Text' if key in long.split() else 'Link' if key in LINKS else 'Int' if key == 'sequence' else 'Data',
                     'read_only': 1}
            if key in LINKS:
                field['options'] = LINKS[key]
            if key in INDEX:
                field['search_index'] = 1
            if key == 'binding_key':
                field['unique'] = 1
            fields.append(field)
        spec = {'doctype': 'DocType', 'name': name, 'module': 'Rehab', 'engine': 'InnoDB', 'autoname': 'hash',
                'allow_rename': 0, 'track_changes': 0, 'permissions': [], 'field_order': [f['fieldname'] for f in fields],
                'fields': fields, 'sort_field': 'modified', 'sort_order': 'DESC'}
        (folder / '__init__.py').write_text('', encoding='utf-8')
        (folder / (slug + '.json')).write_text(json.dumps(spec, indent=1)+'\n', encoding='utf-8')
        (folder / (slug + '.py')).write_text(
            f'from rehab.specialty_v14_models import {base}\n\n\nclass {name.replace(" ", "")}({base}):\n    pass\n',
            encoding='utf-8',
        )


if __name__ == '__main__':
    main()
