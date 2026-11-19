"""Clinical workspace rules; drafts, facts, signatures and accounting stay distinct."""
import json
from datetime import datetime
from rehab.assessment_rules import digest,integer,score_evaluation,validate_note

KINDS={'Assessment','AssessmentOrder','ReportChange','Goal','Plan','PlanTemplate','PathTemplate','Path','PathTask','PathExit','PathVariance','MDT','MDTOpinion','MDTAction','Summary','OrderDraft','Setting','Output'}
STATES={'Draft','Returned','Pending Review','Pending Signature','Effective','Published','Suspended','Superseded','Voided','Scheduled','In Progress','Assigned','Completed','Exited','Cancelled','Prepared'}


def text(value,label,required=True,maximum=4000):
    return validate_note(value,label,required,maximum)


def object_value(value):
    if isinstance(value,str):
        if len(value)>500000:raise ValueError('本次内容超过可核验范围。')
        value=json.loads(value)
    if not isinstance(value,dict) or len(value)>60:raise ValueError('业务内容必须是有效对象。')
    if len(json.dumps(value,ensure_ascii=False,allow_nan=False))>500000:raise ValueError('本次内容过大。')
    return value


def rows(value,label,maximum=100,required=True):
    if not isinstance(value,list) or not (1 if required else 0)<=len(value)<=maximum or any(not isinstance(r,dict) for r in value):raise ValueError(f'{label}须为有效的逐项记录。')
    return value


def stamp(value,label):
    try:result=datetime.fromisoformat(value)
    except (ValueError,TypeError):raise ValueError(f'请填写有效的{label}。') from None
    if result.tzinfo:raise ValueError(f'{label}须采用医院本地时间。')
    return result


def interval(start,end):
    start,end=stamp(start,'开始时间'),stamp(end,'结束时间')
    if start>=end:raise ValueError('结束时间必须晚于开始时间。')
    return start,end


def assessment_answers(definition,values,complete=False):
    source=definition['parameters'];values=rows(values,'评估题项',500)
    if len(values)!=len(source):raise ValueError('评估题项数量与冻结量表不一致。')
    result=[];native=[];errors=[]
    for p,r in zip(source,values):
        if r.get('idx')!=p['idx'] or r.get('state') not in ('Unanswered','Answered','Unable'):raise ValueError('题项序号或记录状态不正确。')
        state=r['state'];reason=text(r.get('reason',''),'无法评估原因',False,2000)
        if state!='Answered' and r.get('score') not in (None,''):raise ValueError('未评或无法评估不能填写分数，零分须明确已评。')
        missing=state=='Answered' and r.get('score') in (None,'')
        native.append(dict(idx=p['idx'],answered=int(state=='Answered' and not missing),score=r.get('score') if state=='Answered' and not missing else None))
        if missing:errors.append(dict(idx=p['idx'],parameter=p['parameter'],message='已选择已评但尚未登记分值；草稿保留为空，不能按零分或完整结果提交。'))
        if state!='Answered':errors.append(dict(idx=p['idx'],parameter=p['parameter'],message=('请补充无法评估原因；本冻结规则不允许缺失值进入完整总分。' if not reason else '本冻结规则要求全部题项有分值；无法评估保留原因，不能以零分补齐。') if state=='Unable' else '请完成本项评分。'))
        result.append(dict(idx=p['idx'],state=state,score=r.get('score') if state=='Answered' else None,reason=reason))
    ordered,total,details=score_evaluation(definition,native,complete=False)
    if details is not None:
        mandatory=set(details['missing_required'])
        errors=[error for error in errors if error['idx'] in mandatory or result[error['idx']-1]['state']=='Answered']
        if not details['ready'] and not errors:
            errors.append(dict(message='量表作答未达到最低有效题数。'))
    for r,n in zip(result,ordered):r['score']=n['score']
    if complete and errors:raise ValueError('请处理全部缺项及无法评估项，本规则不允许据此形成完整总分。')
    return dict(answers=result,native=ordered,total=total if not errors else None,partial_total=total,errors=errors,complete=not errors)


def merge_answers(base,server,local,choices):
    """Three-way comparison. Every simultaneous differing edit needs an explicit choice."""
    clean=lambda r:{k:r.get(k) for k in ('idx','state','score','reason')}
    b={r['idx']:clean(r) for r in base};s={r['idx']:clean(r) for r in server};l={r['idx']:clean(r) for r in local}
    if set(b)!=set(s) or set(s)!=set(l):raise ValueError('冲突草稿不属于同一冻结题项版本。')
    result=[];conflicts=[]
    for idx in sorted(b):
        if l[idx]==b[idx]:value=s[idx]
        elif s[idx]==b[idx] or s[idx]==l[idx]:value=l[idx]
        else:
            choice=choices.get(str(idx))
            if choice not in ('server','local'):conflicts.append(idx);continue
            value=s[idx] if choice=='server' else l[idx]
        result.append(dict(value))
    if conflicts:raise ValueError('请逐项选择冲突答案：'+','.join(map(str,conflicts)))
    return result


def merge_fields(base,server,local,choices):
    result=dict(local)
    for key in ('conclusion','recommendations','problem','goal','review_on','observed_at','notes'):
        b,s,l=base.get(key,''),server.get(key,''),local.get(key,'')
        if l==b:result[key]=s
        elif s==b or s==l:result[key]=l
        elif choices.get(key) in ('server','local'):result[key]=s if choices[key]=='server' else l
        else:raise ValueError('请明确选择冲突字段：'+key)
    return result


def require_review(author,reviewer,actor,status):
    if status!='Pending Review':raise ValueError('本版本已不在待审核状态。')
    if actor!=reviewer:raise ValueError('仅本版本指定的审核医师可办理。')
    if actor==author:raise ValueError('申请人与审核人必须分开，不能自审。')


def comparable(reports):
    if len(reports)<2:return False,'请选择至少两份报告。'
    keys={(r['patient'],r['encounter_key'],r['template_digest'],r['scale_min'],r['scale_max'],r['score_algorithm']) for r in reports}
    return (True,'同就诊、同量表与冻结规则版本；差值仅表示数值变化。') if len(keys)==1 else (False,'患者、就诊、量表规则或满分不一致，不能直接计算差值。')
