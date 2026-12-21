"""MDT opinions are confirmed by their authors; tasks complete only on source facts."""
import json
from datetime import timedelta
import frappe
from frappe.utils import get_datetime,now_datetime
from rehab import clinical_v8_store as S
from rehab.assessment_rules import digest
from rehab.clinical_v8_rules import rows,text,interval
from rehab.protocol_api import version


def queue(filters,page):
    from rehab.clinical_v8_api import records
    view=filters.get('view','meetings')
    if view=='actions':return records(['MDTAction'],filters,page)
    if view=='archive':filters=dict(filters,status='Completed')
    return records(['MDT'],filters,page)


def opinions(doc):
    values=[]
    for name in frappe.get_all(S.RECORD,filters={'kind':'MDTOpinion','source_name':doc.name},pluck='name',order_by='creation desc',limit_page_length=501):values.append(S.public(S.read(name)))
    if len(values)>500:frappe.throw('本次会议意见版本过多，请按会议审计核对。')
    return values


def detail(name):
    doc=S.read(name);value=S.public(doc)
    if doc.kind=='MDTAction':
        content=value['content'];value['source_status']=S.V.quietly(lambda:S.evidence(content['reference'],doc.patient,doc.encounter_key,False)) if content.get('reference') else None
        value['can_accept_transfer']=content.get('transfer',{}).get('recipient')==frappe.session.user and content['transfer'].get('state')=='Offered'
        return value
    if doc.kind not in ('MDT','Summary','MDTOpinion'):frappe.throw('所选记录不属于多学科协作。')
    if doc.kind=='MDT':
        value['opinions']=opinions(doc)
        value['actions']=[detail(n) for n in frappe.get_all(S.RECORD,filters={'kind':'MDTAction','source_name':doc.name},pluck='name',order_by='creation,name',limit_page_length=100)]
        pack=[]
        for ref in value['content'].get('case_pack',[]):
            current=S.V.quietly(lambda:S.evidence(dict(doctype=ref['doctype'],name=ref['name']),doc.patient,doc.encounter_key,False))
            pack.append(dict(frozen=ref,current=current,changed=not current or current['digest']!=ref['digest'] or current.get('validity','Current')!=ref.get('validity','Current')))
        value['case_pack']=pack;value['can_host']=frappe.session.user==doc.responsible
        value['summaries']=[S.public(S.read(n)) for n in frappe.get_all(S.RECORD,filters={'kind':'Summary','source_doctype':S.RECORD,'source_name':doc.name},pluck='name',limit_page_length=100)]
    return S.plain(value)


def validate_meeting(value,patient,encounter,company):
    value=dict(value)
    if set(value)-{'title','starts_at','ends_at','location','host','participants','objectives','clinical_summary','case_pack','disagreements'}:frappe.throw('会议字段无效。')
    for k,label in [('title','会议主题'),('location','会议地点'),('objectives','讨论目标'),('clinical_summary','病例摘要')]:value[k]=S.rule(text,value.get(k,''),label)
    start,end=S.rule(interval,value.get('starts_at'),value.get('ends_at'))
    if end<now_datetime():frappe.throw('新预约会议结束时间已过，请按实际会议记录处理。')
    S.staff(value['host'],patient,encounter,company,True)
    users=set()
    for party in S.rule(rows,value.get('participants'),'实际参会范围',30):
        if set(party)-{'user','role','discipline','required','expires_at'}:frappe.throw('参会人员字段无效。')
        S.staff(party['user'],patient,encounter,company)
        if party['user'] in users:frappe.throw('同一会议参会人不能重复。')
        users.add(party['user'])
        if party['role'] not in {'Rehab Physician','Rehab Clinical Reviewer','Rehab Therapist','Rehab Nurse','Rehab Manager'} or party['role'] not in S.V.live_roles(party['user']):S.deny('参会岗位必须是本人当前实际临床岗位。')
        S.rule(text,party.get('discipline',''),'参会专业',True,100)
        if party.get('expires_at') and get_datetime(party['expires_at'])<end:frappe.throw('跨科资料授权期限须覆盖会议结束时间。')
    if value['host'] not in users:frappe.throw('主持人须明确列入实际参会人员。')
    refs=[]
    for ref in S.rule(rows,value.get('case_pack',[]),'会前资料',50,False):refs.append(S.evidence(ref,patient,encounter,False))
    value['case_pack']=refs
    return value


def preview(action,data):
    if action=='calendar':
        start,end=S.rule(interval,data['starts_at'],data['ends_at'])
        criteria={'kind':'MDT','status':['in',['Scheduled','In Progress']]}
        if data.get('company'):criteria['company']=S.V.ident(data['company'])
        names=frappe.get_all(S.RECORD,filters=criteria,pluck='name',limit_page_length=1001);values=[]
        if len(names)>1000:frappe.throw('请按机构限定会议查询。')
        for name in names:
            doc=S.V.quietly(lambda:S.read(name))
            if not doc:continue
            content=json.loads(doc.content_json)
            if get_datetime(content['starts_at'])<end and get_datetime(content['ends_at'])>start:values.append(dict(**S.public(doc),starts_at=content['starts_at'],ends_at=content['ends_at'],location=content['location']))
        return dict(rows=values)
    if action=='case_pack':return detail(data['name'])
    if action=='decision':
        doc=S.read(data['name'],kind='MDT');value=json.loads(doc.content_json);confirmed={v['author'] for v in opinions(doc) if v['status']=='Effective'}
        missing=[p['user'] for p in value['participants'] if p.get('required',True) and p['user'] not in confirmed]
        return dict(ready=not missing,missing=[dict(user=u,name=frappe.db.get_value('User',u,'full_name')) for u in missing],token=digest([doc.name,str(doc.modified),sorted(confirmed),data.get('decisions')]),notice='各专业由本人确认意见；主持人不能代签。会议决策不自动生成已确认医嘱。')
    frappe.throw('协作预览动作无效。')


def command(action,data,request):
    if data.get('name') and frappe.db.exists(S.RECORD,dict(name=data['name'],kind='MDT',source_doctype=S.RECORD)):
        S.deny('治疗方案会诊须由本人在方案会诊入口办理。')
    if action=='mdt_save':
        if not S.doctor():S.deny('病例会议须由实际康复医师创建。')
        if data.get('name'):
            doc=S.read(data['name'],True,'MDT');patient,encounter,episode=doc.patient,doc.encounter_key,doc.patient_episode
            if doc.author!=frappe.session.user or doc.status not in ('Draft','Scheduled'):S.deny()
        else:doc=None;patient,encounter,episode=data['patient'],data['encounter'],data['episode']
        visit=S.context(patient,encounter,episode,True)
        draft=data.get('save_as_draft') is True and (not doc or doc.status=='Draft')
        if draft:
            value=dict(data['content']);S.rule(text,value.get('title',''),'会议主题')
            for party in value.get('participants',[]):
                if party.get('user'):S.staff(party['user'],patient,encounter,visit.company)
            value['case_pack']=[S.evidence(ref,patient,encounter,False) for ref in value.get('case_pack',[])]
        else:value=validate_meeting(data['content'],patient,encounter,visit.company)
        if doc:
            if doc.status!='Draft' and doc.responsible!=value['host']:frappe.throw('已有会议的主持人变更须建立新的留痕预约，不能代改身份。')
            if doc.status=='Draft':doc.responsible=value.get('host') or None
            S.edit(doc,data['expected_modified'],value,'Meeting Reservation Updated')
            if not draft and doc.status=='Draft':doc.status='Scheduled';S.save(doc,'Meeting Scheduled')
        else:doc=S.create('MDT',value['title'],value,visit.company,patient,encounter,episode,responsible=value.get('host',''),status='Draft' if draft else 'Scheduled')
        notices=[S.notify(doc,p['user'],'收到病例讨论会议邀请，请按当前患者权限核对资料') for p in value['participants']] if not draft else []
        return dict(name=doc.name,status=doc.status,notifications=notices,message='会议已预约；站内邀请不扩大患者资料权限。'),S.refs_for(doc),dict(patient=patient,encounter=encounter)
    doc=S.read(data['name'],True);version(doc,data['expected_modified']);value=json.loads(doc.content_json)
    patient,encounter=doc.patient,doc.encounter_key;extra=dict(patient=patient,encounter=encounter)
    if action=='mdt_start':
        if doc.kind!='MDT' or doc.responsible!=frappe.session.user or doc.status!='Scheduled':S.deny()
        if get_datetime(value['starts_at'])>now_datetime() and not data.get('early_reason'):frappe.throw('提前开始请填写实际提前原因。')
        doc.status='In Progress';S.save(doc,'Meeting Started By Host',data.get('early_reason',''))
    elif action=='mdt_save_minutes':
        if doc.kind!='MDT' or doc.responsible!=frappe.session.user or doc.status!='In Progress':S.deny()
        value['host_conclusion']=S.rule(text,data.get('conclusion',''),'主持结论草稿',False)
        value['disagreements']=S.rule(text,data.get('disagreements',''),'待协调分歧',False)
        S.edit(doc,data['expected_modified'],value,'Host Minutes Draft Saved')
    elif action=='mdt_opinion':
        if doc.kind!='MDT' or doc.status!='In Progress':frappe.throw('仅进行中的会议可以提交专业意见。')
        party=next((p for p in value['participants'] if p['user']==frappe.session.user),None)
        if not party or party['role'] not in S.roles() or data.get('attended') is not True:S.deny('须由实际参会人确认本人出席及专业意见。')
        opinion=S.rule(text,data.get('opinion',''),'本人专业意见');disagreement=S.rule(text,data.get('disagreement',''),'待协调分歧',False)
        old=frappe.db.get_value(S.RECORD,{'kind':'MDTOpinion','source_name':doc.name,'author':frappe.session.user},'name',order_by='revision desc')
        current=S.create('MDTOpinion','本人专业意见',dict(opinion=opinion,disagreement=disagreement,discipline=party['discipline'],role=party['role'],attended=True,confirmed_at=str(now_datetime()),ca_verified=False),doc.company,patient,encounter,doc.patient_episode,S.RECORD,doc.name,previous=old,status='Effective')
        S.log(doc,'Participant Opinion Confirmed','本人意见版本 '+current.name)
        return dict(name=doc.name,status=doc.status,opinion=current.name,message='本人意见已确认，会议纪要的正式签署仍独立办理。'),S.refs_for(doc),extra
    elif action=='mdt_decide':
        if doc.kind!='MDT' or doc.responsible!=frappe.session.user or doc.status!='In Progress':S.deny()
        check=preview('decision',data);S.V.validate_token(check['token'],data['token'])
        if not check['ready']:frappe.throw('仍有必需参会人员未以本人身份确认意见。')
        decisions=S.rule(rows,data['decisions'],'决策与责任任务',30);content=dict(value,decisions=decisions,host_conclusion=S.rule(text,data.get('conclusion',''),'主持结论'),disagreements=S.rule(text,data.get('disagreements',''),'待协调分歧',False))
        sources=[]
        for row in decisions:
            for key,label in [('title','责任任务'),('required_evidence','完成证据要求')]:S.rule(text,row.get(key,''),label)
            S.staff(row['responsible'],patient,encounter,doc.company)
            if get_datetime(row['due_at'])<now_datetime():frappe.throw('会后任务期限不得早于实际派工时间。')
            task=S.create('MDTAction',row['title'],dict(meeting=doc.name,decision=row['title'],required_evidence=row['required_evidence'],due_at=row['due_at'],reference=None,transfer={}),doc.company,patient,encounter,doc.patient_episode,S.RECORD,doc.name,responsible=row['responsible'],status='Assigned')
            sources.append(task.name);S.notify(task,row['responsible'],'病例讨论有新的责任任务，请核对完成证据与期限')
        content.update(actions=sources,signers=[p['user'] for p in value['participants'] if p.get('required',True)])
        S.edit(doc,data['expected_modified'],content,'Meeting Decisions Frozen');doc.status='Pending Signature';S.save(doc,'Minutes Sent For Personal Signatures')
        return dict(name=doc.name,status=doc.status,actions=sources,message='责任任务已建立，会议纪要保持待签；实际临床处置仍走对应业务流程。'),S.refs_for(doc),extra
    elif action in ('mdt_remind','mdt_transfer','mdt_accept_transfer','mdt_link_evidence'):
        if doc.kind!='MDTAction' or doc.status not in ('Assigned','In Progress'):frappe.throw('所选责任任务已关闭。')
        parent=frappe.get_doc(S.RECORD,value['meeting'])
        if action!='mdt_accept_transfer' and frappe.session.user not in (doc.responsible,parent.responsible):S.deny()
        if action=='mdt_remind':
            recent=frappe.db.get_value(S.EVENT,{'record':doc.name,'action':'Reminder Sent'},'creation',order_by='creation desc')
            if recent and now_datetime()-get_datetime(recent)<timedelta(hours=4):frappe.throw('同一责任任务四小时内不重复催办。')
            reason=S.rule(text,data.get('reason',''),'催办说明');notice=S.notify(doc,doc.responsible,'责任任务有具体催办，请核对原业务')
            S.log(doc,'Reminder Sent',reason)
            return dict(name=doc.name,status=doc.status,notification=notice,message='已登记原任务的站内催办，未创建重复临床任务。'),S.refs_for(doc),extra
        if action=='mdt_transfer':
            recipient=S.staff(data['recipient'],patient,encounter,doc.company)
            if recipient==doc.responsible:frappe.throw('转交接收人须不同于当前责任人。')
            if value.get('transfer',{}).get('state')=='Offered':frappe.throw('已有待接收转交，请先办理原申请。')
            value['transfer']=dict(recipient=recipient,offered_by=frappe.session.user,original=doc.responsible,reason=S.rule(text,data.get('reason',''),'转交原因'),state='Offered',offered_at=str(now_datetime()))
            S.edit(doc,data['expected_modified'],value,'Responsibility Transfer Offered');S.notify(doc,recipient,'责任转交待本人接收；接收前仍由原责任人负责')
        elif action=='mdt_accept_transfer':
            transfer=value.get('transfer',{})
            if transfer.get('recipient')!=frappe.session.user or transfer.get('state')!='Offered':S.deny('仅本次指定接收人可以确认接收。')
            S.staff(frappe.session.user,patient,encounter,doc.company);transfer.update(state='Accepted',accepted_at=str(now_datetime()))
            doc.responsible=frappe.session.user;S.edit(doc,data['expected_modified'],value,'Responsibility Transfer Accepted')
        elif action=='mdt_link_evidence':
            if frappe.session.user!=doc.responsible:S.deny('仅实际责任人可核对本任务完成证据。')
            value['reference']=S.evidence(data['reference'],patient,encounter,True)
            value['completion_note']=S.rule(text,data.get('note',''),'完成事实说明');value['completed_by']=frappe.session.user;value['completed_at']=str(now_datetime())
            S.edit(doc,data['expected_modified'],value,'Actual Completion Evidence Linked');doc.status='Completed';S.save(doc,'Action Completed On Source Evidence')
    elif action=='mdt_summary':
        if doc.kind!='MDT' or doc.responsible!=frappe.session.user:S.deny('协作小结由本次会议主持医师办理。')
        content=dict(data['content'])
        for key,label in [('conclusion','协作结论'),('unfinished','未结事项'),('followup','后续安排')]:S.rule(text,content.get(key,''),label)
        content.update(meeting=doc.name,minutes_digest=doc.content_digest,signers=[frappe.session.user])
        if data.get('submit') and doc.status!='Completed':frappe.throw('会议纪要尚未完成正式签署归档，独立协作小结可先保存草稿。')
        if data.get('summary_name'):
            summary=S.read(data['summary_name'],True,'Summary')
            if summary.author!=frappe.session.user or summary.source_name!=doc.name or summary.source_doctype!=S.RECORD:S.deny()
            S.edit(summary,data['summary_modified'],content,'Independent MDT Summary Updated')
            if data.get('submit'):summary.status='Pending Signature';S.save(summary,'Independent MDT Summary Sent For Signature')
        else:summary=S.create('Summary','多学科协作小结',content,doc.company,patient,encounter,doc.patient_episode,S.RECORD,doc.name,responsible=frappe.session.user,status='Pending Signature' if data.get('submit') else 'Draft')
        return dict(name=summary.name,status=summary.status,message='独立协作小结已保存，会议纪要与原任务状态保持各自事实。'),S.refs_for(summary),extra
    else:frappe.throw('多学科协作办理动作无效。')
    return dict(name=doc.name,status=doc.status,modified=str(doc.modified)),S.refs_for(doc),extra
