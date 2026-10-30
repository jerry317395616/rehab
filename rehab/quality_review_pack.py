"""Portable, non-regulatory evidence packages from already-authorized reports.

This module does not decide report permissions, approval, source freshness,
hospital grade or accreditation compliance. Its caller must check those before
passing the exact frozen reports; no indicators are merged across periods.
"""
import csv
import hashlib
import io
import json
import zipfile
from rehab.assessment_rules import digest
from rehab.quality_rules import calculate,normalize

MAX_REPORTS=20
MAX_ARCHIVE_BYTES=8*1024*1024
NOTICE_URL='https://www.nhc.gov.cn/yzygj/c100068/202506/25229edc80d34694b7debf54ddef9f9f.shtml'
SCHEMA='rehab-quality-review-pack-v1'
LIMITATION=('本包为院内评审准备材料，未接入监管平台，也不是规定的监管导入格式或医院等级评审结果。'
            '是否适用2025年三级医院标准、地方细则、指标口径、周期完整性及报送格式须由医院核对。'
            '各报告分别列示，不合并分子分母，不计算评级、分数或达标结论。')

def normalize_criteria(value, report_names):
    """Validate a preparer's explicit inventory, without asserting standard applicability.

    A linked report is a lead for human review, never proof that a criterion is met.
    No network lookups or free-form paths are performed on the reference field.
    """
    if value in (None, ''):return None
    if isinstance(value, str):
        if len(value)>200000:raise ValueError('评审条款资料过大。')
        value=json.loads(value)
    if not isinstance(value,dict) or set(value)!={'standard_title','standard_version','standard_reference','criteria'}:raise ValueError('评审条款资料格式无效。')
    def clean(v,label,limit,required=True):
        if not isinstance(v,str) or len(v)>limit or any(ord(c)<32 and c not in '\n\t' for c in v):raise ValueError(label+'无效。')
        v=v.strip()
        if required and not v:raise ValueError('请填写'+label+'。')
        return v
    result={key:clean(value[key],label,limit) for key,label,limit in (
        ('standard_title','标准名称',200),('standard_version','标准版本',100),('standard_reference','标准来源及适用依据',500))}
    rows=value['criteria']
    if not isinstance(rows,list) or not 1<=len(rows)<=100:raise ValueError('请填写1至100条评审条款。')
    result['criteria']=[];seen=set();allowed=set(report_names)
    for row in rows:
        if not isinstance(row,dict) or set(row)!={'code','title','reference','report_names','note'}:raise ValueError('评审条款格式无效。')
        code=clean(row['code'],'条款编号',100);title=clean(row['title'],'条款名称',300)
        reference=clean(row['reference'],'条款来源位置',300);note=clean(row['note'],'材料说明',500,False)
        if code.casefold() in seen:raise ValueError('同一标准的条款编号不能重复。')
        seen.add(code.casefold())
        links=row['report_names']
        if not isinstance(links,list) or len(links)>MAX_REPORTS or any(not isinstance(x,str) or x not in allowed for x in links) or len(set(links))!=len(links):raise ValueError('条款关联的报表必须属于本次选择，且不能重复。')
        result['criteria'].append(dict(code=code,title=title,reference=reference,report_names=sorted(links),note=note))
    return result

def selected_names(value):
    if isinstance(value,str):value=json.loads(value)
    if not isinstance(value,list) or not 1<=len(value)<=MAX_REPORTS:raise ValueError('请选择1至20份审核版报表。')
    if any(not isinstance(x,str) or not x.strip() or len(x)>140 or x!=x.strip() or '\x00' in x for x in value):raise ValueError('报表编号无效。')
    if len(set(value))!=len(value):raise ValueError('同一报表不能重复选择。')
    return sorted(value)

def _csv_value(value):
    # Preserve legitimate zero. Protect spreadsheet users from untrusted titles,
    # references and other text beginning with an executable formula marker.
    if value is None:return ''
    value=str(value)
    return "'"+value if value.lstrip().startswith(('=','+','-','@','\t','\r')) else value

def _utf8(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')

def build(company,records,actor,generated_at,purpose,criteria=None,inventory_review=None):
    if not isinstance(company,str) or not company.strip() or not isinstance(actor,str) or not actor.strip():raise ValueError('机构或导出人员无效。')
    if not isinstance(generated_at,str) or not generated_at:raise ValueError('导出时间无效。')
    if not isinstance(purpose,str) or not purpose.strip() or len(purpose)>300:raise ValueError('请填写评审材料用途。')
    if not isinstance(records,list) or not 1<=len(records)<=MAX_REPORTS:raise ValueError('报表数量无效。')
    names=selected_names([r.get('name') if isinstance(r,dict) else None for r in records])
    criteria=normalize_criteria(criteria,names)
    if inventory_review is not None:
        if criteria is None or not isinstance(inventory_review,dict) or set(inventory_review)!={'name','content_digest','created_by','reviewed_by','reviewed_at','note'} or any(not isinstance(v,str) or not v.strip() or len(v)>500 for v in inventory_review.values()) or inventory_review['created_by']==inventory_review['reviewed_by']:
            raise ValueError('审核清单信息无效。')
    ordered=sorted(records,key=lambda x:x['name'])
    rows=[];summaries=[]
    for record in ordered:
        if record.get('company')!=company or record.get('status')!='Approved':raise ValueError('仅能导出同一机构的当前审核版。')
        if not record.get('reviewed_by') or not record.get('reviewed_at'):raise ValueError('报表缺少审核人或审核时间。')
        content=record.get('content');definition=record.get('definition');metrics=record.get('metrics')
        if not isinstance(content,dict) or not isinstance(definition,dict) or not isinstance(metrics,list):raise ValueError('报表快照无效。')
        if normalize(content,definition)!=content or digest(content)!=record.get('content_digest') or digest(definition)!=record.get('definition_digest') or calculate(content,definition)!=metrics:
            raise ValueError('报表内容、定义或计算结果摘要不一致。')
        if any(m['state']=='Missing' for m in metrics):raise ValueError('原始量缺失的报表不能列入审核版材料。')
        if str(record.get('period_start'))!=content['start'] or str(record.get('period_end'))!=content['end'] or record.get('catalog_version')!=content['catalog_version']:
            raise ValueError('报表期间或版本与冻结内容不一致。')
        summary={k:record.get(k) for k in ('name','company','department','period_start','period_end','catalog_version','catalog','source_dataset','operand_mapping','content_digest','definition_digest','mapping_digest','created_by','reviewed_by','reviewed_at')}
        summaries.append(summary)
        for m in metrics:
            rows.append([record['name'],company,record.get('department') or '机构范围',content['start'],content['end'],content['scope'],content['basis'],content['catalog_version'],m['code'],m['title'],m['n'],m['d'],m['result'],m['unit'],m['state'],content['variables'][m['numerator']]['reference'],content['variables'][m['denominator']]['reference'],record.get('reviewed_by'),record.get('reviewed_at'),record['content_digest'],record['definition_digest']])
    csv_text=io.StringIO(newline='');writer=csv.writer(csv_text,lineterminator='\r\n')
    writer.writerow(['报表编号','机构','科室','开始日期','结束日期','统计范围','统计口径','指标版本','指标代码','指标名称','分子','分母','结果','单位','状态','分子来源','分母来源','审核人','审核时间','报表摘要','定义摘要'])
    for row in rows:writer.writerow([_csv_value(v) for v in row])
    csv_bytes=('\ufeff'+csv_text.getvalue()).encode('utf-8')
    reports_bytes=_utf8({'schema':SCHEMA,'reports':ordered})
    manifest=dict(schema=SCHEMA,company=company,generated_by=actor,generated_at=generated_at,purpose=purpose.strip(),
        national_reference=dict(title='三级医院评审标准（2025年版）通知',url=NOTICE_URL,published='2025-06-10',applicability='需医院确认三级医院及本地实施细则是否适用'),
        limitation=LIMITATION,report_count=len(names),metric_rows=len(rows),reports=summaries,
        files={'metrics.csv':hashlib.sha256(csv_bytes).hexdigest(),'report-snapshots.json':hashlib.sha256(reports_bytes).hexdigest()})
    extra=[]
    if criteria is not None:
        csv_criteria=io.StringIO(newline='');writer=csv.writer(csv_criteria,lineterminator='\r\n')
        writer.writerow(['标准名称','标准版本','标准来源及适用依据','条款编号','条款名称','条款来源位置','关联报表编号','关联状态','材料说明'])
        for row in criteria['criteria']:
            writer.writerow([_csv_value(v) for v in (criteria['standard_title'],criteria['standard_version'],criteria['standard_reference'],row['code'],row['title'],row['reference'],'; '.join(row['report_names']),'已关联报表，仍需核验' if row['report_names'] else '未关联报表',row['note'])])
        criteria_csv=('\ufeff'+csv_criteria.getvalue()).encode('utf-8')
        criteria_json=_utf8(criteria)
        extra=[('criteria.csv',criteria_csv),('criteria.json',criteria_json)]
        manifest['criteria_inventory']=dict(total=len(criteria['criteria']),linked=sum(bool(r['report_names']) for r in criteria['criteria']),
            unlinked=sum(not r['report_names'] for r in criteria['criteria']),note='由编制人填写；关联报表仅为核验线索，不证明材料完整、条款达标或标准适用。')
        manifest['files'].update({name:hashlib.sha256(data).hexdigest() for name,data in extra})
        if inventory_review is not None:manifest['criteria_inventory']['independent_review']=inventory_review
    manifest_bytes=_utf8(manifest)
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
        for name,value in [('manifest.json',manifest_bytes),('metrics.csv',csv_bytes),('report-snapshots.json',reports_bytes)]+extra:
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=0o600<<16
            archive.writestr(info,value)
    result=out.getvalue()
    if len(result)>MAX_ARCHIVE_BYTES or len(csv_bytes)+len(reports_bytes)+len(manifest_bytes)+sum(len(v) for _,v in extra)>24*1024*1024:raise ValueError('材料超过大小限制，请减少所选报表。')
    return result,manifest
