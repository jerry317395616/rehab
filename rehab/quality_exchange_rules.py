"""Explicit, reviewed hospital-authored CSV exchange layouts and mappings.

These functions neither approve a format nor transmit data. The caller must
check current report, reference, profile, company and field permissions.
"""
import csv
import io
import json
import re
from datetime import date
from rehab.assessment_rules import digest
from rehab.quality_rules import calculate,normalize as normalize_report,UNIT_MULTIPLIERS
from rehab.screening_rules import text

PROFILE='Rehab Quality Exchange Format'
EVENT='Rehab Quality Exchange Event'
PACKAGE='Rehab Quality Exchange Package'
SCHEMA='rehab-quality-exchange-format-v1'
SOURCES=('indicator_code','indicator_title','numerator','denominator','result','unit','state','period_start','period_end','company','department','definition_version','numerator_reference','denominator_reference','constant')
MAX_COLUMNS=40
MAX_METRICS=100
MAX_BATCH=10

def normalize_batch(value):
    if isinstance(value,str):
        if len(value)>12000:raise ValueError('批量交换请求过长。')
        value=json.loads(value)
    if not isinstance(value,list) or not 1<=len(value)<=MAX_BATCH:raise ValueError('请选择1至10份报表。')
    reports=set();requests=set();result=[]
    for row in value:
        if not isinstance(row,dict) or set(row)!={'report','expected_preview_digest','request_id'}:raise ValueError('批量预览信息无效。')
        report=_plain(row['report'],'报表编号',140);preview=row['expected_preview_digest'];request=row['request_id']
        if not isinstance(preview,str) or not re.fullmatch('[0-9a-f]{64}',preview):raise ValueError('预览摘要无效。')
        if not isinstance(request,str) or not re.fullmatch('[A-Za-z0-9_-]{8,128}',request):raise ValueError('请求编号无效。')
        if report in reports or request in requests:raise ValueError('报表和请求编号均不能重复。')
        reports.add(report);requests.add(request);result.append(dict(report=report,expected_preview_digest=preview,request_id=request))
    return sorted(result,key=lambda x:x['report'])

def normalize_packages(value):
    if isinstance(value,str):
        if len(value)>3000:raise ValueError('交换包列表过长。')
        value=json.loads(value)
    if not isinstance(value,list) or not 1<=len(value)<=MAX_BATCH:raise ValueError('请选择1至10份交换包。')
    result=[_plain(x,'交换包编号',140) for x in value]
    if len(set(result))!=len(result):raise ValueError('交换包不能重复选择。')
    return sorted(result)

def _day(value):
    if not isinstance(value,str):raise ValueError('适用日期无效。')
    try:parsed=date.fromisoformat(value)
    except ValueError:raise ValueError('适用日期无效。') from None
    if str(parsed)!=value:raise ValueError('适用日期无效。')
    return value

def _plain(value,label,maximum):
    value=text(value,label,maximum)
    if any(ord(c)<32 or ord(c)==127 for c in value):raise ValueError(label+'不能包含控制字符。')
    return value

def _multiline(value,label,maximum):
    value=text(value,label,maximum)
    if any((ord(c)<32 and c not in ('\n','\r','\t')) or ord(c)==127 for c in value):raise ValueError(label+'包含无效控制字符。')
    return value

def _safe_cell(value,label):
    value=str(value)
    # Do not prefix or otherwise change a format-defined value. Reject it so
    # that an unsafe CSV is not mistaken for an exact regulator file.
    if value.lstrip().startswith(('=','+','-','@','\t','\r')):raise ValueError(label+'可能被表格软件作为公式执行，请核对来源或使用安全格式。')
    return value

def _metrics(definition):
    if not isinstance(definition,dict) or not isinstance(definition.get('version'),str) or not isinstance(definition.get('metrics'),list) or not 1<=len(definition['metrics'])<=MAX_METRICS:
        raise ValueError('指标定义无效。')
    rows={}
    for item in definition['metrics']:
        if not isinstance(item,dict) or not isinstance(item.get('code'),str) or not item['code'] or not isinstance(item.get('unit'),str) or item['unit'] not in UNIT_MULTIPLIERS or item['code'] in rows:raise ValueError('指标定义存在重复代码或不支持的单位。')
        rows[item['code']]=item
    return rows

def normalize(value,company,reference_report,definition):
    if isinstance(value,str):value=json.loads(value)
    if not isinstance(value,dict) or set(value)!={'schema','title','destination','spec_reference','valid_from','valid_to','scope_note','columns','metric_map'} or value['schema']!=SCHEMA:
        raise ValueError('交换格式字段或版本无效。')
    company=_plain(company,'机构',140);reference_report=_plain(reference_report,'参考报表',140);metrics=_metrics(definition)
    start=_day(value['valid_from']);end=_day(value['valid_to'])
    if start>end:raise ValueError('交换格式适用期起止无效。')
    cols=value['columns']
    if not isinstance(cols,list) or not 1<=len(cols)<=MAX_COLUMNS:raise ValueError('须配置1至40个有序字段。')
    output=[];headers=set();kinds=set()
    for row in cols:
        if not isinstance(row,dict) or set(row)!={'header','source','required','constant'} or row['source'] not in SOURCES or type(row['required']) is not bool:raise ValueError('格式字段、来源或必填设置无效。')
        header=_safe_cell(_plain(row['header'],'列名',100),'列名')
        if header.casefold() in headers:raise ValueError('列名不能重复。')
        headers.add(header.casefold());kinds.add(row['source'])
        if row['source']=='constant':constant=_safe_cell(_plain(row['constant'],'固定值',500),'固定值')
        elif row['constant']!='':raise ValueError('非固定值列不能带固定值。')
        else:constant=''
        output.append(dict(header=header,source=row['source'],required=row['required'],constant=constant))
    if 'indicator_code' not in kinds or not ('result' in kinds or {'numerator','denominator'}<=kinds):raise ValueError('须配置目标指标代码及结果，或配置目标指标代码及分子分母。')
    mapping=value['metric_map']
    if not isinstance(mapping,dict) or not 1<=len(mapping)<=len(metrics) or not set(mapping)<=set(metrics):raise ValueError('须明确选择可映射的指标，不能增加未知指标。')
    mapped={};targets=set()
    for code in sorted(mapping):
        target=_safe_cell(_plain(mapping[code],'目标指标代码',100),'目标指标代码')
        if target.casefold() in targets:raise ValueError('目标指标代码不能重复。')
        targets.add(target.casefold());mapped[code]=dict(target=target,title=metrics[code]['title'],unit=metrics[code]['unit'])
    return dict(schema=SCHEMA,company=company,reference_report=reference_report,catalog_version=definition['version'],definition_digest=digest(definition),
        title=_plain(value['title'],'格式名称',200),destination=_plain(value['destination'],'目标平台',200),spec_reference=_multiline(value['spec_reference'],'格式及来源依据',2000),
        valid_from=start,valid_to=end,scope_note=_multiline(value['scope_note'],'指标选择和未映射范围说明',2000),columns=output,metric_map=mapped)

def validate(snapshot,company,reference_report,definition):
    if not isinstance(snapshot,dict) or not isinstance(snapshot.get('metric_map'),dict):raise ValueError('交换格式快照无效。')
    try:
        draft={key:snapshot[key] for key in ('schema','title','destination','spec_reference','valid_from','valid_to','scope_note','columns')}
        draft['metric_map']={code:row['target'] for code,row in snapshot['metric_map'].items()}
        expected=normalize(draft,company,reference_report,definition)
    except (KeyError,TypeError) as exc:raise ValueError('交换格式快照不完整。') from exc
    if expected!=snapshot:raise ValueError('交换格式、指标定义、机构或映射快照已变化。')
    return expected

def render(profile,company,reference_report,definition,report):
    value=validate(profile,company,reference_report,definition)
    if not isinstance(report,dict) or report.get('company')!=company or report.get('status')!='Approved':raise ValueError('仅可导出同机构当前审核版报表。')
    if not report.get('reviewed_by') or not report.get('reviewed_at') or report.get('reviewed_by')==report.get('created_by'):raise ValueError('报表缺少独立审核信息。')
    content=report.get('content');actual=report.get('metrics')
    if not isinstance(content,dict) or not isinstance(actual,list) or normalize_report(content,definition)!=content or digest(content)!=report.get('content_digest') or digest(definition)!=report.get('definition_digest') or calculate(content,definition)!=actual:
        raise ValueError('报表冻结内容、定义或结果不一致。')
    if not value['valid_from']<=content['start']<=content['end']<=value['valid_to']:raise ValueError('报表期间超出已审核交换格式的适用期。')
    if str(report.get('period_start'))!=content['start'] or str(report.get('period_end'))!=content['end'] or report.get('catalog_version')!=content['catalog_version']:raise ValueError('报表期间或版本不一致。')
    omitted=[row['code'] for row in actual if row['code'] not in value['metric_map']];rows=[]
    for metric in actual:
        mapping=value['metric_map'].get(metric['code'])
        if not mapping:continue
        if metric['state']=='Missing':raise ValueError('原始量缺失的指标不能作为交换数据。')
        kinds={col['source'] for col in value['columns']}
        if metric['state']=='NoBase' and 'result' in kinds and not ({'state','denominator'}&kinds):
            raise ValueError('分母为零时须保留状态或分母，不能只导出空结果。')
        values=dict(indicator_code=mapping['target'],indicator_title=metric['title'],numerator=metric['n'],denominator=metric['d'],result=metric['result'],unit=metric['unit'],state=metric['state'],period_start=content['start'],period_end=content['end'],company=company,department=report.get('department') or '',definition_version=content['catalog_version'],numerator_reference=content['variables'][metric['numerator']]['reference'],denominator_reference=content['variables'][metric['denominator']]['reference'])
        cells=[]
        for col in value['columns']:
            item=col['constant'] if col['source']=='constant' else values[col['source']]
            if (item is None or item=='') and col['required']:raise ValueError('必填列 '+col['header']+' 缺少值；零分母不能替代为零结果。')
            cells.append(_safe_cell('' if item is None else item,col['header']))
        rows.append(cells)
    if not rows:raise ValueError('所选报表没有已配置的目标指标。')
    output=io.StringIO(newline='');writer=csv.writer(output,lineterminator='\r\n');writer.writerow([c['header'] for c in value['columns']]);writer.writerows(rows)
    csv_bytes=('\ufeff'+output.getvalue()).encode('utf-8')
    if len(csv_bytes)>4*1024*1024:raise ValueError('交换数据超过4 MiB，请缩小格式或报表。')
    return csv_bytes,dict(mapped=len(rows),omitted=omitted,scope_note=value['scope_note'])
