"""Source-line clues only; never infer or approve an indicator formula."""
import re
from rehab.quality_compare_rules import index

FIELD_LABELS={'numerator':'分子','denominator':'分母','unit':'单位'}
LABEL=re.compile(r'^\s*(分子|分母|单位)\s*[:：]\s*(.*?)\s*$')
NESTED=re.compile(r'(?:分子|分母|单位)\s*[:：]')
MAX_CLUES=10
MAX_LINE=512

def extract(extraction):
    result=index(extraction,include_lines=True)
    rows={}
    for code,section in result['sections'].items():
        fields={key:dict(state='NotRecognized',clues=[]) for key in FIELD_LABELS}
        if not section['available']:
            for field in fields.values():field['state']='Unavailable'
        else:
            found={label:[] for label in FIELD_LABELS.values()}
            overflow=set()
            for line in section['source_lines']:
                match=LABEL.fullmatch(line['text'])
                if not match:continue
                label,value=match.groups()
                if len(found[label])>=MAX_CLUES:overflow.add(label);continue
                raw=line['text'].strip()
                found[label].append(dict(page=line['page'],text=raw[:MAX_LINE],
                                         value=value[:MAX_LINE],complete_line=len(raw)<=MAX_LINE,
                                         ambiguous=not bool(value) or bool(NESTED.search(value))))
            for key,label in FIELD_LABELS.items():
                clues=found[label];entry=fields[key];entry['clues']=clues
                if label in overflow:entry['state']='Ambiguous';entry['truncated']=True
                elif len(clues)>1 or any(c['ambiguous'] or not c['complete_line'] for c in clues):entry['state']='Ambiguous'
                elif clues:entry['state']='SingleLine'
        rows[code]=fields
    return dict(fields=rows,blank_pages=result['blank_pages'])

def compare_fields(left,right,code):
    a=extract(left)['fields'].get(code);b=extract(right)['fields'].get(code)
    if a is None and b is None:raise ValueError('两份来源均未识别该代码。')
    fields=[]
    for key,label in FIELD_LABELS.items():
        x=a[key] if a else dict(state='NotRecognized',clues=[])
        y=b[key] if b else dict(state='NotRecognized',clues=[])
        if x['state']==y['state']=='SingleLine':
            state='Equal' if x['clues'][0]['value']==y['clues'][0]['value'] else 'Changed'
        else:state='Uncertain'
        fields.append(dict(key=key,label=label,state=state,left=x,right=y))
    return fields
