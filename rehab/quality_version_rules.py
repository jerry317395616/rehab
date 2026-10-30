"""Closed ratio definitions, explicit source and effective period; never infer clinical formulae."""
from datetime import date
import json
import re
from rehab.quality_catalog import VERSION, VARIABLES, SUBSETS, PDF_SHA
from rehab.screening_rules import text
from rehab.quality_rules import UNIT_MULTIPLIERS

CATALOG = 'Rehab Quality Catalog Version'
EVENT = 'Rehab Quality Catalog Event'

def normalize_definition(value, candidate):
    if isinstance(value, str): value = json.loads(value)
    keys={'version','valid_from','valid_to','variables','metrics'}
    if not isinstance(value, dict) or set(value) not in (keys,keys|{'decimal_variables'}):
        raise ValueError('指标版本字段不完整或包含额外字段。')
    v = text(value['version'], '版本编号', 80).upper()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,79}', v) or v == VERSION.upper():
        raise ValueError('版本编号无效或与内置版本相同。')
    start = date.fromisoformat(value['valid_from']); end = date.fromisoformat(value['valid_to'])
    if str(start) != value['valid_from'] or str(end) != value['valid_to'] or start > end:
        raise ValueError('指标版本适用日期无效。')
    variables = value['variables']; metrics = value['metrics']
    if not isinstance(variables, dict) or not 1 <= len(variables) <= 150:
        raise ValueError('必须配置 1 至 150 项原始量。')
    output_vars = {}
    for key, label in variables.items():
        if not isinstance(key,str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,59}',key): raise ValueError('原始量编号须为小写字母、数字或下划线。')
        output_vars[key] = text(label,'原始量名称',200)
        if '<' in output_vars[key] or '>' in output_vars[key]: raise ValueError('原始量名称不能包含 HTML 标记。')
    if not isinstance(metrics,list) or not 1 <= len(metrics) <= 100: raise ValueError('必须配置 1 至 100 项指标。')
    out=[]; seen=set(); used=set(); subsets=[]
    for m in metrics:
        if not isinstance(m,dict) or set(m)!={'code','title','numerator','denominator','unit','page'}: raise ValueError('指标字段不完整或包含额外字段。')
        code=text(m['code'],'指标代码',60)
        if not re.fullmatch(r'[A-Z][A-Z0-9-]{0,59}',code) or code in seen: raise ValueError('指标代码无效或重复。')
        seen.add(code)
        if m['numerator'] not in output_vars or m['denominator'] not in output_vars: raise ValueError('指标分子和分母须引用已登记原始量。')
        if not isinstance(m['unit'],str) or m['unit'] not in UNIT_MULTIPLIERS: raise ValueError('请选择受支持的百分比、床位配比、人均次数或平均天数。')
        if type(m['page']) is not int or not 1 <= m['page'] <= candidate['total_pages']: raise ValueError('指标原文页码无效。')
        used.update((m['numerator'],m['denominator']))
        if m['unit']=='%': subsets.append([m['numerator'],m['denominator']])
        title=text(m['title'],'指标名称',200)
        if '<' in title or '>' in title: raise ValueError('指标名称不能包含 HTML 标记。')
        out.append(dict(code=code,title=title,numerator=m['numerator'],denominator=m['denominator'],unit=m['unit'],page=m['page']))
    if used != set(output_vars): raise ValueError('每项原始量须至少用于一个指标。')
    decimals=value.get('decimal_variables',[])
    if not isinstance(decimals,list) or any(not isinstance(x,str) or x not in output_vars for x in decimals) or len(set(decimals))!=len(decimals):raise ValueError('小数原始量选择无效。')
    for key in decimals:
        uses=[m for m in out if key in (m['numerator'],m['denominator'])]
        if not uses or any(m['unit']!='天/人' or m['numerator']!=key or m['denominator']==key for m in uses):
            raise ValueError('小数原始量仅能作为平均天数的总天数分子，人数及其他指标仍须使用整数。')
    # Retain built-in cross-population checks only when the captured PDF is
    # byte-identical and the relevant variable labels remain exactly the same.
    if candidate.get('sha256') == PDF_SHA:
        for child,parent in SUBSETS:
            if (child in output_vars and parent in output_vars and output_vars[child] == VARIABLES[child]
                and output_vars[parent] == VARIABLES[parent] and [child,parent] not in subsets):
                subsets.append([child,parent])
    result=dict(version=v,valid_from=str(start),valid_to=str(end),source_sha256=candidate['sha256'],source_page=candidate['source_url'],source_pdf=candidate['source_url'],
                source_candidate=candidate['name'],variables=output_vars,metrics=out,subsets=subsets)
    if decimals:result['decimal_variables']=sorted(decimals)
    return result

def period_allowed(definition, start, end):
    if not definition.get('valid_from') or not definition.get('valid_to'): return True
    return definition['valid_from'] <= str(start) <= str(end) <= definition['valid_to']

