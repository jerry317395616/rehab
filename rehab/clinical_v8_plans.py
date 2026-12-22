"""Patient goals, reviewed plan versions and separately signed summaries."""
import json
import frappe
from frappe.utils import getdate,get_datetime,now_datetime,nowdate
from rehab import clinical_v8_store as S
from rehab.clinical_v8_rules import rows,text,interval
from rehab.protocol_api import version
from rehab.assessment_rules import digest
from rehab.project_availability import require_active


def queue(filters,page):
    from rehab.clinical_v8_api import records
    kinds=[filters['kind']] if filters.get('kind') in ('Goal','Plan','Summary','PlanTemplate','PathTemplate') else ['Goal','Plan','Summary']
    return records(kinds,filters,page)


def detail(name):
    doc=S.read(name);value=S.public(doc)
    if doc.kind not in ('Goal','Plan','Summary','PlanTemplate','PathTemplate'):frappe.throw('非目标、方案或模板记录。')
    value['can_edit']=bool(S.can_write() and doc.author==frappe.session.user and doc.status in ('Draft','Returned'))
    value['can_review']=bool(S.clinical() and doc.reviewer==frappe.session.user and doc.author!=frappe.session.user and doc.status=='Pending Review')
    if doc.patient:
        value['facts']=facts(doc.patient,doc.encounter_key,doc.patient_episode)
        if doc.kind=='Goal':
            value['evaluations']=frappe.get_all(S.EVENT,filters={'record':doc.name,'action':'Goal Evaluated'},fields=['actor','creation','note','snapshot_json'],order_by='creation desc',limit_page_length=100)
    return S.plain(value)


def facts(patient,encounter,episode):
    S.context(patient,encounter,episode)
    value=S.V.archive(patient,encounter,episode or None)
    orders=value.get('orders',{});tasks=value.get('tasks',{})
    # The existing archive owns field projection and source/episode membership.
    return dict(workspace=value,notice='评估、执行和费用分别取原始业务记录；方案批准不等于医嘱确认或资源已占用。')


def baseline(reference,patient,encounter):
    if not reference:frappe.throw('请明确关联原始基线报告。')
    return S.evidence(dict(doctype='Rehab Assessment Task',name=reference),patient,encounter)


def normalize_goal(value,patient,encounter,episode,complete=False):
    value=dict(value)
    if set(value)-{'title','goal_type','parent','description','baseline','method','due_on','responsible','baseline_observation','target','initial_problem','metric'}:frappe.throw('目标包含不可编辑字段。')
    value['title']=S.rule(text,value.get('title',''),'目标名称',True,160)
    if value.get('goal_type') not in ('Short Term','Long Term'):frappe.throw('请选择短期或长期目标。')
    for key,label in [('description','目标描述'),('method','评价方式'),('baseline_observation','基线表现'),('target','经临床确认的目标表现')]:value[key]=S.rule(text,value.get(key,''),label,complete,4000)
    if "metric" in value:
        from rehab.goal_metrics import metric
        value["metric"]=S.rule(metric,value["metric"])
    if value.get('baseline'):value['baseline_evidence']=baseline(value['baseline'],patient,encounter)
    elif complete:frappe.throw('请关联本次就诊的基线报告。')
    if "initial_problem" in value:
        from rehab.initial_assessment import goal_source
        value["initial_problem"]=goal_source(patient,encounter,value["initial_problem"],value.get("baseline"))
    if value.get('responsible'):S.staff(value['responsible'],patient,encounter)
    elif complete:frappe.throw('请明确目标责任人。')
    if value.get('due_on'):
        day=getdate(value['due_on'])
        if episode:
            e,_,_=S.E.read_episode(episode)
            if e.starts_on and day<getdate(e.starts_on) or e.ends_on and day>getdate(e.ends_on):frappe.throw('目标期限须在明确疗程范围；院后目标请建立相应院后计划。')
    elif complete:frappe.throw('请明确目标期限。')
    if value.get('parent'):
        parent=S.read(value['parent'],kind='Goal')
        if (parent.patient,parent.encounter_key,parent.patient_episode)!=(patient,encounter,episode or None):S.deny('上级目标不属于本疗程。')
        if parent.status=='Superseded' or (value.get("due_on") and getdate(value["due_on"])>getdate(json.loads(parent.content_json)["due_on"])):frappe.throw("上级目标已被替代，或短期目标期限超出长期目标。")
        if json.loads(parent.content_json)['goal_type']!='Long Term' or value['goal_type']!='Short Term':frappe.throw('短期目标只可关联本疗程的长期上级目标。')
    return value


def normalize_plan(value,patient='',encounter='',episode='',complete=False):
    value=dict(value)
    allowed={'title','starts_on','ends_on','review_on','physician','goals','items','source_template','source_template_digest','reason','clinical_note','admission_conditions','stages','special_arrangement','evaluations','summary','signers','snapshot'}
    if set(value)-allowed:frappe.throw('方案或模板包含不可编辑字段。')
    value['title']=S.rule(text,value.get('title',''),'方案名称',True,160)
    if 'clinical_note' in value:
        value['clinical_note']=S.rule(text,value.get('clinical_note',''),'方案说明',False,10000)
    items=S.rule(rows,value.get('items',[]),'治疗项目',50,complete)
    catalog = None
    if patient and any("schedule" in row for row in items):
        from rehab.plan_presets import _catalog
        catalog = _catalog(S.context(patient,encounter,episode))
    for row in items:
        if set(row)-{'therapy_type','frequency','sessions','starts_on','ends_on','responsible_role','team','resource','review_on','reuse_order','purpose','goal_ids','schedule'}:frappe.throw('治疗项目配置字段无效。')
        if "schedule" in row:
            from rehab.plan_schedule import check_line
            limits = None
            if catalog is not None:
                from rehab.treatment_execution_role import project_role
                project = catalog.get(row.get('therapy_type')) if isinstance(row.get('therapy_type'),str) else None
                if not project or not project.get('duration_defaults'):
                    frappe.throw("项目不可用或时长设置不完整，请核对治疗项目。")
                limits = project['duration_defaults']
                if row.get("responsible_role") != project_role(row["therapy_type"]):
                    frappe.throw("计划执行岗位与项目设置不一致，请刷新项目后重选。")
            row['frequency']=S.rule(check_line,row,limits)
        if row.get('therapy_type'):
            if not S._visible_link('Therapy Type',row['therapy_type']):S.deny()
        elif complete:frappe.throw('请逐项选择治疗项目。')
        if complete:
            for key,label in [('frequency','频次'),('resource','资源与资质要求'),('purpose','临床目的')]:S.rule(text,row.get(key,''),label,True,2000)
            if row.get('responsible_role') not in ('Rehab Physician','Rehab Therapist','Rehab Nurse'):frappe.throw('请逐项目明确实际执行岗位。')
            if type(row.get('sessions')) is not int or not 1<=row['sessions']<=10000:frappe.throw('计划次数须为1至10000的整数。')
        if row.get('team'):
            if patient:
                native=S.context(patient,encounter,episode);S.V.team_metadata(row['team'],native.company)
            elif not S._visible_link('Rehab Therapy Team',row['team']):S.deny()
        elif complete:frappe.throw('请逐项目选择责任团队。')
        if row.get('reuse_order') and patient:
            order=S.evidence(dict(doctype='Rehab Order',name=row['reuse_order']),patient,encounter,complete=False)
            actual=frappe.get_doc('Rehab Order',order['name'])
            if actual.therapy_type!=row['therapy_type'] or actual.status not in ('Pending Review','Awaiting Signature','Authorized'):frappe.throw('复用医嘱须项目一致且为本次未关闭版本。')
    from rehab.plan_link_rules import line_goals
    S.rule(line_goals,value.get('goals') or [],items)
    require_active([row.get('therapy_type') for row in items])
    if value.get('starts_on') and value.get('ends_on'):
        start,end=getdate(value['starts_on']),getdate(value['ends_on'])
        if start>end:frappe.throw('方案开始日期不得晚于结束日期。')
        for key in ('review_on',):
            if value.get(key) and not start<=getdate(value[key])<=end:frappe.throw('复评节点须在方案周期内。')
        for row in items:
            if complete and (not row.get('starts_on') or not row.get('ends_on')):frappe.throw('请逐项明确治疗周期。')
            if row.get('starts_on') and row.get('ends_on') and not start<=getdate(row['starts_on'])<=getdate(row['ends_on'])<=end:frappe.throw('项目周期须在方案有效范围内。')
            if row.get('review_on') and not start<=getdate(row['review_on'])<=end:frappe.throw('项目复评节点超出方案。')
    elif complete:frappe.throw('请完整填写方案起止日期。')
    if patient:
        if value.get('physician'):S.staff(value['physician'],patient,encounter,professional=True)
        elif complete:frappe.throw('请指定负责医师。')
        for name in value.get('goals',[]):
            goal=S.read(name,kind='Goal')
            if (goal.patient,goal.encounter_key,goal.patient_episode)!=(patient,encounter,episode or None):S.deny('目标不属于本次疗程。')
            if complete and goal.status=='Superseded':frappe.throw('目标已有后继版本，请核对当前目标后再提交方案。')
            if complete:baseline(json.loads(goal.content_json).get('baseline'),patient,encounter)
    return value


def _check_predecessor(doc):
    if not doc.previous_record:
        return
    prior = S.read(doc.previous_record, lock=True, kind="Plan")
    if (prior.company, prior.patient, prior.encounter_key, prior.patient_episode) != (
        doc.company, doc.patient, doc.encounter_key, doc.patient_episode
    ):
        S.deny()
    if prior.status != "Effective":
        frappe.throw("原方案当前未生效，请先核对原方案状态。")


def validate_saved_plan(doc, patient, encounter, episode):
    value=json.loads(doc.content_json)
    value.pop('medical_template_snapshot',None)
    value.pop("preset_origin",None)
    normalize_plan(value,patient,encounter,episode,True)


def preview(action,data):
    if action=='impact':
        doc=S.read(data['name']);value=json.loads(doc.content_json)
        tasks=[]
        if doc.patient:
            S.V.guard('02')
            tasks=S.plain(S.V.record_rows(doc.patient,doc.encounter_key,'treatments',doc.patient_episode or None))
        return dict(original=S.public(doc),proposed=data.get('content'),tasks=tasks,
            notice='调整仅生成新版本与待处理清单，已执行记录、原医嘱及原排程不被重写。',token=digest([doc.name,str(doc.modified),data.get('content'),tasks]))
    if action=='templates':
        from rehab.clinical_v8_api import records
        return records(['PlanTemplate','PathTemplate'],dict(company=data.get('company',''),status='Published',selectable=True),1)
    if action=='facts':return facts(data['patient'],data['encounter'],data.get('episode',''))
    if action=='validate':
        return dict(content=normalize_plan(data['content'],data.get('patient',''),data.get('encounter',''),data.get('episode',''),True))
    frappe.throw('方案预览操作无效。')


def command(action,data,request):
    if action=='plan_packet_review':
        from rehab.plan_review_inbox import decide
        return decide(data)
    if action.startswith('template_'):
        if not S.clinical():S.deny('模板维护须具备实际临床职责。')
        if action=='template_save':
            kind=data['kind']
            if kind not in ('PlanTemplate','PathTemplate'):frappe.throw('模板类别无效。')
            value=normalize_plan(data['content'],complete=False)
            if data.get('name'):
                doc=S.read(data['name'],True,kind)
                if doc.author!=frappe.session.user:S.deny()
                S.edit(doc,data['expected_modified'],value)
            else:doc=S.create(kind,value['title'],value,data['company'],previous=data.get('previous'))
        else:
            doc=S.read(data['name'],True)
            if doc.kind not in ('PlanTemplate','PathTemplate'):S.deny()
            if action=='template_submit':
                normalize_plan(json.loads(doc.content_json),complete=True)
                for row in json.loads(doc.content_json)['items']:S.V.team_metadata(row['team'],doc.company)
                if doc.kind=='PathTemplate':
                    value=json.loads(doc.content_json)
                    S.rule(rows,value.get('admission_conditions'),'路径准入条件',30)
                    S.rule(rows,value.get('stages'),'路径阶段',30)
                    for r in value['admission_conditions']:S.rule(text,r.get('condition',''),'准入条件',True,1000)
                    for r in value['stages']:
                        S.rule(text,r.get('title',''),'阶段名称',True,160);S.rule(rows,r.get('tasks'),'阶段任务',30)
                S.submit(doc,data['expected_modified'],data['reviewer'],data.get('note',''))
            elif action=='template_review':S.review(doc,data['expected_modified'],data['decision'],data['note'])
            elif action=='template_suspend':
                version(doc,data['expected_modified'])
                if doc.status!='Published':frappe.throw('仅已发布模板可停用。')
                doc.status='Suspended';S.save(doc,'Template Suspended',S.rule(text,data['note'],'停用原因'))
            else:frappe.throw('模板操作无效。')
        return dict(name=doc.name,status=doc.status),S.refs_for(doc),{}
    patient=data.get('patient','');encounter=data.get('encounter','');episode=data.get('episode','')
    if data.get('name'):
        doc=S.read(data['name'],True);patient,encounter,episode=doc.patient,doc.encounter_key,doc.patient_episode or ''
    else:doc=None
    visit=S.context(patient,encounter,episode,active=action in ('goal_save','plan_save','plan_copy'))
    if action in ('goal_save','plan_save','plan_copy'):
        if not S.doctor():S.deny('目标与方案须由实际康复医师制定。')
        if not episode:frappe.throw('请先明确本次康复疗程。')
        kind='Goal' if action=='goal_save' else 'Plan'
        if action=='plan_copy':
            template=S.read(data['template'])
            if template.kind!='PlanTemplate' or template.status!='Published' or template.company!=visit.company:frappe.throw('只能引用本机构已发布的适用方案模板。')
            value=dict(json.loads(template.content_json),source_template=template.name,source_template_digest=template.content_digest)
        else:value=data['content']
        value=dict(value)
        frozen=None
        origin=None
        if kind=='Plan':
            previous_value=json.loads(doc.content_json) if doc else {}
            if data.get('medical_template'):
                if doc:
                    frappe.throw('已生成方案保留创建时的模板，请新建方案版本以改用其他模板。')
                from rehab.medical_templates import snapshot
                frozen=snapshot(data['medical_template'],visit.company,visit.medical_department,
                                patient,encounter,episode,kind='Plan')
                value['clinical_note']=value.get('clinical_note') or frozen['rendered']
            elif doc:
                frozen=previous_value.get('medical_template_snapshot')
            elif data.get('previous'):
                prior=S.read(data['previous'],kind='Plan')
                if (prior.company,prior.patient,prior.encounter_key,prior.patient_episode)!=(visit.company,patient,encounter,episode):
                    S.deny('原方案不属于当前患者与疗程。')
                frozen=json.loads(prior.content_json).get('medical_template_snapshot')
            if data.get("preset"):
                if doc or data.get("previous") or action != "plan_save" or data.get("medical_template"):
                    frappe.throw("仅新建方案可以选择项目模板，后续调整保留原始来源。")
                from rehab.plan_presets import resolve
                origin=resolve(visit,data["preset"])
            elif doc:
                origin=previous_value.get("preset_origin")
            elif data.get("previous") and not data.get("medical_template"):
                origin=json.loads(prior.content_json).get("preset_origin")
            if previous_value.get('source_template'):
                value['source_template']=previous_value['source_template'];value['source_template_digest']=previous_value['source_template_digest']
            if value.get('source_template'):
                template=S.read(value['source_template'],kind='PlanTemplate')
                if template.company!=visit.company or template.content_digest!=value.get('source_template_digest') or (not doc and template.status!='Published'):frappe.throw('来源模板未发布、机构不匹配或版本不一致。')
        value=normalize_goal(value,patient,encounter,episode,True) if kind=='Goal' else normalize_plan(value,patient,encounter,episode,False)
        if frozen:
            value['medical_template_snapshot']=frozen
        if origin:
            value["preset_origin"]=origin
        if doc:
            if doc.kind!=kind or doc.author!=frappe.session.user:S.deny()
            if kind=='Goal':
                old=json.loads(doc.content_json)
                if old.get('evaluation'):
                    changed=any(value.get(k)!=old.get(k) for k in value if k!='baseline_evidence')
                    if changed:
                        previous_goal=doc
                        doc=S.create('Goal',value['title'],value,visit.company,patient,encounter,episode,previous=previous_goal.name,responsible=value.get('responsible',''))
                        previous_goal.status='Superseded';S.save(previous_goal,'Goal Revised After Evaluation',doc.name)
                        return dict(name=doc.name,status=doc.status,modified=str(doc.modified)),S.refs_for(doc),dict(patient=patient,encounter=encounter)
                    value['evaluation']=old['evaluation']
            # Derived evidence is recomputed from original reports, never accepted from a client.
            S.edit(doc,data['expected_modified'],value)
        else:doc=S.create(kind,value['title'],value,visit.company,patient,encounter,episode,previous=data.get('previous'),responsible=value.get('responsible') or value.get('physician',''))
    elif action=='plan_submit':
        if doc.kind!='Plan':S.deny()
        _check_predecessor(doc)
        validate_saved_plan(doc,patient,encounter,episode)
        if doc.previous_record:
            check=preview('impact',dict(name=doc.previous_record,content=json.loads(doc.content_json)));S.V.validate_token(check['token'],data['token'])
        from rehab import plan_review_inbox
        if data['reviewer'].startswith(plan_review_inbox.PREFIX):
            plan_review_inbox.submit(doc,data)
        else:
            S.submit(doc,data['expected_modified'],data['reviewer'],data.get('note',''))
    elif action=='plan_review':
        if doc.kind!='Plan':S.deny()
        if data['decision']=='approve':
            _check_predecessor(doc)
            validate_saved_plan(doc,patient,encounter,episode)
        S.review(doc,data['expected_modified'],data['decision'],data['note'])
    elif action=='goal_evaluate':
        if not S.doctor() or doc.kind!='Goal':S.deny()
        version(doc,data['expected_modified']);value=dict(data['evaluation'])
        if value.get('outcome') not in ('Achieved','Partially Achieved','Not Achieved'):frappe.throw('请选择实际目标评价。')
        S.rule(text,value.get('observation',''),'实际评价发现')
        if value['outcome']!='Achieved':S.rule(text,value.get('reason',''),'未达成原因')
        S.rule(text,value.get('recommendations',''),'后续建议')
        S.rule(text,value.get('observed_at',''),'实际评价时间')
        if get_datetime(value['observed_at'])>now_datetime():frappe.throw('评价时间不能晚于当前医院时间。')
        value['evidence']=S.evidence(value['evidence'],patient,encounter)
        from rehab.goal_metrics import progress
        content=json.loads(doc.content_json)
        S.rule(progress,content.get("metric"),value.get("actual"))
        if content.get("metric"):
            previous_at=(content.get("evaluation") or {}).get("observed_at")
            if previous_at and get_datetime(value["observed_at"])<get_datetime(previous_at):
                frappe.throw("本次实测时间早于已有评价，请核对评价时间。")
            from rehab import assessment_api, assessment_progress
            evidence=value["evidence"]
            if evidence["doctype"]!=assessment_api.TASK:
                frappe.throw("量化目标需要已完成的中期或终期评估。")
            task=assessment_api._read_task(evidence["name"])
            if task.stage not in ("Interim","Final") or assessment_progress._course(task) not in ("",doc.patient_episode):
                frappe.throw("评估阶段或疗程不匹配，请选择当前疗程的复评依据。")
            if task.assessed_at and get_datetime(value["observed_at"])<get_datetime(task.assessed_at):
                frappe.throw("目标评价不能早于评估时间。")
        content['evaluation']=dict(value,actor=frappe.session.user)
        S.edit(doc,data['expected_modified'],content,'Goal Evaluated')
    elif action=='summary_save':
        if not S.doctor():S.deny()
        value=dict(data['content'])
        for key,label in [('title','小结名称'),('functional_change','功能变化'),('goal_evaluation','目标完成情况'),('unfinished','未完成与后续安排')]:S.rule(text,value.get(key,''),label)
        value['evidence']=[S.evidence(ref,patient,encounter) for ref in S.rule(rows,value.get('evidence'),'评估与执行证据',50)]
        value['signers']=[frappe.session.user]
        if doc:
            if doc.kind!='Summary' or doc.author!=frappe.session.user:S.deny()
            S.edit(doc,data['expected_modified'],value)
        else:doc=S.create('Summary',value['title'],value,visit.company,patient,encounter,episode,responsible=frappe.session.user)
    elif action=='summary_submit':
        if not doc or doc.kind!='Summary' or doc.author!=frappe.session.user:S.deny()
        version(doc,data['expected_modified'])
        if doc.status not in ('Draft','Returned'):frappe.throw('小结已提交。')
        doc.status='Pending Signature';S.save(doc,'Summary Sent To Personal Signature','康复小结独立签署；疗程结束与费用仍须各自核对。')
    else:frappe.throw('目标与方案操作无效。')
    return dict(name=doc.name,status=doc.status,modified=str(doc.modified)),S.refs_for(doc),dict(patient=patient,encounter=encounter)
