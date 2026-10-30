"""Compare bounded extracted text as review evidence, never as policy conclusions."""
import re

CODE=re.compile(r'(?<![A-Za-z0-9])REH-[A-Z0-9]{1,12}-[0-9]{2,4}(?![A-Za-z0-9])')
HEADER=re.compile(r'[（(]\s*(REH-[A-Z0-9]{1,12}-[0-9]{2,4})\s*[）)]')
MAX_CODES=300
MAX_SECTION=20000
MAX_TEXT=180000

def index(value, *, include_lines=False):
    if not isinstance(value,dict) or type(value.get('total_pages')) is not int or not 1<=value['total_pages']<=60:
        raise ValueError('来源页数无效。')
    pages=value.get('pages')
    if not isinstance(pages,list) or len(pages)!=value['total_pages']:raise ValueError('来源页不完整。')
    lines=[];seen=set();blank=[];size=0
    for number,page in enumerate(pages,1):
        if not isinstance(page,dict) or page.get('page')!=number or not isinstance(page.get('text'),str):raise ValueError('来源页面顺序无效。')
        content=page['text'];size+=len(content)
        if '\x00' in content:raise ValueError('来源文本包含无效字符。')
        if size>MAX_TEXT:raise ValueError('来源文本超过范围。')
        seen.update(CODE.findall(content))
        if not content.strip():blank.append(number)
        lines.extend((number,line.rstrip()) for line in content.splitlines())
    if len(seen)>MAX_CODES:raise ValueError('指标代码超过对照范围。')
    boundaries=[];headers={}
    for i,(page,line) in enumerate(lines):
        matches=list(HEADER.finditer(line))
        if not matches:continue
        boundaries.append(i)
        for match in matches:
            code=match.group(1);headers.setdefault(code,[]).append((i,bool(len(matches)==1 and line[:match.start()].strip())))
    result={}
    for code in sorted(seen):
        positions=headers.get(code,[])
        if len(positions)!=1 or not positions[0][1]:
            result[code]=dict(available=False,reason='AmbiguousHeader',pages=[],text=None);continue
        start=positions[0][0];end=next((i for i in boundaries if i>start),len(lines));selected=lines[start:end]
        if not selected:
            result[code]=dict(available=False,reason='MissingText',pages=[],text=None);continue
        first,last=selected[0][0],selected[-1][0];page_numbers=list(range(first,last+1));content='\n'.join(line for _,line in selected).strip()
        end_page=lines[end][0] if end<len(lines) else value['total_pages']
        if any(first<=p<=end_page for p in blank):
            result[code]=dict(available=False,reason='BlankPage',pages=page_numbers,text=None)
        elif len(content)>MAX_SECTION:
            result[code]=dict(available=False,reason='SectionTooLong',pages=page_numbers,text=None)
        else:
            result[code]=dict(available=True,reason='',pages=page_numbers,text=content)
            if include_lines:result[code]['source_lines']=[dict(page=page,text=line) for page,line in selected]
    return dict(sections=result,blank_pages=blank)

def compare(left,right):
    a=index(left);b=index(right);rows=[]
    for code in sorted(set(a['sections'])|set(b['sections'])):
        x=a['sections'].get(code);y=b['sections'].get(code)
        if (x and not x['available']) or (y and not y['available']):state='Uncertain'
        elif not x:state='Uncertain' if a['blank_pages'] else 'OnlyRight'
        elif not y:state='Uncertain' if b['blank_pages'] else 'OnlyLeft'
        else:state='TextEqual' if x['text']==y['text'] else 'TextChanged'
        rows.append(dict(code=code,state=state,left_pages=x['pages'] if x else [],right_pages=y['pages'] if y else [],
                         left_available=bool(x and x['available']),right_available=bool(y and y['available'])))
    return dict(rows=rows,left_blank_pages=a['blank_pages'],right_blank_pages=b['blank_pages'])

def section(left,right,code):
    if not isinstance(code,str) or not CODE.fullmatch(code):raise ValueError('指标代码无效。')
    a=index(left)['sections'].get(code);b=index(right)['sections'].get(code)
    if not a and not b:raise ValueError('两份来源均未识别该代码。')
    return dict(code=code,left=a,right=b)
