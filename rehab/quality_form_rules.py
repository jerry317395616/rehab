"""Draft-only indicator hints from exact, bounded public extraction text."""
import copy,re
from rehab.quality_compare_rules import index,HEADER
from rehab.quality_version_rules import normalize_definition
from rehab.quality_field_evidence import extract as field_evidence

ORDINAL=re.compile(r'^\s*(?:(?:[一二三四五六七八九十百]+|[0-9]+)[、.．]|[（(][一二三四五六七八九十百0-9]+[）)])\s*')

def hints(extraction):
    indexed=index(extraction);structured=field_evidence(extraction)['fields'];rows=[]
    for code,item in indexed['sections'].items():
        title='';header='';page=None;reason=item['reason']
        if item['available']:
            header=item['text'].splitlines()[0].strip();match=HEADER.search(header)
            if match and match.group(1)==code:
                proposed=ORDINAL.sub('',header[:match.start()]).strip()
                if proposed and len(proposed)<=200 and '<' not in proposed and '>' not in proposed and '\x00' not in proposed:
                    title=proposed;page=item['pages'][0];reason=''
                else:reason='TitleNeedsReview'
            else:reason='AmbiguousHeader'
        rows.append(dict(code=code,title=title,page=page,header=header,reason=reason,field_clues=structured[code]))
    return dict(rows=rows,blank_pages=indexed['blank_pages'],note='标题与分子、分母、单位均为原文单行线索，可能不完整；须对照原文件逐项审核，不能直接作为公式。')

def exact_reference(source,reference):
    if not isinstance(source,dict) or not isinstance(reference,dict) or not source.get('sha256') or source['sha256']!=reference.get('source_sha256'):
        raise ValueError('参考定义与候选附件摘要不同，不能直接复用公式。')
    try:
        content=dict(version='PREFILL-VERIFY',valid_from='2000-01-01',valid_to='2000-12-31',
                     variables=copy.deepcopy(reference['variables']),metrics=copy.deepcopy(reference['metrics']))
        if reference.get('decimal_variables'):content['decimal_variables']=copy.deepcopy(reference['decimal_variables'])
    except (KeyError,TypeError) as exc:raise ValueError('参考定义不完整。') from exc
    checked=normalize_definition(content,source)
    return dict(variables=checked['variables'],metrics=checked['metrics'],subsets=checked['subsets'],decimal_variables=checked.get('decimal_variables',[]),
                note='仅复制相同文件摘要的已登记定义；适用日期和版本编号须填写，仍须独立审核。')
