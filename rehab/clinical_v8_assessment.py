"""Frozen scale entry, role-bound items, three-way drafts and report handoff."""
import json
from uuid import uuid5,NAMESPACE_URL
import frappe
from frappe.utils import now_datetime,get_datetime,getdate,nowdate
from rehab import clinical_v8_store as S
from rehab import assessment_api as A
from rehab import assessment_workbench_api as W
from rehab.assessment_rules import snapshot_from_task,digest
from rehab.clinical_v8_rules import assessment_answers,merge_answers,merge_fields,rows,text
from rehab.protocol_api import version


def encounter(task):return 'ip:'+task.inpatient_record if task.inpatient_record else 'pe:'+task.patient_encounter if task.patient_encounter else ''


def wrapper(task):
    names=frappe.get_all(S.RECORD,filters={'kind':'Assessment','source_doctype':A.TASK,'source_name':task.name},pluck='name',order_by='revision desc',limit_page_length=1)
    return S.read(names[0]) if names else None


def initial(task):
    return dict(answers=[dict(idx=r.idx,state='Answered' if r.answered else 'Unanswered',score=r.score if r.answered else None,reason='') for r in task.responses],
        conclusion=task.conclusion or '',recommendations=task.recommendations or '',problem='',goal='',review_on='',observed_at=str(task.assessed_at) if task.assessed_at else '',
        native_modified=str(task.modified),template_digest=task.template_digest,responsibilities=[],signers=[],notes='')


def queue(filters,page):
    W.access();native={}
    for key in ('patient','company','department','stage','assessment_template','assigned_to','assigned_by'):
        if filters.get(key):native[key]=S.V.ident(filters[key])
    if filters.get('encounter'):
        key=filters['encounter']
        if not filters.get('patient'):frappe.throw('按就诊查询须同时选择患者。')
        S.context(filters['patient'],key,filters.get('patient_episode',''))
        native['inpatient_record' if key.startswith('ip:') else 'patient_encounter']=key[3:]
    view=filters.get('view','pending')
    if view=='mine':native.update(assigned_to=frappe.session.user,status=['in',['Assigned','In Progress']])
    elif view=='pending':native['status']=['in',['Assigned','In Progress']]
    elif view in ('results','completed'):native.update(status='Completed',docstatus=1)
    elif view=='cancelled':native['status']='Cancelled'
    elif view=='signing':
        names=frappe.get_all(S.RECORD,filters={'kind':'Assessment','status':'Pending Signature'},pluck='source_name',limit_page_length=2001)
        if len(names)>2000:frappe.throw('请按患者限定待签报告。')
        native['name']=['in',names or ['__none__']]
    elif view!='all':frappe.throw('评估队列视图无效。')
    if filters.get('patient_episode'):
        episode=S.E.get_episode(S.V.ident(filters['patient_episode']))
        linked={r['source_name'] for r in episode['links'] if r['section']=='assessments' and r['status']=='Active'}
        if 'name' in native:linked&=set(native['name'][1])
        native['name']=['in',sorted(linked) or ['__none__']]
    if filters.get('starts_on') or filters.get('ends_on'):
        start,end=filters.get('starts_on'),filters.get('ends_on')
        if start and end and getdate(start)>getdate(end):frappe.throw('请填写有效起止日期。')
        dated=view in ('results','completed')
        low=str(getdate(start))+(' 00:00:00' if dated else '') if start else None
        high=str(getdate(end))+(' 23:59:59' if dated else '') if end else None
        native['assessed_at' if dated else 'due_date']=['between',[low,high]] if low and high else ['>=',low] if low else ['<=',high]
    search=S.rule(text,filters.get('search',''),'检索词',False,100)
    fields=list(A.LIST_FIELDS)
    values=W.query(fields,native,search,order_by='modified desc,name desc',start=(page-1)*20,limit_page_length=21)
    result=[]
    for row in values[:20]:
        row=dict(row);task=A._read_task(row['name']);doc=wrapper(task)
        owner=A._capabilities(task)['can_edit'];roles=S.roles()
        delegated=bool(doc and doc.status in ('Draft','Returned') and task.status in ('Assigned','In Progress') and not task.docstatus and any(p.get('user')==frappe.session.user and p.get('role') in roles for p in json.loads(doc.content_json).get('responsibilities',[])))
        row.update(report_status=doc.status if doc else ('内部已归档' if task.docstatus==1 else task.status),clinical_record=doc.name if doc else None,encounter_key=encounter(task),template_digest=task.template_digest,
            patient_name=S.V.P.patient_doc(task.patient).patient_name,assigned_to_name=frappe.db.get_value('User',task.assigned_to,'full_name'),can_edit=owner,can_fill=owner or delegated)
        result.append(S.plain(row))
    counts=W.query([{'COUNT':'name','as':'total'}],native,search,order_by=None,limit_page_length=0)
    total=int(counts[0].total) if counts else 0
    return dict(rows=result,page=page,has_more=page*20<total,total=total,can_assign=A._can_assign())


def detail(name):
    value=W.get_workspace(name);task=A._read_task(name);doc=wrapper(task);content=json.loads(doc.content_json) if doc else initial(task)
    definition=snapshot_from_task(task);score=S.rule(assessment_answers,definition,content['answers'])
    delegated={r['idx']:r for r in content.get('responsibilities',[])}
    editable=[]
    if task.status in ('Assigned','In Progress') and not task.docstatus and (doc is None or doc.status in ('Draft','Returned')):
        for p in definition['parameters']:
            party=delegated.get(p['idx'])
            if party and party['user']==frappe.session.user and party['role'] in S.roles():editable.append(p['idx'])
            elif not party and task.assigned_to==frappe.session.user and task.assigned_role in S.roles():editable.append(p['idx'])
    value.update(definition=definition,workspace_record=S.public(doc) if doc else None,content=content,score=score,editable_items=editable,encounter_key=encounter(task),
        can_conclude=bool(A._capabilities(task)['can_edit']),signature=dict(status='Not Configured',verified=False,notice='任务数据归档与正式医护签署分别记录；CA未接通时报告保持待签。'))
    if encounter(task):
        from rehab.assessment_history_sources import history
        value['baseline']=baseline(task,doc.patient_episode if doc else '')
    return S.plain(value)


def baseline(task,episode=''):
    filters={'patient':task.patient,'company':task.company,'assessment_template':task.assessment_template,'status':'Completed','docstatus':1,'template_digest':task.template_digest}
    filters['inpatient_record' if task.inpatient_record else 'patient_encounter']=task.inpatient_record or task.patient_encounter
    if episode:
        links=S.E.get_episode(episode)['links'];filters['name']=['in',[r['source_name'] for r in links if r['section']=='assessments' and r['status']=='Active' and r['source_name']!=task.name] or ['__none__']]
    names=frappe.get_list(A.TASK,filters=filters,pluck='name',order_by='assessed_at desc,name',limit_page_length=10)
    from rehab.assessment_history_sources import read
    result=[]
    for name in names:
        _,value,_,_=read(name);result.append(value)
    return dict(records=S.plain(result),notice='同次就诊、同冻结量表版本，基线只读。本次题项须重新评估。')


def preview(action,data):
    if action=='assignment':return assignment_preview(data)
    if action=='entry':
        task=A._read_task(S.V.ident(data['name']));content=data['content']
        score=S.rule(assessment_answers,snapshot_from_task(task),content['answers'])
        problems=list(score['errors'])
        for field,label in [('observed_at','实际评估时间'),('problem','功能问题'),('conclusion','专业结论'),('recommendations','后续建议'),('review_on','复评日期')]:
            if not content.get(field):problems.append(dict(field=field,message='请填写'+label))
        if content.get('observed_at') and get_datetime(content['observed_at'])>now_datetime():problems.append(dict(field='observed_at',message='实际评估时间不能晚于当前医院时间。'))
        if content.get('review_on') and content.get('observed_at') and getdate(content['review_on'])<getdate(content['observed_at']):problems.append(dict(field='review_on',message='复评日期不能早于本次评估。'))
        if content.get('goal'):
            goal=S.read(content['goal'],kind='Goal')
            if (goal.patient,goal.encounter_key)!=(task.patient,encounter(task)):S.deny('关联目标不属于本次评估就诊。')
        frozen={k:content.get(k,'') for k in ('conclusion','recommendations','problem','goal','review_on','observed_at','notes')}
        frozen['answers']=[{k:r.get(k) for k in ('idx','state','score','reason')} for r in score['answers']]
        return dict(score=score,problems=problems,ready=not problems,token=digest([task.name,str(task.modified),frozen]),task=A._public_task(task))
    if action=='conflict':
        value=detail(data['name']);return dict(server=value['content'],server_modified=value['workspace_record']['modified'] if value['workspace_record'] else '',native_modified=value['task']['modified'],template_digest=value['task']['template_digest'])
    frappe.throw('评估预览操作无效。')


def assignment_plan(patient,encounter,assignments,stage,due_date):
    if len({r.get('template') for r in assignments})!=len(assignments):frappe.throw('同阶段同量表不能对同一患者重复派工；题项协作请在同一任务内分配职责。')
    plan=S.V.assignment_plan(patient,encounter,assignments,stage,due_date)
    for item in list(plan['missing']):
        criteria=dict(patient=patient,company=plan['company'],assessment_template=item['template'],stage=stage,status=['in',['Assigned','In Progress']],docstatus=0)
        criteria['inpatient_record' if encounter.startswith('ip:') else 'patient_encounter']=encounter[3:]
        names=frappe.get_all(A.TASK,filters=criteria,pluck='name',limit_page_length=3)
        if len(names)>1:frappe.throw('同就诊、阶段与量表存在重复待办，须先由临床核对。')
        if names:
            task=A._read_task(names[0])
            from rehab.assessment_profile_sources import source,resolved_snapshot
            if task.template_digest!=digest(resolved_snapshot(source(item['template']))):frappe.throw('既有量表冻结版本不同，须先核对原待办。')
            plan['missing'].remove(item);plan['existing'].append(S.V.task_summary(A._public_task(task)));plan['versions'].append([task.name,str(task.modified)])
    plan['token']=digest([plan['token'],plan['existing'],plan['missing'],plan['versions']])
    return plan


def batch_plans(row,data):
    values=S.rule(rows,data['assignments'],'量表责任分派',10)
    if len({r.get('template') for r in values})!=len(values):frappe.throw('同阶段同量表须在同一任务内协作，不能重复派工。')
    plans=[]
    for value in values:
        due=value.get('due_date') or data['due_date']
        if getdate(due)<getdate():frappe.throw('新任务完成时限不得早于当前医院日期。')
        plans.append(dict(plan=assignment_plan(row['patient'],row['encounter'],[{k:value[k] for k in ('template','assignee','role')}],data['stage'],due),due_date=due))
    return plans


def assignment_preview(data):
    if not A._can_assign():S.deny()
    patients=S.rule(rows,data['patients'],'患者选择',20);assignments=S.rule(rows,data['assignments'],'量表责任分派',30);result=[]
    for patient in patients:
        row=dict(patient=patient['patient'],encounter=patient['encounter'],episode=patient.get('episode',''))
        try:
            S.context(row['patient'],row['encounter'],row['episode'],active=True)
            plans=batch_plans(row,data)
            row.update(valid=True,existing=[t for p in plans for t in p['plan']['existing']],new_count=sum(len(p['plan']['missing']) for p in plans),deadlines=[dict(template=p['plan']['missing'][0]['template'] if p['plan']['missing'] else p['plan']['existing'][0]['assessment_template'],due_date=p['due_date']) for p in plans],token=digest(plans))
        except (frappe.ValidationError,frappe.PermissionError) as e:row.update(valid=False,reason=str(e));frappe.clear_messages()
        result.append(S.plain(row))
    return dict(rows=result,token=digest([result,assignments,data['stage'],data['due_date']]))


def ensure_wrapper(task,episode=''):
    doc=wrapper(task)
    if doc:return doc
    if not A._capabilities(task)['can_edit']:S.deny('须由原任务责任人开始本次评估。')
    key=encounter(task)
    if not key:frappe.throw('任务缺少明确就诊，须先核对原派工记录。')
    S.context(task.patient,key,episode)
    return S.create('Assessment',task.template_name_snapshot or task.assessment_template,initial(task),task.company,task.patient,key,episode,
        A.TASK,task.name,responsible=task.assigned_to)


def command(action,data,request):
    if action=='assessment_cancel':
        task=A._read_task(S.V.ident(data['name']),lock=True);doc=wrapper(task)
        if doc:
            version(doc,data.get('expected_modified'))
            if doc.status not in ('Draft','Returned'):frappe.throw('已冻结评估不能取消草稿，请按报告审核流程处理并保留原件。')
        reason=S.rule(text,data.get('reason'),'取消原因',True,2000)
        A.cancel_task(task.name,reason,data.get('native_modified'))
        if doc:
            doc.status='Cancelled';S.save(doc,'Assessment Cancelled',reason)
        refs=(S.refs_for(doc) if doc else [])+[dict(kind='assessment',name=task.name)]
        return dict(name=task.name,status='Cancelled',cancelled=True,message='未完成评估已取消，原草稿、题项和操作历史保留。取消任务不表示已退费；既有收费须按原收费来源核对。'),refs,dict(patient=task.patient,encounter=encounter(task))
    if action=='assessment_assign':
        batch_preview=assignment_preview(data);S.V.validate_token(batch_preview['token'],data['token']);results=[]
        from rehab.patient_v7_effects import snapshot,restore
        for i,row in enumerate(batch_preview['rows']):
            state=snapshot(frappe.db,frappe.local);savepoint='clinical_assessment_'+str(i);frappe.db.savepoint(savepoint)
            try:
                if not row['valid']:frappe.throw(row['reason'])
                plans=batch_plans(row,data);S.V.validate_token(digest(plans),row['token']);tasks=[]
                for j,p in enumerate(plans):tasks.extend(S.V.assign_plan(p['plan'],data['stage'],p['due_date'],data.get('remarks',''),str(uuid5(NAMESPACE_URL,request+':'+str(i)+':'+str(j)))))
                if row['episode']:
                    for task in tasks:
                        links=frappe.db.sql(f"select name from `tab{S.E.LINK}` where section='assessments' and source_name=%s and status='Active' for update nowait",(task['name'],),as_dict=True)
                        if links:
                            if len(links)!=1:frappe.throw('既有评估存在多份有效疗程关联，请先核对。')
                            _,parent,_=S.E.read_link(links[0].name,lock=True)
                            if parent.name!=row['episode']:frappe.throw('既有待评任务已关联其他康复疗程，不能静默改绑。')
                        else:S.E.add_source(row['episode'],'assessments',task['name'],str(uuid5(NAMESPACE_URL,request+':link:'+task['name'])),evidence='评估责任派工明确关联本疗程',confirmed=True)
                results.append(dict(**row,status='Assigned',tasks=tasks))
            except (frappe.ValidationError,frappe.PermissionError) as error:
                frappe.db.rollback(save_point=savepoint);restore(state,frappe.local);frappe.clear_messages();results.append(dict(**row,status='Failed',reason=str(error)))
        refs=[dict(kind='assessment',name=t['name']) for row in results if row['status']=='Assigned' for t in row['tasks']]
        refs.extend(dict(kind='visit',patient=r['patient'],name=r['encounter']) for r in results if r['status']=='Assigned')
        if not refs:frappe.throw('本次任务未分派，请核对后重试：'+'；'.join(r['patient']+'：'+r.get('reason','未通过当前来源核验') for r in results[:5]))
        return dict(status='Partial' if any(r['status']=='Failed' for r in results) else 'Assigned',results=results,message='已按逐人逐量表返回派工与复用结果。'),refs,{}
    task=A._read_task(S.V.ident(data['name']),lock=True);doc=ensure_wrapper(task,data.get('episode',''))
    refs=S.refs_for(doc)+[dict(kind='assessment',name=task.name)];extra=dict(patient=task.patient,encounter=encounter(task))
    if action=='assessment_start':return dict(name=doc.name,status=doc.status),refs,extra
    version(doc,data['expected_modified'])
    if task.docstatus or task.status not in ('Assigned','In Progress') or doc.status not in ('Draft','Returned'):frappe.throw('已关闭或待签报告不能覆盖，请走修订。')
    if action=='assessment_delegate':
        if frappe.session.user not in (task.assigned_by,task.assigned_to) and not S.manager():S.deny()
        content=json.loads(doc.content_json);parties=S.rule(rows,data['responsibilities'],'题项职责',500,False);seen=set()
        for row in parties:
            idx=row['idx']
            if type(idx) is not int or not 1<=idx<=len(task.responses) or idx in seen:frappe.throw('题项职责有重复或无效序号。')
            seen.add(idx);S.staff(row['user'],task.patient,encounter(task),task.company)
            if row['role'] not in ('Rehab Physician','Rehab Therapist','Rehab Nurse') or row['role'] not in S.V.live_roles(row['user']):S.deny()
            if content['answers'][idx-1]['state']!='Unanswered':frappe.throw('已录题项不可静默转交，须保留原录入人并重新派工。')
        content['responsibilities']=parties;S.edit(doc,data['expected_modified'],content,'Item Responsibilities Assigned')
        return dict(name=doc.name,status=doc.status),refs,extra
    current=json.loads(doc.content_json);content=dict(data['content'])
    if data.get('native_modified')!=str(task.modified):frappe.throw('原任务已被更新，请逐项比较后再同步。',frappe.TimestampMismatchError)
    if action=='assessment_merge':
        content=S.rule(merge_fields,data.get('base_content',{}),current,content,data['choices'])
        content['answers']=S.rule(merge_answers,data['base_answers'],current['answers'],content['answers'],data['choices'])
    allowed={'answers','conclusion','recommendations','problem','goal','review_on','observed_at','notes'}
    if set(content)-allowed:frappe.throw('评估草稿包含不可编辑字段。')
    merged={**current,**content};validated=S.rule(assessment_answers,snapshot_from_task(task),merged['answers']);merged['answers']=validated['answers']
    editable=set(detail(task.name)['editable_items'])
    for before,after in zip(current['answers'],merged['answers']):
        if {k:before.get(k) for k in ('idx','state','score','reason')}!=after and after['idx'] not in editable:S.deny('不能代录其他岗位负责的题项。')
        if after['idx'] in editable and {k:before.get(k) for k in ('idx','state','score','reason')}!=after:after.update(actor=frappe.session.user,recorded_at=str(now_datetime()))
        elif before.get('actor'):after.update(actor=before['actor'],recorded_at=before.get('recorded_at'))
    owner=A._capabilities(task)['can_edit']
    if not owner and any(merged.get(k)!=current.get(k) for k in ('conclusion','recommendations','problem','goal','review_on','observed_at','notes')):S.deny('题项协作者不能代替主评估人填写结论。')
    if action=='assessment_submit':
        if not owner:S.deny()
        check=preview('entry',dict(name=task.name,content=merged))
        if not check['ready']:frappe.throw('完整性复核未通过：'+'；'.join(p['message'] for p in check['problems']))
        S.V.validate_token(check['token'],data['token'])
        A.submit_assessment(task.name,validated['native'],merged['conclusion'],merged['recommendations'],str(task.modified),merged['observed_at'])
        merged['native_modified']=str(frappe.db.get_value(A.TASK,task.name,'modified'));merged['signers']=list({r.get('actor') for r in merged['answers'] if r.get('actor')}|{task.assigned_to})
        for user in merged['signers']:S.staff(user,task.patient,encounter(task),task.company)
        S.edit(doc,data['expected_modified'],merged,'Assessment Content Frozen');doc.status='Pending Signature';S.save(doc,'Required Signatures Created')
        return dict(name=doc.name,status=doc.status,task=task.name,message='评估内容已冻结，报告进入待签；正式签署与归档尚未完成。'),refs,extra
    if action not in ('assessment_save','assessment_merge'):frappe.throw('评估操作无效。')
    if owner:
        value=A.save_assessment(task.name,validated['native'],merged['conclusion'],merged['recommendations'],str(task.modified),merged.get('observed_at') or None)
        merged['native_modified']=str(value['task']['modified'])
    S.edit(doc,data['expected_modified'],merged,'Merged Draft' if action=='assessment_merge' else 'Draft Saved')
    return dict(name=doc.name,status=doc.status,modified=str(doc.modified),native_modified=merged['native_modified'],message='本人职责内的评估草稿已保存，尚未签署。'),refs,extra
