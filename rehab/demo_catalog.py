"""Pinned local price samples for the explicitly isolated demo institution.

No network transport or clinical authorization is provided. This input is a
software demonstration price book, never a hospital HIS tariff or payer approval.
"""
import hashlib
import json
from pathlib import Path
import re

COMPANY = '【演示】康复业务中心'
SYSTEM = '【演示】本地收费目录样本（非医院HIS）'
KEY = 'rehab_demo_catalog_source'
SITES = {'rehab.myyr.top', 'test_rehab_adminv11_20261106'}


def validate_pack(pack):
    from rehab.billing_v11_catalog_rules import catalogue_row
    if not isinstance(pack, dict) or set(pack) != {'schema', 'company', 'version', 'batches'}:
        raise ValueError('演示目录数据包结构无效。')
    if pack['schema'] != 'rehab-demo-catalog-v1' or pack['company'] != COMPANY:
        raise ValueError('本地目录仅适用于明确登记的演示机构。')
    if not isinstance(pack['version'], str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', pack['version']):
        raise ValueError('演示目录版本无效。')
    batches = pack['batches']
    if not isinstance(batches, list) or not 1 <= len(batches) <= 1000:
        raise ValueError('演示目录须包含 1 至 1000 个来源批次。')
    keys, codes = set(), set()
    for batch in batches:
        if not isinstance(batch, dict) or set(batch) != {'key', 'row'}:
            raise ValueError('演示目录来源批次无效。')
        key = batch['key']
        if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,60}', key) or key in keys:
            raise ValueError('演示来源批次标识无效或重复。')
        keys.add(key)
        row = catalogue_row(batch['row'])
        if row != batch['row']:
            raise ValueError('演示目录必须使用规范化、完整的收费来源行。')
        if not row['code'].startswith('DEMO-BILL-') or not row['native_item'].startswith('DEMO-BILL-') or not row['label'].startswith('【演示】'):
            raise ValueError('演示目录不得混入正式收费项目或无标识价格。')
        if row['code'] in codes:
            raise ValueError('演示目录项目编码重复。')
        codes.add(row['code'])
    return pack


def settings(company):
    import frappe
    configured = frappe.conf.get(KEY)
    if not isinstance(configured, dict) or configured.get('enabled') is not True:
        return None
    if company != COMPANY or configured.get('company') != COMPANY or frappe.local.site not in SITES:
        return None
    if set(configured) != {'enabled', 'company', 'filename', 'sha256'}:
        raise ValueError('本地演示目录配置包含未知字段。')
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,100}\.json', str(configured.get('filename', ''))):
        raise ValueError('本地演示目录文件名无效。')
    if not re.fullmatch(r'[a-f0-9]{64}', str(configured.get('sha256', ''))):
        raise ValueError('本地演示目录缺少已封存的来源摘要。')
    return configured


def load(company):
    import frappe
    configured = settings(company)
    if not configured:
        return None
    root = Path(frappe.get_site_path('private', 'files')).resolve()
    folder = root / 'rehab-demo-catalog'
    path = folder / configured['filename']
    if folder.is_symlink() or path.is_symlink() or not path.resolve().is_relative_to(root) or not path.is_file():
        raise ValueError('演示目录来源文件不存在或不在专用私有目录。')
    if path.stat().st_size > 2_000_000:
        raise ValueError('演示目录来源超出完整在线读取范围。')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != configured['sha256']:
        raise ValueError('演示目录来源已变化，须由维护人员核对版本和封存摘要。')
    try:
        return validate_pack(json.loads(raw))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError('演示目录来源不是有效的 UTF-8 数据包。') from error


def provider(company):
    if not settings(company):
        return None
    return catalog


def receipt(pack, batch):
    return 'DEMO-LOCAL-' + pack['version'] + '-' + batch['key']


def catalog(*, company):
    import frappe
    from rehab import billing_v11_store as S
    from rehab.billing_v11_catalog import internal_docs
    pack = load(company)
    if not pack:
        frappe.throw('当前机构未启用本地演示目录。')
    S.policy.require('catalog', company)
    # A persisted completed import is the cursor. Prepared/failed previews do
    # not consume a batch; preview and confirmation see the same source bytes.
    done = set()
    for doc in internal_docs(company, ['CatalogSync']):
        body = S.value(doc)
        if S.digest(body)!=doc.content_digest:
            frappe.throw('原目录导入记录摘要无效，请先核对导入历史。')
        if doc.status == 'Completed' and body.get('source', {}).get('source_system') == SYSTEM:
            if body['source'].get('version')==pack['version'] and body['source'].get('source_hash')!=settings(company)['sha256']:
                frappe.throw('相同演示目录版本的来源摘要发生变化，请登记新版本，不能覆盖原来源。')
            done.add(body['source']['source_receipt'])
    batch = next((b for b in pack['batches'] if receipt(pack, b) not in done), None)
    return dict(source_system=SYSTEM, source_receipt=receipt(pack, batch) if batch else 'DEMO-LOCAL-'+pack['version']+'-CURRENT',
                version=pack['version'], mode='Demonstration', no_changes=batch is None,source_hash=settings(company)['sha256'],
                rows=[batch['row']] if batch else [],
                notice='本地软件演示样本，不是医院HIS价格或医保支付依据。')
