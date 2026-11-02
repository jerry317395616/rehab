"""Pure patient-index and merge-review checks."""

def review_error(source, target, requester, reviewer, action):
    if action not in ('approve','reject'):return '请选择通过或退回。'
    if not source or not target or source==target:return '请选择两个不同的患者主索引。'
    if not requester or not reviewer or requester==reviewer:return '必须由另一位管理人员独立复核。'
    return None


def chain_root(name,parents,limit=1000):
    seen=set();cur=name
    while cur:
        if cur in seen or len(seen)>=limit:raise ValueError('患者主索引存在循环或关联过多。')
        if cur not in parents:raise ValueError('患者主索引关联缺失。')
        seen.add(cur);nxt=parents[cur]
        if not nxt:return cur
        cur=nxt
    raise ValueError('患者主索引无效。')
