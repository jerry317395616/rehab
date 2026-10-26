"""Calendar display helpers; they never relax the actual scheduling constraints."""
from datetime import date
from rehab.schedule_view_rules import lanes,minute,merged_minutes


def date_window(starts_on,ends_on,today):
    try:
        if not isinstance(starts_on,str) or not isinstance(ends_on,str) or len(starts_on)!=10 or len(ends_on)!=10:raise ValueError
        left,right=date.fromisoformat(starts_on),date.fromisoformat(ends_on)
    except (ValueError,TypeError):raise ValueError('请选择有效的排程起止日期。') from None
    if left<date.fromisoformat(str(today)) or right<left or (right-left).days>13:raise ValueError('排程须从今天或未来开始，每批最多覆盖14天。')
    return left.isoformat(),right.isoformat()


def summary(requests,assignments):
    return dict(orders=len(requests),patients=len({r['patient'] for r in requests}),requested=sum(int(r['count']) for r in requests),
                arranged=len(assignments),therapists=len({r['assigned_to'] for r in assignments}))


def timeline(board,assignments,manual_jobs=(),task_names=(),applied=False):
    group,day=board['group_by'],board['date'];manual=set(manual_jobs);own=set(task_names);rows={}
    keys={r.get(group) or '__unassigned__' for r in assignments if r.get(group) or group!='equipment'}
    keys.update(r.get(group) or '__unassigned__' for r in board['tasks'] if r['name'] in own)
    for row in board['rows']:
        if row['key'] not in keys:continue
        rows[row['key']]={**row,'tasks':[],'proposed_minutes':0}
        for task in row['tasks']:
            if task['status'] not in ('Scheduled','Accepted','Completed'):continue
            rows[row['key']]['tasks'].append({**task,'name':'task:'+task['name'],'source_name':task['name'],'kind':'current' if task['name'] in own else 'existing'})
    if not applied:
        for task in assignments:
            if str(task['starts_at'])[:10]!=day:continue
            if group=='equipment' and not task.get(group):continue
            key=task.get(group) or '__unassigned__'
            label=task.get('assigned_to_label') if group=='assigned_to' else task.get('patient_name') if group=='patient' else task.get(group+'_label')
            row=rows.setdefault(key,dict(key=key,label=label or '名称不可读取',tasks=[],shifts=[],unavailable=[],disabled=False,shift_minutes=None,occupied_minutes=0,proposed_minutes=0,**({'therapist':key} if group=='assigned_to' else {})))
            row['tasks'].append({**task,'name':'plan:'+task['job'],'kind':'manual' if task['job'] in manual else 'proposed',
                'start_minute':minute(task['starts_at'],day),'end_minute':minute(task['ends_at'],day)})
    for row in rows.values():
        positions,count=lanes(row['tasks']);row['lanes']=count
        for task in row['tasks']:task['lane']=positions[task['name']]
        row['proposed_minutes']=merged_minutes([r for r in row['tasks'] if r['kind'] in ('manual','proposed')],day)
    bounds=[v for row in rows.values() for task in [*row['tasks'],*row['shifts'],*row.get('unavailable',[])] for v in (task['start_minute'],task['end_minute'])]
    left=max(0,int(min([480,*bounds])//60)*60);right=min(1440,int((max([1080,*bounds])+59)//60)*60)
    return dict(date=day,group_by=group,rows=list(rows.values()),start_minute=left,end_minute=right,timezone=board['timezone'],now=board['now'],
        existing=sum(t['kind'] in ('existing','current') for r in rows.values() for t in r['tasks']),proposed=sum(t['kind'] in ('proposed','manual') for r in rows.values() for t in r['tasks']),
        note='仅显示本方案涉及资源的当前授权占用；空白格不代表可预约，未保存的方案不占用资源。' if not applied else '当前授权范围的实际占用；本方案任务以当前状态展示，原安排保留在方案清单，已取消及未完成任务不计占用。')
