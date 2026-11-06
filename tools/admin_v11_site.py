"""Narrow V11 metadata installation and exact permission recovery.

This helper never imports QA identities, migrates business rows, adds a restore
target, or restores a database backup. Run only through the reviewed release tool.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

import frappe
import rehab

O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
PROD=Path('/home/zyd/frappe/rehab-bench/apps/rehab')
CANDIDATE=O/'admin-v11-candidate'
PROD_SITE='rehab.myyr.top'
QA_SITE='test_rehab_adminv11_20261106'
NEW_ROLES={'Rehab Staff Account','Rehab Audit Exporter'}
FLAGS={'read','select','write','create','submit','cancel','delete','print','export','share','report','email','import'}
AUDIT={'name','creation','modified','modified_by','owner','idx'}
NATIVE_BUSINESS={'Healthcare Practitioner','Company','Medical Department','Therapy Type','Item','Item Price','User','Has Role','Role Profile','Has Role Profile','User Permission','File'}


def canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),default=str)
def plain(value):return json.loads(canonical(value))
def digest(value):return hashlib.sha256(canonical(value).encode()).hexdigest()
def rows(doctype,filters=None):return plain(frappe.get_all(doctype,filters=filters or {},fields=['*'],order_by='name'))
def permission_rows():return rows('Custom DocPerm')
def role_rows():return rows('Role')


def atomic_json(path,value):
    descriptor=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(descriptor,'w',encoding='utf-8') as stream:
        stream.write(canonical(value));stream.flush();os.fsync(stream.fileno())


def restore_targets():
    value=frappe.conf.get('rehab_admin_restore_targets') or []
    assert isinstance(value,list) and len(value)<=100
    assert all(isinstance(item,str) and item and len(item)<=140 and all(c.isalnum() or c in '._-' for c in item) for item in value)
    assert len(value)==len(set(value))
    assert not {PROD_SITE,'rehab_20261022','production','prod'}&{item.lower() for item in value}
    return value


def business_state():
    """Catch appended and modified live records before considering source rollback."""
    names=frappe.get_all('DocType',filters={'issingle':0},pluck='name',limit_page_length=0)
    result={}
    for name in sorted(name for name in names if name.startswith('Rehab ') or name in NATIVE_BUSINESS):
        if not frappe.db.table_exists(name):continue
        columns=frappe.db.get_table_columns(name)
        table='`tab'+name.replace('`','``')+'`'
        values=frappe.db.sql('select count(*)'+(',max(modified)' if 'modified' in columns else '')+' from '+table)[0]
        result[name]=dict(count=int(values[0]),modified=str(values[1]) if len(values)>1 and values[1] else None)
    return result


def metadata():
    return dict(fields=rows('DocField',{'parent':'Rehab Acupoint'}),permissions=rows('DocPerm',{'parent':'Rehab Acupoint'}))


def qa_users():
    return sorted(frappe.get_all('User',or_filters=[['name','like','qa_admin_v11_%'],['name','like','qa_v11_%']],pluck='name',limit_page_length=0))


def snapshot(backup,site,base,head):
    value=dict(schema=1,site=site,db_name=frappe.conf.db_name,permission_rows=permission_rows(),roles=role_rows(),
        standard_rows=rows('DocPerm'),metadata=metadata(),business=business_state(),restore_targets=restore_targets(),qa_users=qa_users(),source_head=head,release_base=base)
    value['permissions_sha256']=digest(value['permission_rows'])
    atomic_json(backup/'admin-before.json',value)
    return value


def baseline(backup,site):
    value=json.loads((backup/'admin-before.json').read_text(encoding='utf-8'))
    assert value['schema']==1 and value['site']==site and value['db_name']==frappe.conf.db_name
    assert digest(value['permission_rows'])==value['permissions_sha256']
    return value


def owned_permission(row):
    return row.get('parent')=='Healthcare Practitioner' and row.get('role')=='Rehab System Administrator' and int(row.get('permlevel') or 0)==0


def readonly_group(row):
    return row.get('parent')=='Item Group' and row.get('role') in {'System Manager','Rehab System Administrator'} and int(row.get('permlevel') or 0)==0


def signature(row):
    # add_permission mirrors the original DocPerm matrix into Custom DocPerm on
    # its first extension. Such copies preserve, rather than add, old privileges.
    # DocPerm is a child table; Custom DocPerm is a standalone document. Native
    # copy_perms clears child-parent bookkeeping and adds empty social metadata.
    # Compare every business permission, not those storage-only columns. Preserve
    # nonempty unknown fields so future authorization flags still fail closed.
    storage=AUDIT|{'parentfield','parenttype','_assign','_comments','_liked_by','_user_tags'}
    numeric=FLAGS|{'permlevel','if_owner','is_app_disabled','docstatus'}
    result={key:int(row.get(key) or 0) for key in sorted(numeric)}
    result.update({key:row[key] for key in sorted(set(row)-storage-numeric) if row[key] is not None})
    return result


def validate_permissions(before,after):
    old={row['name']:row for row in before['permission_rows']};current={row['name']:row for row in after}
    assert len(old)==len(before['permission_rows']) and len(current)==len(after)
    assert set(old)<=set(current),'An existing hospital Custom DocPerm row disappeared'
    changes=[]
    for name,prior in old.items():
        actual=current[name]
        if actual==prior:continue
        assert owned_permission(prior) and owned_permission(actual),'Unrelated hospital Custom DocPerm row changed'
        changed={key for key in set(prior)|set(actual) if prior.get(key)!=actual.get(key)}
        assert changed<=FLAGS|{'modified','modified_by'},'Owned permission changed identity or original audit fields'
        assert all(int(actual.get(key) or 0)==(1 if key in {'read','select','write','create'} else 0) for key in FLAGS)
        changes.append(dict(name=name,change='Owned Practitioner maintenance',before=prior,after=actual))
    prior_parents={row['parent'] for row in old.values()}
    for name in set(current)-set(old):
        actual=current[name]
        if owned_permission(actual) or readonly_group(actual):
            expected={'read','select','write','create'} if owned_permission(actual) else {'read','select'}
            assert all(int(actual.get(key) or 0)==int(key in expected) for key in FLAGS)
            assert not int(actual.get('if_owner') or 0)
            changes.append(dict(name=name,change='Approved additive permission',after=actual));continue
        assert actual.get('parent') in {'Healthcare Practitioner','Item Group'} and actual['parent'] not in prior_parents,'Unexpected new Custom DocPerm scope'
        standard=[row for row in before['standard_rows'] if row['parent']==actual['parent']]
        assert signature(actual) in [signature(row) for row in standard],'New row does not exactly preserve a pre-existing native permission'
        changes.append(dict(name=name,change='Exact native permission mirror',after=actual))
    return changes


def validate_roles(before,require_new=True):
    old={row['name']:row for row in before['roles']};current={row['name']:row for row in role_rows()}
    assert set(old)<=set(current) and all(current[name]==row for name,row in old.items()),'Existing hospital role metadata changed'
    assert set(current)-set(old)<=NEW_ROLES,'Unexpected role created'
    for role in NEW_ROLES:
        if not require_new and role not in current:continue
        assert role in current and current[role].get('desk_access') and not current[role].get('disabled')
        assert not frappe.db.exists('DocPerm',{'role':role}) and not frappe.db.exists('Custom DocPerm',{'role':role}), 'Marker role must carry no generic document permissions'
    return sorted(set(current)-set(old))


def field_signature(row):return {key:value for key,value in row.items() if key not in AUDIT}


def verify_location(before):
    current=metadata();old={row['fieldname']:row for row in before['metadata']['fields']};actual={row['fieldname']:row for row in current['fields']}
    assert set(actual)==set(old)|{'location'},'Unexpected acupoint metadata field change'
    for key,row in old.items():assert field_signature(actual[key])==field_signature(row),'Existing acupoint field semantics changed'
    location=actual['location']
    assert location['fieldtype']=='Small Text' and not location.get('reqd') and not location.get('unique')
    assert sorted(canonical(signature(row)) for row in current['permissions'])==sorted(canonical(signature(row)) for row in before['metadata']['permissions']), 'Acupoint native permissions changed'
    assert frappe.db.has_column('Rehab Acupoint','location')


def verify(before,production=False):
    changes=validate_permissions(before,permission_rows());new_roles=validate_roles(before);verify_location(before)
    assert restore_targets()==before['restore_targets'],'Restore target whitelist changed'
    assert qa_users()==before['qa_users'],'Installation imported QA identities'
    if production:assert not qa_users(),'V11 QA identities exist on production'
    assert business_state()==before['business'],'Metadata installation changed live business rows'
    return dict(permission_changes=changes,new_roles=new_roles,restore_targets_unchanged=True,business_rows_unchanged=True)


def restore_permissions(before):
    """Refuse unrelated deltas; exact SQL restores original row audit timestamps."""
    frappe.db.sql('SELECT name FROM `tabCustom DocPerm` FOR UPDATE')
    frappe.db.sql('SELECT name FROM `tabRole` FOR UPDATE')
    current=permission_rows();validate_permissions(before,current)
    columns=[row[0] for row in frappe.db.sql('SHOW COLUMNS FROM `tabCustom DocPerm`')]
    assert all(column.replace('_','').isalnum() for column in columns)
    expected={row['name']:row for row in before['permission_rows']};actual={row['name']:row for row in current}
    assert all(set(row)==set(columns) for row in expected.values())
    for name in set(actual)-set(expected):frappe.db.sql('DELETE FROM `tabCustom DocPerm` WHERE name=%s',(name,))
    mutable=[column for column in columns if column!='name'];assignments=','.join('`'+column+'`=%s' for column in mutable)
    for name,row in expected.items():
        if row!=actual[name]:frappe.db.sql('UPDATE `tabCustom DocPerm` SET '+assignments+' WHERE name=%s',tuple(row[column] for column in mutable)+(name,))
    assert permission_rows()==before['permission_rows'],'Exact permission baseline was not restored'
    # A failed transaction may already have rolled back the two new marker
    # roles. Recovery must require exact old roles, not require absent new ones.
    added=validate_roles(before,require_new=False)
    for role in added:
        assert not frappe.db.exists('Has Role',{'role':role}) and not frappe.db.exists('User Permission',{'allow':'Role','for_value':role}), 'New role has business references; retain current source and use frontend fallback'
        frappe.delete_doc('Role',role,ignore_permissions=True)
    assert role_rows()==before['roles'],'Exact pre-release roles were not restored'
    assert restore_targets()==before['restore_targets']
    frappe.db.commit();frappe.clear_cache()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['snapshot','install','verify','activity','fallback','restore-permissions','restore-location','sync-scheduler'])
    parser.add_argument('--qa',action='store_true');parser.add_argument('--backup',required=True);parser.add_argument('--expected-commit',required=True);parser.add_argument('--base',required=True)
    args=parser.parse_args();root=CANDIDATE if args.qa else PROD;site=QA_SITE if args.qa else PROD_SITE
    assert Path(rehab.__file__).resolve().is_relative_to(root)
    backup=Path(args.backup).resolve();assert backup.parent==O and backup.name.startswith('admin-v11-') and backup.is_dir()
    assert not (backup.stat().st_mode&0o077),'Release evidence directory must be private'
    if args.expected_commit:
        assert len(args.expected_commit)==40 and all(c in '0123456789abcdef' for c in args.expected_commit)
        assert subprocess.check_output(['git','-C',str(root),'rev-parse','HEAD'],text=True).strip()==args.expected_commit
    assert len(args.base)==40 and all(c in '0123456789abcdef' for c in args.base)
    assert not subprocess.check_output(['git','-C',str(root),'status','--porcelain'],text=True).strip(),'Source is not clean'
    frappe.init(site);frappe.connect();frappe.set_user('Administrator')
    try:
        assert frappe.conf.db_name==(QA_SITE if args.qa else 'rehab_20261022')
        if args.qa:assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
        elif args.action in {'snapshot','install','restore-permissions','restore-location','sync-scheduler'}:assert frappe.conf.maintenance_mode
        if args.action=='snapshot':
            assert args.qa or args.expected_commit==args.base,'Production snapshot does not match the explicitly reviewed base'
            snapshot(backup,site,args.base,args.expected_commit)
        else:
            before=baseline(backup,site)
            assert before['release_base']==args.base and (args.qa or before['source_head']==args.base),'Release baseline differs from actual pre-release source snapshot'
            if args.action=='install':
                assert not (backup/'admin-after.json').exists(),'This installation attempt already has an immutable completion record'
                assert business_state()==before['business'] and permission_rows()==before['permission_rows']
                frappe.reload_doc('rehab','doctype','rehab_acupoint',force=True)
                from rehab.admin_install import setup
                setup()
                result=verify(before,not args.qa)
                from frappe.core.doctype.scheduled_job_type.scheduled_job_type import sync_jobs
                sync_jobs();frappe.db.commit();frappe.clear_cache()
                atomic_json(backup/'admin-after.json',dict(schema=1,site=site,permissions_sha256=digest(permission_rows()),result=result))
            elif args.action=='verify':
                result=verify(before,not args.qa)
                assert (backup/'admin-after.json').exists()
                assert digest(permission_rows())==json.loads((backup/'admin-after.json').read_text())['permissions_sha256']
            elif args.action=='activity':
                current=business_state();changed=[key for key in set(current)|set(before['business']) if current.get(key)!=before['business'].get(key)]
                print(canonical(dict(new_business=bool(changed),changed_tables=sorted(changed))));return
            elif args.action=='restore-permissions':restore_permissions(before)
            elif args.action=='restore-location':
                # Called only after compare-and-swap back to the original app source.
                assert args.expected_commit==before['source_head'],'Metadata rollback requires the exact snapshotted source'
                assert business_state()==before['business'],'New business requires retaining the new backend'
                frappe.reload_doc('rehab','doctype','rehab_acupoint',force=True)
                actual=metadata()
                assert {row['fieldname']:field_signature(row) for row in actual['fields']}=={row['fieldname']:field_signature(row) for row in before['metadata']['fields']}
                assert permission_rows()==before['permission_rows']
                # Keep an additive database column: dropping it could destroy history.
                frappe.db.commit();frappe.clear_cache()
            elif args.action=='fallback':
                from frappe.installer import update_site_config
                update_site_config('rehab_pro_frontend_disabled',1);frappe.clear_cache()
            elif args.action=='sync-scheduler':
                from frappe.core.doctype.scheduled_job_type.scheduled_job_type import sync_jobs
                sync_jobs();frappe.db.commit()
        assert subprocess.check_output(['git','-C',str(root),'rev-parse','HEAD'],text=True).strip()==args.expected_commit,'Source changed while checking metadata'
        assert not subprocess.check_output(['git','-C',str(root),'status','--porcelain'],text=True).strip(),'Source changed while checking metadata'
        print('V11_ADMIN_'+args.action.upper().replace('-','_')+'_OK',flush=True)
    finally:frappe.db.rollback();frappe.destroy()


if __name__=='__main__':main()
