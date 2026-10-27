"""Contracts for discipline operations; evidence records never imply service acceptance."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
import json
from rehab.patient_portal_rules import canonical,digest,text,page

PROJECT='Rehab Discipline Project'
WORK='Rehab Discipline Work'
REVISION='Rehab Discipline Revision'
ASSET='Rehab Discipline Asset'
EVENT='Rehab Discipline Event'
DOCTYPES=(PROJECT,WORK,REVISION,ASSET,EVENT)
KINDS={'Survey':'筹备调研','Brand':'品牌 VI','Content':'宣传文案','Conference':'学术会议','Video':'视频制作','Education':'健康宣教','OnlineSupport':'线上会议支持','Review':'学科复盘','LiveService':'直播服务记录','CaseEvidence':'运营案例'}
TEAM_ROLES={'Coordinator':'统筹','Editor':'执行','Reviewer':'审核','Viewer':'查阅'}
OPERATION=ContextVar('rehab_discipline_operation',default=None)

@contextmanager
def operation(action):
    token=OPERATION.set(action)
    try:yield
    finally:OPERATION.reset(token)

def obj(value,keys,label):
    if isinstance(value,str):
        if len(value.encode())>256*1024:raise ValueError(label+'超过在线录入范围。')
        value=json.loads(value)
    if not isinstance(value,dict) or set(value)!=set(keys):raise ValueError(label+'字段无效。')
    return value

def day(value,label):
    value=text(value,label,10)
    if date.fromisoformat(value).isoformat()!=value:raise ValueError(label+'无效。')
    return value

def project(value):
    v=obj(value,('title','company','starts_on','ends_on','objective','team','native_project'),'运营项目')
    result={k:text(v[k],k,200 if k=='title' else 140) for k in ('title','company')}
    result.update(starts_on=day(v['starts_on'],'开始日期'),ends_on=day(v['ends_on'],'结束日期'),objective=text(v['objective'],'项目目标',6000),native_project=text(v['native_project'],'ERPNext 项目',140,True))
    if result['ends_on']<result['starts_on']:raise ValueError('项目结束日期不能早于开始日期。')
    if (date.fromisoformat(result['ends_on'])-date.fromisoformat(result['starts_on'])).days>1096:raise ValueError('单个运营项目最多覆盖三年，请分期管理。')
    if not isinstance(v['team'],list) or not 1<=len(v['team'])<=100:raise ValueError('团队应包含1至100名成员。')
    team=[]
    for m in v['team']:
        m=obj(m,('user','role','responsibility'),'成员');role=m['role']
        if role not in TEAM_ROLES:raise ValueError('成员职责角色无效。')
        team.append(dict(user=text(m['user'],'成员账号'),role=role,responsibility=text(m['responsibility'],'职责说明',1000,True)))
    if len({m['user'] for m in team})!=len(team) or not any(m['role']=='Coordinator' for m in team):raise ValueError('成员不能重复，且至少需一名统筹。')
    result['team']=sorted(team,key=lambda m:m['user'])
    return result

def work(value):
    v=obj(value,('title','kind','assigned_to','due_on','brief','native_task'),'运营任务')
    if v['kind'] not in KINDS:raise ValueError('运营任务类型无效。')
    return dict(title=text(v['title'],'任务名称',200),kind=v['kind'],assigned_to=text(v['assigned_to'],'执行人'),due_on=day(v['due_on'],'截止日期'),brief=text(v['brief'],'任务要求',6000),native_task=text(v['native_task'],'ERPNext 任务',140,True))

def revision(value):
    v=obj(value,('summary','body','assets','references','rights_basis','rights_note','no_patient_information','performed_on','participant_count'),'成果版本')
    if v['rights_basis'] not in ('Original','Permission'):raise ValueError('须明确原创或授权使用。')
    if v['no_patient_information'] is not True:raise ValueError('运营材料须先去除可识别患者信息，并明确核对。')
    if type(v['participant_count']) is not int or not 0<=v['participant_count']<=1000000:raise ValueError('参与人数无效。')
    if not isinstance(v['assets'],list) or len(v['assets'])>30:raise ValueError('每个成果版本最多引用30份素材。')
    assets=sorted(text(x,'素材编号') for x in v['assets'])
    if len(set(assets))!=len(assets):raise ValueError('素材编号不能重复。')
    if not isinstance(v['references'],list) or len(v['references'])>20:raise ValueError('每个成果最多关联20条原始依据。')
    refs=[]
    for r in v['references']:
        r=obj(r,('doctype','name'),'原始依据')
        if r['doctype'] not in ('Project','Task','Rehab Knowledge Article'):raise ValueError('原始依据类型无效。')
        refs.append(dict(doctype=r['doctype'],name=text(r['name'],'原始依据编号')))
    if len({(r['doctype'],r['name']) for r in refs})!=len(refs):raise ValueError('原始依据不能重复。')
    return dict(summary=text(v['summary'],'成果摘要',2000),body=text(v['body'],'成果正文',60000),assets=assets,references=sorted(refs,key=lambda r:(r['doctype'],r['name'])),rights_basis=v['rights_basis'],rights_note=text(v['rights_note'],'权属或授权依据',3000),no_patient_information=True,performed_on=day(v['performed_on'],'实际服务日期') if v['performed_on'] else '',participant_count=v['participant_count'])

def review_ready(kind,value,asset_kinds,education_current):
    if kind in ('Brand','Video','CaseEvidence') and not value['assets']:raise ValueError('品牌、视频或案例成果须附实际素材。')
    if kind=='Video' and 'Video' not in asset_kinds:raise ValueError('视频成果须附可播放的视频。')
    if kind=='Education' and not education_current:raise ValueError('宣教运营须关联当前有效且经过临床审核的宣教知识版本。')
    if kind in ('Conference','OnlineSupport','LiveService') and (not value['performed_on'] or not value['assets']):raise ValueError('会议或直播服务记录须填写实际日期并附交付材料。')
    if kind=='LiveService' and 'Video' not in asset_kinds:raise ValueError('直播服务记录须附实际课程录像，审核记录不自动证明年度服务验收。')

def transition(old,action):
    states={'submit':('Draft','In Review'),'return':('In Review','Returned'),'approve':('In Review','Approved'),'withdraw':('Approved','Withdrawn')}
    if action not in states or old!=states[action][0]:raise ValueError('成果状态已变化，请刷新。')
    return states[action][1]
