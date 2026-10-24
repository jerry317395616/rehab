"""Course milestones and observations. No clinical thresholds or treatment advice."""
import json
from rehab.assessment_rules import digest, integer, validate_note
from rehab.care_rules import finite_number

VITALS = {
    "temperature": ("体温", "℃"), "pulse": ("脉搏", "次/分"),
    "respiratory_rate": ("呼吸频率", "次/分"), "bp_systolic": ("收缩压", "mmHg"),
    "bp_diastolic": ("舒张压", "mmHg"), "spo2": ("血氧饱和度", "%"),
}
NODE_FIELDS = ("node_key", "node_label", "stage", "session_number", "assigned_to", "assigned_role",
               "required_vitals", "require_pain", "assessment_template")
ROLES = ("Rehab Physician", "Rehab Therapist", "Rehab Nurse")


def json_value(value,kind,label):
    if isinstance(value,str):
        try:value=json.loads(value)
        except (ValueError,TypeError):raise ValueError(label+"不是有效数据。") from None
    if not isinstance(value,kind):raise ValueError(label+"的数据类型无效。")
    return value


def required_vitals(value):
    value=json_value(value or [],list,"必填生命体征")
    if len(value)>len(VITALS) or any(not isinstance(k,str) or k not in VITALS for k in value) or len(set(value))!=len(value):
        raise ValueError("必填生命体征须为不重复的受支持项目。")
    return [key for key in VITALS if key in value]


def default_nodes(session_count,assignee="",role="Rehab Physician"):
    count=integer(session_count,"疗程次数")
    if not 1<=count<=10000:raise ValueError("疗程须包含 1 至 10000 次治疗。")
    rows=[{"node_label":"开始前评估","stage":"Initial","session_number":1}]
    if count>=3:rows.append({"node_label":"中途疗效评估","stage":"Interim","session_number":count//2+1})
    rows.append({"node_label":"结束后评估","stage":"Final","session_number":count})
    return [{**row,"assigned_to":assignee,"assigned_role":role,"required_vitals":[],"require_pain":1,"assessment_template":""} for row in rows]


def normalize_nodes(value,session_count):
    rows=json_value(value,list,"疗程节点");count=integer(session_count,"疗程次数")
    if not 1<=count<=10000 or not 2<=len(rows)<=20:raise ValueError("疗程须有 2 至 20 个节点及有效治疗次数。")
    result=[];seen=set()
    for row in rows:
        if not isinstance(row,dict) or set(row)-set(NODE_FIELDS):raise ValueError("疗程节点含未支持字段。")
        stage=row.get("stage");number=integer(row.get("session_number"),"节点治疗序号")
        if stage not in ("Initial","Interim","Final") or not 1<=number<=count:raise ValueError("节点阶段或治疗序号无效。")
        if (stage=="Initial" and number!=1) or (stage=="Final" and number!=count) or (stage=="Interim" and number<2):
            raise ValueError("开始节点须在首次治疗前，结束节点须在最后一次治疗后，中途节点须在第二次及以后治疗前。")
        anchor=("After" if stage=="Final" else "Before",number)
        if anchor in seen:raise ValueError("同一治疗位置不能重复配置评估节点。")
        seen.add(anchor)
        role=row.get("assigned_role")
        if role not in ROLES:raise ValueError("节点执行角色须为康复医生、治疗师或护士。")
        pain=row.get("require_pain",0)
        if type(pain) not in (int,bool) or pain not in (0,1):raise ValueError("疼痛必填设置无效。")
        result.append({"node_label":validate_note(row.get("node_label") or "","节点名称",required=True,maximum=120),
            "stage":stage,"session_number":number,"assigned_to":validate_note(row.get("assigned_to") or "","节点执行人",required=True,maximum=140),
            "assigned_role":role,"required_vitals":required_vitals(row.get("required_vitals")),"require_pain":int(pain),
            "assessment_template":validate_note(row.get("assessment_template") or "","必需评估量表",maximum=140)})
    if sum(r['stage']=="Initial" for r in result)!=1 or sum(r['stage']=="Final" for r in result)!=1:
        raise ValueError("须保留一个开始前节点和一个结束后节点。")
    result.sort(key=lambda r:(r['session_number'],r['stage']=="Final"))
    for i,row in enumerate(result,1):row['node_key']=f"m{i:03d}"
    return result


def node_definition(node):
    value={key:node.get(key) for key in NODE_FIELDS}
    value['required_vitals']=required_vitals(value['required_vitals'])
    value['require_pain']=int(value.get('require_pain') or 0)
    value['assessment_template']=value.get('assessment_template') or ""
    return value


def normalize_observations(value,node,complete=False):
    value=json_value(value,dict,"节点评估数据")
    if set(value)-{'vitals','pain'}:raise ValueError("节点评估含未支持字段。")
    vitals=value.get('vitals') or {}
    if not isinstance(vitals,dict) or set(vitals)-set(VITALS):raise ValueError("生命体征项目无效。")
    required=set(required_vitals(node.get('required_vitals')));values={}
    for key,(label,unit) in VITALS.items():
        item=vitals.get(key)
        if item is None or item=="":
            if complete and key in required:raise ValueError("请填写节点要求的"+label+"。")
            values[key]=None;continue
        number=finite_number(item,label)
        if (key!='temperature' and number<0) or (key=='spo2' and number>100):raise ValueError(label+"的测量值无效。")
        values[key]=str(number)
    pain=value.get('pain')
    if pain is None or pain=={}:
        if complete and node.get('require_pain'):raise ValueError("请完成节点疼痛评估，不能用空值代表无痛。")
        pain=None
    else:
        if not isinstance(pain,dict) or set(pain)-{'method','score','description','location'}:raise ValueError("疼痛评估数据无效。")
        method=pain.get('method')
        if method not in ('NRS','Other','Unable'):raise ValueError("请选择 NRS、其他院内方法或无法评估。")
        score=pain.get('score')
        if method=='NRS':
            if score is None or score=="":
                if complete:raise ValueError("NRS 评分须明确填写，零分不会自动代填。")
                score=None
            else:
                score=integer(score,"NRS 评分")
                if not 0<=score<=10:raise ValueError("NRS 评分须为 0 至 10 的整数。")
        elif score not in (None,""):raise ValueError("其他方法及无法评估不能填写 NRS 分数。")
        else:score=None
        pain={'method':method,'score':score,
            'description':validate_note(pain.get('description') or "","其他方法及结果或无法评估原因",required=complete and method in ('Other','Unable'),maximum=2000),
            'location':validate_note(pain.get('location') or "","疼痛部位或范围",maximum=200)}
    return {'vitals':values,'pain':pain}


def evaluation_digest(doc):
    keys=('care_course','node_key','patient','company','recorded_by','observed_at','node_snapshot','observations_json',
          'assessment_task','assessment_snapshot','clinical_summary','adverse_event','adverse_notes','submitted_at')
    value={k:doc.get(k) for k in keys}
    for key in ('observed_at','submitted_at'):value[key]=str(value[key] or "")
    return digest(value)
