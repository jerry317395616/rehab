"""Persisted clinical reading drafts: source/category queries and retained CRUD.

Never publishes, sends, signs or executes medical content. The optional exercise
creates disposable demonstration copies and discards them through the native API.
"""
import argparse
import copy
import json
from pathlib import Path
from uuid import uuid4
import frappe
from rehab.clinical_content_samples import articles, load_pack, TAG
from rehab.knowledge_rules import canonical
from rehab.assessment_rules import digest


def main(site, exercise=False):
    from rehab import knowledge_api as K, education_api as E
    from rehab.knowledge_rules import ARTICLE
    frappe.set_user('Administrator')
    objects = json.loads(Path('/tmp/REHAB_MENU_DATA_20261107_V1-'+site+'.json').read_text())['objects']
    company = '【演示】康复业务中心'
    samples = list(articles(frappe.utils.nowdate()))
    report = dict(passed=False, institution=company, source_count=len(load_pack()['sources']),
                  clinical_drafts=0, patient_education_drafts=0, expired_source_flags=0, exercised=[])
    for sample in samples:
        result = K.get_article(objects[sample['key']]['name'])
        row, content = result['article'], result['content']
        assert row['company'] == company and row['status'] == 'Draft'
        assert canonical(content) == canonical(sample['content']) and row['content_digest'] == digest(content)
        assert result['can_edit'] and not result['can_review']
        assert not row['public_access'] and not row['published_at'] and not row['reviewed_at']
        assert content['rights_basis'] == 'Reference' and content['references'] and TAG in content['tags']
        assert content['category'] and content['impairment'] and len(content['blocks']) >= 5
        assert len(K.get_history(row['name'])['events']) == 1
        report['clinical_drafts' if row['audience'] == 'Professional' else 'patient_education_drafts'] += 1
        if sample['source_overdue']:
            assert '来源待复核' in content['tags'] and '已过' in content['references'][0]['note']
            report['expired_source_flags'] += 1
    for audience in ('Professional', 'Education'):
        pages = [K.get_catalog(company=company,audience=audience,status='Draft',search=TAG,page=page) for page in (1,2,3)]
        assert all(page['total'] == 60 and len(page['articles']) == 20 for page in pages)
        assert len({row['name'] for page in pages for row in page['articles']}) == 60
        filtered = K.get_catalog(company=company,audience=audience,status='Draft',search=TAG,
                                 category='帕金森病',impairment='日常活动受限')
        assert filtered['total'] == 1 and filtered['articles'][0]['category'] == '帕金森病'
        no_publications = K.get_catalog(company=company,audience=audience,status='Published',search=TAG)
        assert no_publications['total'] == 0
    # The actual sender directory must not offer any of the unreviewed medical drafts.
    assert E.get_articles(company=company,search=TAG)['total'] == 0
    if exercise:
        for audience in ('Professional', 'Education'):
            sample = next(row for row in samples if row['content']['audience'] == audience)
            content = copy.deepcopy(sample['content'])
            content['title'] = '【演示】临床资料闭环核验 '+uuid4().hex[:12]
            content['tags'] = ['【演示】临床内容交互核验']
            first = K.create_article(company,content,uuid4().hex);frappe.db.commit()
            name = first['article']['name']
            content['blocks'].append(dict(key='qa',kind='Paragraph',text='【演示】实际编辑并保存；核验后退回、删除，保留历史。'))
            edited = K.update_article(name,str(first['article']['modified']),content);frappe.db.commit()
            try:
                K.update_article(name,str(first['article']['modified']),content)
            except frappe.ValidationError:
                frappe.db.rollback();frappe.clear_messages()
            else:
                raise AssertionError('Stale clinical content overwrote a current draft')
            pending = K.change_article(name,str(edited['article']['modified']),'submit',
                       '【演示】只核验送审及退回流程，不做临床审核发布。',assigned_reviewer='rehab_demo_reviewer_20261025@example.invalid')
            frappe.db.commit()
            frappe.set_user('rehab_demo_reviewer_20261025@example.invalid')
            returned = K.change_article(name,str(pending['article']['modified']),'return',
                        '【演示】退回：临床适用性仍需医院审核，本次仅核验流程。');frappe.db.commit()
            frappe.set_user('Administrator')
            deleted = K.change_article(name,str(returned['article']['modified']),'discard',
                       '【演示】结束临时核验，保留创建、编辑、送审、退回及删除记录。');frappe.db.commit()
            assert deleted['article']['status']=='Discarded' and frappe.db.exists(ARTICLE,name)
            assert K.get_history(name)['total']==5
            assert not K.get_catalog(company=company,audience=audience,status='',search=content['title'],include_discarded=False)['articles']
            report['exercised'].append(dict(audience=audience,retained_article=name,
                                          actual_create_edit_submit_return_delete=True,stale_edit_denied=True))
    frappe.set_user('Guest')
    try:
        K.get_article(objects[samples[0]['key']]['name'])
    except frappe.PermissionError:
        frappe.clear_messages()
    else:
        raise AssertionError('Guest read an internal clinical draft')
    report.update(passed=True,three_pages_each=True,disease_impairment_query=True,
                  unreviewed_content_not_sendable=True,no_medical_publication_or_patient_send=True,guest_denied=True)
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--site',choices=['rehab.myyr.top','test_rehab_adminv11_20261106'],required=True)
    parser.add_argument('--exercise',action='store_true')
    args=parser.parse_args();frappe.init(args.site);frappe.connect()
    try:main(args.site,args.exercise)
    finally:frappe.db.rollback();frappe.destroy()
