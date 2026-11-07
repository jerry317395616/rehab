"""End only named, fictitious browser-QA drafts through retained native actions."""
import argparse,json
from pathlib import Path
import frappe

parser=argparse.ArgumentParser();parser.add_argument('--site',choices=['rehab.myyr.top','test_rehab_adminv11_20261106'],required=True);parser.add_argument('--report',required=True)
args=parser.parse_args();report=json.loads(Path(args.report).read_text());names=report['created']
assert isinstance(names,list) and len(names)<=20 and len(set(names))==len(names)
frappe.init(args.site);frappe.connect()
try:
    from rehab import knowledge_api as K
    count=0
    for name in names:
        frappe.set_user('Administrator');result=K.get_article(name);row=result['article']
        assert row['company']=='【演示】康复业务中心' and row['title'].startswith(('【演示】原生知识库业务操作核验 ','【演示】知识库批量交互核验 '))
        if row['status']=='Discarded':continue
        if row['status']=='In Review':
            assert row['reviewer']=='rehab_demo_reviewer_20261025@example.invalid'
            frappe.set_user(row['reviewer']);result=K.change_article(name,str(row['modified']),'return','【演示】浏览器交互核验结束，退回并保留完整审核记录。');frappe.db.commit()
            row=result['article'];frappe.set_user('Administrator')
        assert row['status']=='Draft'
        K.change_article(name,str(row['modified']),'discard','【演示】结束自动化交互核验，保留正文、素材及全部操作历史。');frappe.db.commit();count+=1
    print(json.dumps(dict(passed=True,retained_cleanup=count,records=len(names))))
finally:
    frappe.db.rollback();frappe.destroy()
