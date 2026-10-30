"""Personal ledger request limits; dates are hospital-local calendar dates."""
from datetime import date

KINDS = ('reviews', 'assessments', 'treatments', 'nursing', 'followups')
PAGE_SIZE = 20
MAX_DAYS = 93


def request(kind, start, end, page, today):
    if kind not in KINDS:
        raise ValueError('请选择工作记录类型。')
    try:
        if not all(isinstance(x,str) and len(x)==10 for x in (start,end)):
            raise ValueError
        first=date.fromisoformat(start);last=date.fromisoformat(end);current=date.fromisoformat(str(today))
        if first.isoformat()!=start or last.isoformat()!=end:raise ValueError
    except (ValueError,TypeError):
        raise ValueError('请选择有效的开始和结束日期。') from None
    if first>last or last>current or (last-first).days>=MAX_DAYS:
        raise ValueError('日期须在今天或以前，且查询范围不超过93天。')
    if isinstance(page,bool):raise ValueError('页码无效。')
    try:number=int(page)
    except (TypeError,ValueError):raise ValueError('页码无效。') from None
    if str(number)!=str(page) or not 1<=number<=10000:raise ValueError('页码无效。')
    return dict(kind=kind,start=first.isoformat(),end=last.isoformat(),page=number)
