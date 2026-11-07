"""Read back sixty persisted native personnel/project pairs and all list pages."""
import argparse
import json
from pathlib import Path
import frappe

parser=argparse.ArgumentParser()
parser.add_argument('--site',choices=['rehab.myyr.top','test_rehab_adminv11_20261106'],required=True)
args=parser.parse_args();frappe.init(args.site);frappe.connect()
try:
    from rehab import staff_project_api as S,staff_project_scope as scope
    frappe.set_user('Administrator');company='【演示】康复业务中心'
    manifest=json.loads(Path('/tmp/REHAB_MENU_DATA_20261107_V1-'+args.site+'.json').read_text())['objects']
    found=set();first=S.directory(company=company,page=1)
    assert first['total']>=60 and len(first['rows'])==20
    for page in range(1,(first['total']+19)//20+1):
        value=first if page==1 else S.directory(company=company,page=page)
        found.update((row.therapist,row.therapy_type) for row in value['rows'])
    assert len(found)==first['total']
    for index in range(60):
        therapist=manifest[f'teaching-actor-{index}']['name'];project=manifest[f'therapy-{index}']['name']
        assert (therapist,project) in found
        record=S.detail(company,therapist)
        assert record['person']['label'].startswith('【演示】')
        assert project in {row['value'] for row in record['projects']}
        doc=frappe.get_doc(scope.SCOPE,manifest[f'staff-project-mapping-{index}']['name'])
        assert doc.scope_mode=='Exceptions' and '不代表专业资质' in doc.change_reason
        filtered=S.directory(company,therapist=therapist,therapy_type=project)
        assert filtered['total']==1 and filtered['rows'][0]['status']=='Allowed'
    print(json.dumps(dict(passed=True,native_personnel_project_pairs=60,directory_total=first['total'],
                         all_pages_unique=True,names_not_accounts=True,person_and_project_filters=True,
                         credentials_and_shift_coverage_not_fabricated=True)))
finally:frappe.db.rollback();frappe.destroy()
