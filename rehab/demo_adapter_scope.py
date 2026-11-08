"""Explicit local sandbox registration; never enabled by a business row flag.

The offline provisioner creates this private, site-bound registry. Patients and
software identities must be individually registered; a company prefix alone
cannot select the demonstration adapter. Nothing here configures a real CA/HIS.
"""
import hashlib,json,os,stat
from uuid import uuid4
from pathlib import Path
import frappe
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

COMPANY='【演示】康复业务中心'
PROVIDER='Rehab Local Demonstration'
SCHEMA='rehab-local-demo-adapters-v1'


def root():return Path(frappe.get_site_path('private','rehab-demo-adapters')).absolute()


def private(path):
    if path.is_symlink() or not path.exists() or stat.S_IMODE(path.stat().st_mode)&0o077:frappe.throw('演示适配器私有登记或密钥权限无效。')
    return path


def configuration(company):
    if company!=COMPANY:return None
    folder=root();path=folder/'config.json'
    if not path.exists():return None
    private(folder);value=json.loads(private(path).read_text(encoding='utf-8'))
    if (value.get('schema'),value.get('site'),value.get('company'),value.get('software_only'))!=(SCHEMA,frappe.local.site,COMPANY,True):frappe.throw('演示适配器登记不属于本机构本地软件环境。')
    if value.get('enabled') is not True:return None
    if any(not isinstance(value.get(k),list) or len(value[k])!=len(set(value[k])) for k in ('patients','actors')):frappe.throw('演示身份登记不完整。')
    return value


def assert_subject(company,patient,actor=None,signing=False):
    value=configuration(company)
    if not value or patient not in value['patients'] or not str(frappe.db.get_value('Patient',patient,'patient_name') or '').startswith('【演示】'):frappe.throw('此来源未登记在本地演示患者范围。',frappe.PermissionError)
    if actor is not None:
        if actor not in value['actors'] or not actor.endswith('@example.invalid'):frappe.throw('此签署身份不是已登记的演示账号。',frappe.PermissionError)
        if signing:
            user=frappe.db.get_value('User',actor,['enabled','full_name'],as_dict=True)
            if actor!=frappe.session.user or not user or not user.enabled or not str(user.full_name).startswith('【演示】'):frappe.throw('须由当前有效的指定演示账号本人办理。',frappe.PermissionError)
    return value


def actor_key(actor,create=False):
    folder=private(root());path=folder/(hashlib.sha256(actor.encode()).hexdigest()+'.ed25519')
    if not path.exists():
        if not create or actor!=frappe.session.user:frappe.throw('原演示签署身份密钥不可读取。')
        private_key_bytes=Ed25519PrivateKey.generate().private_bytes_raw()
        temporary=folder/(path.name+'.'+uuid4().hex+'.tmp')
        try:
            fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'wb') as stream:
                stream.write(private_key_bytes);stream.flush();os.fsync(stream.fileno())
            try:os.link(temporary,path)
            except FileExistsError:pass
        finally:
            if temporary.exists():temporary.unlink()
    return Ed25519PrivateKey.from_private_bytes(private(path).read_bytes())
