"""Idempotent, labelled teaching data through the deployed application APIs."""
import argparse
import json
import secrets
from contextlib import contextmanager
from datetime import datetime, time, timedelta
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import frappe
from frappe.utils import getdate, now_datetime, nowdate

DATASET="REHAB_MENU_DATA_20261107_V1"
COMPANY="【演示】康复业务中心"
DEPARTMENT="【演示】康复医学科"
MARK="【演示】全菜单业务样例"
NOTE="【演示】所有人员、患者、病情、资质与业务记录均为虚构，仅用于软件教学和交互测试。"
NAMES=("林知远","陈书宁","王予安","李清禾","周亦辰","赵沐言","许望舒","吴景和","郑雨桐","孙明澈",
       "何星遥","宋安然","梁云舟","唐映雪","高知夏","谢听澜","冯晚晴","蔡时雨","程予宁","苏远山")


def stable(key):
    return str(uuid5(NAMESPACE_URL,DATASET+":"+key))


@contextmanager
def acting(user):
    previous=frappe.session.user
    frappe.set_user(user)
    try:yield
    finally:frappe.set_user(previous)


class Seed:
    def __init__(self,site):
        self.path=Path("/tmp")/(DATASET+"-"+site+".json")
        self.secret_path=Path("/tmp")/(DATASET+"-browser-"+site+".json")
        self.data=json.loads(self.path.read_text()) if self.path.exists() else dict(dataset=DATASET,site=site,objects={},stages=[])
        assert self.data["dataset"]==DATASET and self.data["site"]==site
        assert frappe.db.exists("Company",COMPANY) and frappe.db.exists("Medical Department",DEPARTMENT)

    def name(self,key):
        value=self.data["objects"].get(key)
        return value["name"] if value and frappe.db.exists(value["doctype"],value["name"]) else None

    def remember(self,key,doctype,name):
        self.data["objects"][key]=dict(doctype=doctype,name=name)
        return name

    def insert(self,key,doctype,**values):
        if self.name(key):return self.name(key)
        unique={
            "User":"email","Healthcare Practitioner":"user_id","Therapy Type":"therapy_type","Patient":"first_name",
            "Customer":"customer_name","Healthcare Service Unit":"healthcare_service_unit_name",
            "Healthcare Service Unit Type":"service_unit_type","Rehab Resource":"resource_name",
            "Patient Assessment Parameter":"assessment_parameter","Patient Assessment Template":"assessment_name",
            "Inpatient Record":"patient",
            "Asset Category":"asset_category_name","Location":"location_name","Item":"item_code",
            "Asset":"asset_name","Rehab Treatment Area":"area_name",
        }.get(doctype)
        if unique and values.get(unique):
            filters={unique:values[unique]}
            if values.get("company"):filters["company"]=values["company"]
            existing=frappe.db.get_value(doctype,filters,"name")
            if existing:return self.remember(key,doctype,existing)
        doc=frappe.get_doc(dict(doctype=doctype,**values)).insert(ignore_permissions=True)
        return self.remember(key,doctype,doc.name)

    def commit(self,stage):
        frappe.db.commit()
        if stage not in self.data["stages"]:self.data["stages"].append(stage)
        self.path.write_text(frappe.as_json(self.data,indent=2),encoding="utf-8")
        self.path.chmod(0o600)
        print("MENU_DATA_STAGE",stage,flush=True)

    def permit(self,key,user,doctype,name):
        if not frappe.db.exists("User Permission",dict(user=user,allow=doctype,for_value=name)):
            self.insert(key,"User Permission",user=user,allow=doctype,for_value=name,apply_to_all_doctypes=1)

    def staff(self):
        therapists=[f"rehab_demo_t{number}_20261025@example.invalid" for number in (1,2,3)]
        nurse="rehab_demo_nurse_20261025@example.invalid"
        assert all(frappe.db.get_value("User",account,"enabled") for account in [*therapists,nurse])
        for index in range(60):
            key=f"staff-{index}"
            label=f"【演示】{NAMES[index%len(NAMES)]}（教学{index+1:02}）"
            account=therapists[index%3] if index<50 else nurse
            self.remember(key,"User",account)
            self.permit(key+"-company",account,"Company",COMPANY)
            self.permit(key+"-department",account,"Medical Department",DEPARTMENT)
            self.insert(key+"-practitioner","Healthcare Practitioner",first_name=label,user_id=account if index<3 else None,
                        department=DEPARTMENT,status="Active")
        group=frappe.db.get_value("Item Group",{"is_group":0},"name")
        categories=("运动治疗","作业治疗","言语训练","吞咽训练","针灸","推拿","平衡训练","步态训练","认知训练","康复护理")
        for index in range(60):
            self.insert(f"therapy-{index}","Therapy Type",therapy_type=f"{MARK}{categories[index%10]} {index+1:02}",
                item_code=f"DEMO-MENU-{index+1:03}",item_name=f"{MARK}{categories[index%10]} {index+1:02}",
                item_group=group,description=NOTE,is_billable=0,default_duration=20)
        for index in range(12):
            self.insert(f"room-{index}","Rehab Resource",resource_name=f"{MARK}治疗室 {index+1:02}",display_label=f"演示室{index+1:02}",
                        resource_type="Room",company=COMPANY,department=DEPARTMENT,enabled=1,notes=NOTE)
        for index in range(60):
            from rehab.admin_team_api import save_team
            key=f"team-{index}"
            if not self.name(key):
                result=save_team(dict(team_name=f"{MARK}治疗组 {index+1:02}",company=COMPANY,department=DEPARTMENT,
                                     team_lead=self.name(f"staff-{index%50}")))
                self.remember(key,"Rehab Therapy Team",result["name"])
        self.commit("masters")

    def patients(self):
        customer_group=frappe.db.get_value("Customer Group",{"is_group":0},"name")
        territory=frappe.db.get_value("Territory",{"is_group":0},"name")
        provider=self.name("staff-0-practitioner")
        ward=self.insert("ward","Healthcare Service Unit",healthcare_service_unit_name=MARK+"病区",company=COMPANY,is_group=1)
        bed_type=self.insert("bed-type","Healthcare Service Unit Type",service_unit_type=MARK+"住院床位",inpatient_occupancy=1,is_billable=0)
        appointment_type=frappe.db.get_value("Appointment Type",{},"name")
        for index in range(60):
            key=f"patient-{index}"
            label=f"【演示】{NAMES[(index+7)%len(NAMES)]}（患者{index+1:02}）"
            customer=self.insert(key+"-customer","Customer",customer_name=label,customer_type="Individual",
                                 customer_group=customer_group,territory=territory)
            patient=self.insert(key,"Patient",first_name=label,sex="Female" if index%2 else "Male",
                                dob=f"{1950+index%40}-06-15",customer=customer,invite_user=0,patient_details=NOTE,medical_history=NOTE)
            therapist=self.name(f"staff-{index%3}")
            for account in (therapist,self.name(f"staff-{index}")):
                self.permit(key+"-"+account,account,"Patient",patient)
            for role in ("manager","doctor","reviewer","nurse"):
                account=f"rehab_demo_{role}_20261025@example.invalid"
                if frappe.db.exists("User",account):self.permit(key+"-"+role,account,"Patient",patient)
            if index%3==0:
                visit=self.insert(key+"-visit","Patient Encounter",patient=patient,company=COMPANY,practitioner=provider,
                    medical_department=DEPARTMENT,appointment_type=appointment_type,encounter_date=nowdate(),encounter_time="08:00:00")
                encounter="pe:"+visit
            else:
                bed=self.insert(key+"-bed","Healthcare Service Unit",healthcare_service_unit_name=f"{MARK}床位 {index+1:02}",
                    company=COMPANY,is_group=0,parent_healthcare_service_unit=ward,service_unit_type=bed_type)
                visit=self.insert(key+"-admission","Inpatient Record",patient=patient,company=COMPANY,scheduled_date=nowdate(),
                    medical_department=DEPARTMENT,expected_length_of_stay=14,expected_discharge=frappe.utils.add_days(nowdate(),14),
                    admission_service_unit_type=bed_type,primary_practitioner=provider)
                admission=frappe.get_doc("Inpatient Record",visit)
                if admission.status=="Admission Scheduled":admission.admit(bed,str(now_datetime()-timedelta(hours=2)))
                encounter="ip:"+visit
            self.data["objects"][key]["encounter"]=encounter
            # Native visit permission remains independent of the Patient grant.
            # Grant the specific synthetic visit to its assigned care team only.
            from frappe import share
            for account in {therapist,"rehab_demo_nurse_20261025@example.invalid"}:
                share.add("Patient Encounter" if encounter.startswith("pe:") else "Inpatient Record",visit,
                                 user=account,read=1,write=0,share=0,notify=0)
            from rehab.patient_episode_api import create_episode
            if not self.name(key+"-episode"):
                result=create_episode(patient,encounter,f"{MARK}疗程 {index+1:02}",stable(key+"-episode"))
                self.remember(key+"-episode","Rehab Patient Episode",result["episode"]["name"])
            if index%10==9:self.commit(f"patients-{index+1}")
        self.commit("patients")

    def clinical(self):
        from rehab import assessment_api, nursing_api, scheduling_api, workflow, patient_episode_api as episodes
        from rehab.clinical_v8_api import command
        group=frappe.db.get_value("Item Group",{"is_group":0},"name")
        parameter=self.insert("parameter","Patient Assessment Parameter",assessment_parameter=MARK+"活动能力评分项")
        template=self.insert("assessment-template","Patient Assessment Template",assessment_name=MARK+"原创活动能力评估",
            assessment_description=NOTE+" 原创软件示例量表。",scale_min=0,scale_max=5,parameters=[dict(assessment_parameter=parameter)])
        reviewer="rehab_demo_reviewer_20261025@example.invalid"
        nurse="rehab_demo_nurse_20261025@example.invalid"
        assert frappe.db.get_value("User",reviewer,"enabled") and frappe.db.get_value("User",nurse,"enabled")
        clock=now_datetime().replace(second=0,microsecond=0)+timedelta(minutes=10)
        self.data.setdefault("schedule_anchor",str(clock))
        anchor=frappe.utils.get_datetime(self.data["schedule_anchor"])
        for index in range(60):
            key=f"patient-{index}"
            patient=self.name(key)
            encounter=self.data["objects"][key]["encounter"]
            episode=self.name(key+"-episode")
            therapist=self.name(f"staff-{index%3}")
            project=self.name(f"therapy-{index}")
            care="Outpatient" if encounter.startswith("pe:") else "Bedside" if index%3==2 else "Inpatient"
            if not self.name(key+"-order"):
                order=frappe.get_doc(dict(doctype="Rehab Order",patient=patient,company=COMPANY,clinical_department=DEPARTMENT,
                    therapy_type=project,clinical_reviewer=reviewer,care_setting=care,
                    patient_encounter=encounter[3:] if encounter.startswith("pe:") else None,
                    inpatient_record=encounter[3:] if encounter.startswith("ip:") else None,
                    start_date=nowdate(),end_date=frappe.utils.add_days(nowdate(),30),sessions_planned=30,
                    frequency="【演示】每日一次，供软件教学",clinical_notes=NOTE,
                    prescription_json=json.dumps(dict(schema="rehab-prescription-v1",duration_min=20,duration_max=20,
                        period_kind="Calendar",period_days=1,period_limit=2,gap_minutes=0,weekdays=list(range(7)),equipment="Optional",
                        risk=dict(disposition="Clear",assessed_at=str(now_datetime()),checks=[
                            dict(key="demo_only",label="【演示】虚构病例软件核对",result="Clear",finding="软件教学")],precautions=NOTE)),ensure_ascii=False))).insert()
                workflow.submit_order(order.name)
                with acting(reviewer):workflow.review_order(order.name,"accept",NOTE)
                self.remember(key+"-order","Rehab Order",order.name)
            order=self.name(key+"-order")
            episodes.add_source(episode,"orders",order,stable(key+"-link-order"),NOTE,True)
            start=anchor+timedelta(minutes=(index//3)*22)
            shift_start=start-timedelta(minutes=30)
            self.insert(key+"-shift","Rehab Staff Shift",therapist=therapist,company=COMPANY,department=DEPARTMENT,therapy_type=project,
                starts_at=shift_start,ends_at=start+timedelta(minutes=50),credential_reference=NOTE,enabled=1)
            if not self.name(key+"-task"):
                task=scheduling_api.schedule(order,therapist,str(start),str(start+timedelta(minutes=20)),self.name(f"room-{index%10}"),
                    notes=NOTE,risk_acknowledged=1,request_id=stable(key+"-task"))["task"]
                self.remember(key+"-task","Rehab Treatment Task",task["name"])
            if not self.name(key+"-nursing"):
                result=nursing_api.assign(self.name(key+"-task"),nurse,request_id=stable(key+"-nursing"))
                self.remember(key+"-nursing","Rehab Nursing Task",result["task"]["name"])
            for suffix,submit in (("assessment-report",True),("assessment-pending",False)):
                if not self.name(key+"-"+suffix):
                    result=assessment_api.assign_assessments(patient,COMPANY,care,DEPARTMENT,"Initial",nowdate(),
                        [dict(template=template,assignee=therapist,role="Rehab Therapist")],remarks=NOTE,
                        request_id=stable(key+"-"+suffix),inpatient_record=encounter[3:] if encounter.startswith("ip:") else None,
                        patient_encounter=encounter[3:] if encounter.startswith("pe:") else None)
                    task_name=result["tasks"][0]["name"]
                    self.remember(key+"-"+suffix,"Rehab Assessment Task",task_name)
                    if submit:
                        doc=frappe.get_doc("Rehab Assessment Task",task_name)
                        with acting(therapist):
                            assessment_api.submit_assessment(task_name,[dict(idx=row.idx,answered=1,score=2+index%3) for row in doc.responses],
                                NOTE+" 本记录用于演示报告查询。","【演示】根据示例功能状态安排训练，需临床审核。",str(doc.modified),
                                assessed_at=str(now_datetime()-timedelta(minutes=1)))
                episodes.add_source(episode,"assessments",self.name(key+"-"+suffix),stable(key+"-link-"+suffix),NOTE,True)
            if not self.name(key+"-plan"):
                result=command("plan_save",stable(key+"-plan"),dict(patient=patient,encounter=encounter,episode=episode,
                    content=dict(title=f"{MARK}治疗方案 {index+1:02}",starts_on=nowdate(),ends_on=frappe.utils.add_days(nowdate(),14),
                        physician=reviewer,review_on=frappe.utils.add_days(nowdate(),7),clinical_note=NOTE,goals=[],
                        items=[dict(therapy_type=project,frequency="【演示】每日一次",sessions=14,starts_on=nowdate(),
                            ends_on=frappe.utils.add_days(nowdate(),14),responsible_role="Rehab Therapist",
                            team=self.name(f"team-{index%50}"),resource="【演示】由本机构已核验人员执行",purpose=NOTE)])))
                self.remember(key+"-plan","Rehab Clinical Workspace",result["name"])
            if index%10==9:self.commit(f"clinical-{index+1}")
        self.commit("clinical")

    def collaboration(self):
        from rehab.clinical_v8_api import command
        reviewer="rehab_demo_reviewer_20261025@example.invalid"
        for index in range(60):
            key=f"patient-{index}"
            if not self.name(key+"-mdt"):
                result=command("mdt_save",stable(key+"-mdt"),dict(patient=self.name(key),
                    encounter=self.data["objects"][key]["encounter"],episode=self.name(key+"-episode"),save_as_draft=True,
                    content=dict(title=f"{MARK}多学科讨论 {index+1:02}",host=reviewer,
                        starts_at=str(now_datetime()+timedelta(days=1,minutes=index*5)),
                        ends_at=str(now_datetime()+timedelta(days=1,minutes=index*5+30)),
                        location="【演示】康复病例教学室",objectives="【演示】核对功能目标、治疗协作及护理计划",
                        clinical_summary=NOTE,case_pack=[],disagreements="【演示】待各专业本人补充意见",
                        participants=[dict(user=reviewer,role="Rehab Physician",discipline="康复医学",required=True),
                                      dict(user=self.name(f"staff-{index%3}"),role="Rehab Therapist",discipline="治疗",required=True)])))
                self.remember(key+"-mdt","Rehab Clinical Workspace",result["name"])
            if index%10==9:self.commit(f"collaboration-{index+1}")
        self.commit("collaboration")

    def paths(self):
        from rehab.clinical_v8_api import command,preview
        from rehab.clinical_v8_paths import setting
        reviewer="rehab_demo_reviewer_20261025@example.invalid"
        state=setting(COMPANY)
        if not state.get("path_enabled"):
            command("path_setting",stable("path-setting"),dict(company=COMPANY,enabled=True,reason=NOTE,
                **(dict(expected_modified=state["modified"]) if state.get("name") else {})))
        if not self.name("path-template"):
            result=command("template_save",stable("path-template"),dict(kind="PathTemplate",company=COMPANY,
                content=dict(title=MARK+"康复教学路径",starts_on=nowdate(),ends_on=frappe.utils.add_days(nowdate(),60),
                    clinical_note=NOTE,items=[dict(therapy_type=self.name("therapy-0"),frequency="【演示】每日一次",sessions=14,
                        starts_on=nowdate(),ends_on=frappe.utils.add_days(nowdate(),14),responsible_role="Rehab Therapist",
                        team=self.name("team-0"),resource="【演示】核验人员与可用治疗室",purpose=NOTE)],
                    admission_conditions=[dict(condition="【演示】仅用于虚构病例教学，临床开展仍须实际评估及签章")],
                    stages=[dict(title="【演示】初始评估与方案",tasks=[dict(title="【演示】医嘱核对",kind="order",required=True,offset_days=0),
                            dict(title="【演示】初始功能评估",kind="assessment",required=True,offset_days=0)])])))
            self.remember("path-template","Rehab Clinical Workspace",result["name"])
            self.commit("path-template-draft")
        doc=frappe.get_doc("Rehab Clinical Workspace",self.name("path-template"))
        if doc.status=="Draft":
            command("template_submit",stable("path-template-submit"),dict(name=doc.name,expected_modified=str(doc.modified),reviewer=reviewer,note=NOTE))
        doc.reload()
        if doc.status=="Pending Review":
            with acting(reviewer):command("template_review",stable("path-template-review"),dict(name=doc.name,expected_modified=str(doc.modified),decision="approve",note=NOTE))
        for index in range(60):
            key=f"patient-{index}"
            if not self.name(key+"-path"):
                data=dict(patient=self.name(key),encounter=self.data["objects"][key]["encounter"],episode=self.name(key+"-episode"),
                    template=doc.name,starts_on=nowdate(),physician=reviewer,clinical_opinion=NOTE,
                    checks=[dict(condition="【演示】仅用于虚构病例教学，临床开展仍须实际评估及签章",confirmed=True,finding=NOTE)],
                    references=[dict(task_key="1:1",reference=dict(doctype="Rehab Order",name=self.name(key+"-order"))),
                                dict(task_key="1:2",reference=dict(doctype="Rehab Assessment Task",name=self.name(key+"-assessment-report")))])
                check=preview("05","admission",data)
                result=command("path_enroll",stable(key+"-path"),dict(data,token=check["token"]))
                self.remember(key+"-path","Rehab Clinical Workspace",result["name"])
            if index%10==9:self.commit(f"paths-{index+1}")
        self.commit("paths")

    def operations(self):
        from rehab.operations_v13_api import command
        from rehab.discipline_api import create_project
        for index in range(60):
            key=f"operations-screen-{index}"
            if not self.name(key):
                result=command("09/01","screen",stable(key),COMPANY,DEPARTMENT,
                    dict(title=f"{MARK}运营视图 {index+1:02}",reason=NOTE,seconds=30+index))
                self.remember(key,"Rehab Operations Workspace",result["name"])
            key=f"operations-project-{index}"
            if not self.name(key):
                result=create_project(dict(title=f"{MARK}学科教学项目 {index+1:02}",company=COMPANY,starts_on=nowdate(),
                    ends_on=frappe.utils.add_days(nowdate(),30),objective=NOTE,native_project="",
                    team=[dict(user="Administrator",role="Coordinator",responsibility="【演示】软件教学统筹")]),stable(key))
                self.remember(key,"Rehab Discipline Project",result["project"]["name"])
            key=f"operations-report-{index}"
            if not self.name(key):
                result=command("09/03","report",stable(key),COMPANY,DEPARTMENT,
                    dict(category="patient",start=frappe.utils.add_days(nowdate(),-index),end=nowdate(),group="day"))
                self.remember(key,"Rehab Operations Workspace",result["name"])
            if index%10==9:self.commit(f"operations-{index+1}")
        self.commit("operations")

    def documents(self):
        from rehab.document_v10_api import command
        for index in range(60):
            key=f"patient-{index}"
            for suffix,submit in (("communication-draft",False),("communication-signing",True)):
                item=key+"-"+suffix
                if not self.name(item):
                    result=command("document_save",stable(item),dict(kind="Communication",patient=self.name(key),
                        encounter=self.data["objects"][key]["encounter"],episode=self.name(key+"-episode"),
                        content=dict(occurred_at=str(now_datetime()-timedelta(minutes=5)),
                            participants="【演示】医师、治疗师及虚构患者",communication_target="【演示】患者本人（软件教学）",
                            body=f"{NOTE} 样例{index+1:02}：讲解评估安排、训练目标、预约与后续事项。",
                            notice="【演示】本记录不产生真实诊疗指令",risks="【演示】按实际评估核对风险",
                            response="【演示】虚构病例用于测试沟通记录字段")))
                    self.remember(item,"Rehab Document Workspace",result["name"])
                doc=frappe.get_doc("Rehab Document Workspace",self.name(item))
                if submit and doc.status=="Draft":
                    command("document_submit",stable(item+"-submit"),dict(name=doc.name,expected_modified=str(doc.modified),
                        confirmed=True,signers=[dict(user="Administrator",role="Clinician")],patient_required=False))
            if index%10==9:self.commit(f"documents-{index+1}")
        self.commit("documents")

    def quality_rules(self):
        from rehab.document_v10_api import command
        for index in range(60):
            key=f"quality-rule-{index}"
            if not self.name(key):
                result=command("metric_save",stable(key),dict(company=COMPANY,title=f"{MARK}评估时限规则 {index+1:02}",
                    rule_code=f"DEMO-MENU-ASSESS-{index+1:03}",rule_type="assessment_timeliness",
                    numerator="【演示】本次期限内已提交评估数",denominator="【演示】当前科室到期评估任务数",
                    exclusions="【演示】撤销、无效及非本机构任务",deduplication="【演示】按评估任务编号去重",
                    responsible="Administrator",time_basis="due_date",threshold_hours=24+index,
                    department=DEPARTMENT,warning=dict(mode="提示",channel="站内通知",recipient="Administrator",threshold=80,dedupe_hours=24)))
                self.remember(key,"Rehab Document Workspace",result["name"])
            if index%10==9:self.commit(f"quality-rules-{index+1}")
        self.commit("quality_rules")

    def administration(self):
        from rehab import admin_api,admin_policy
        company="【演示】V11系统管理演练机构"
        department="【演示】V11演练科"
        for index in range(60):
            self.insert(f"admin-staff-{index}","Healthcare Practitioner",first_name=f"【演示】{NAMES[index%20]}（管理教学{index+1:02}）",
                        department=department,status="Disabled")
        samples=[("04","rule",dict(domain="医嘱",configuration=dict(approval_mode="ClinicalAndCA",require_clinical_review=True,
                      require_verified_signature=True),test_cases=[dict(name="未签章阻断",input=dict(clinical_reviewed=True,signature_valid=False),expected="Block")])),
                 ("05","connection",dict(system="HIS",provider="【演示】待接入的患者档案数据源",authority="【演示】仅本机构登记，尚未建立外部连接",protocol_version="DEMO-LOCAL-1")),
                 ("05","interface_mapping",dict(system="HIS",business_type="【演示】患者主索引字段转换",authority="【演示】仅本地字段转换，不代表已连接HIS",
                      protocol_version="DEMO-LOCAL-1",mapping=[dict(source="patient_code",target="external_id",required=True)],
                      test_cases=[dict(input=dict(patient_code="DEMO-001"),expected=dict(external_id="DEMO-001"))])),
                 ("06","security_check",dict(scope=NOTE,responsible="v11-training-ops@rehab-demo.invalid",
                      reviewer="v11-training-review@rehab-demo.invalid",scheduled_on=nowdate())),
                 ("07","incident",dict(scope=NOTE,responsible="v11-training-ops@rehab-demo.invalid",
                      reviewer="v11-training-review@rehab-demo.invalid",severity="低",channel="院内工单",
                      occurred_at=str(now_datetime()),reason="【演示】页面交互核对工单，无正式故障"))]
        for menu,kind,fields in samples:
            for index in range(60):
                key=f"admin-{menu}-connection-{index}" if kind=="connection" else f"admin-{menu}-{index}"
                if not self.name(key):
                    data=dict(fields,title=f"{MARK}{admin_policy.MODULES[menu]} {index+1:02}",company=company,department=department)
                    result=admin_api.command(menu,kind,"save",stable(key),data=data)
                    self.remember(key,admin_policy.RECORD,result["name"])
                if index%20==19:self.commit(f"admin-{menu}-{index+1}")
        self.commit("administration")

    def directories(self):
        from rehab import admin_project_api,acupoint_dictionary_api,medical_templates,optimization_profile_api,roster_api
        if not self.name("medical-category"):
            result=medical_templates.save_category(dict(company=COMPANY,category_title=MARK+"教学沟通模板",enabled=1))
            self.remember("medical-category","Rehab Medical Template Category",result["name"])
        for index in range(60):
            key=f"order-template-{index}"
            if not self.name(key):
                result=admin_project_api.save_item("order",dict(label=f"{MARK}医嘱项目 {index+1:02}",enabled=True,
                    code=f"DEMO-MENU-ORDER-{index+1:03}",therapy_type=self.name(f"therapy-{index}"),order_term="Long Term",
                    sessions=14,description=NOTE))
                self.remember(key,"Rehab Admin Record",result["name"])
            key=f"medical-template-{index}"
            if not self.name(key):
                result=medical_templates.save(dict(company=COMPANY,scope="Department",department=DEPARTMENT,
                    category=self.name("medical-category"),document_kind="Communication",template_title=f"{MARK}沟通模板 {index+1:02}",
                    body=NOTE+" {{patient_name}} 本次评估、预约与训练安排沟通，实际情况请由经办人逐项确认。"))
                self.remember(key,"Rehab Medical Template",result["name"])
            key=f"dictionary-point-{index}"
            if not self.name(key):
                result=acupoint_dictionary_api.save(dict(company=COMPANY,entry_kind="Body",standard_code=f"DEMO-POINT-{index+1:03}",
                    entry_name=f"{MARK}定位字段样例 {index+1:02}",source_reference=NOTE,source_version="DEMO-1",
                    location="【演示】原创软件录入字段样例，不是临床穴位定位资料",clinical_effects="【演示】仅检查字典维护、查询及版本流程"))
                self.remember(key,"Rehab Acupoint",result["name"])
            key=f"optimizer-rule-{index}"
            if not self.name(key):
                result=optimization_profile_api.save(dict(company=COMPANY,department=DEPARTMENT,rule_title=f"{MARK}智能排程规则 {index+1:02}",
                    configuration=dict(daily_start="08:00",daily_end="18:00",weekdays=list(range(7)),grid=5,mode="Balanced",seconds=5,
                        staff=[self.name(f"staff-{i}") for i in range(3)],rooms=[self.name(f"room-{index%12}")],equipment=[],
                        min_duration=5,max_duration=120,assignment_mode="Individual")))
                self.remember(key,"Rehab Optimization Rule",result["name"])
            key=f"roster-plan-{index}"
            if not self.name(key):
                result=roster_api.save(dict(company=COMPANY,department=DEPARTMENT,plan_title=f"{MARK}排班计划 {index+1:02}",
                    starts_on=frappe.utils.add_days(nowdate(),1),ends_on=frappe.utils.add_days(nowdate(),30),
                    slots=[dict(weekday=day,start="08:00",end="16:00",kind="Work",projects=[self.name(f"therapy-{index}")]) for day in range(7)],
                    people=[dict(therapist=self.name(f"staff-{i}"),evidence=NOTE) for i in range(3)]))
                self.remember(key,"Rehab Staff Roster Plan",result["name"])
            if index%10==9:self.commit(f"directories-{index+1}")
        if "roster-details" not in self.data["stages"]:
            doc=frappe.get_doc("Rehab Staff Roster Plan",self.name("roster-plan-0"))
            roster_api.generate(doc.name,str(doc.modified),str(frappe.utils.add_days(nowdate(),1)),str(frappe.utils.add_days(nowdate(),20)),
                                [self.name(f"staff-{i}") for i in range(3)])
            self.commit("roster-details")
        self.commit("directories")

    def specialty_foundation(self):
        from rehab import care_template_api,care_catalog
        from rehab.specialty_v14_api import command
        from rehab.specialty_v14_models import RECORD
        reviewer="rehab_demo_reviewer_20261025@example.invalid"
        category=self.insert("tcm-teaching-category","Rehab TCM Category",company=COMPANY,
            category_name=MARK+"中医记录教学",category_code="DEMO-MENU-TCM",enabled=1,description=NOTE)
        for index in range(60):
            key=f"tcm-template-{index}"
            project=self.insert(f"tcm-project-{index}","Therapy Type",therapy_type=f"{MARK}中医记录教学项目 {index+1:02}",
                item_code=f"DEMO-MENU-TCM-{index+1:03}",item_name=f"{MARK}中医记录教学项目 {index+1:02}",
                item_group=frappe.db.get_value("Item Group",{"is_group":0},"name"),description=NOTE,is_billable=0,default_duration=20)
            if not self.name(key):
                result=care_template_api.save(dict(company=COMPANY,therapy_type=project,category=category,
                    template_title=f"{MARK}中医字段表 {index+1:02}",clinical_reference=NOTE,
                    form_fields=[dict(field_key="f001",field_label="【演示】治疗观察记录",value_type="Text",is_required=1),
                                 dict(field_key="f002",field_label="【演示】患者反应",value_type="Text",is_required=1)]))
                self.remember(key,"Rehab Clinical Template",result["name"])
            if index%10==9:self.commit(f"tcm-teaching-{index+1}")
        from rehab.specialty_v14_configuration import CGA_DOMAINS
        dimensions={}
        for key,title in CGA_DOMAINS.items():
            parameter=self.insert("cga-parameter-"+key,"Patient Assessment Parameter",assessment_parameter=MARK+title+"观察项")
            dimensions[key]=self.insert("cga-template-"+key,"Patient Assessment Template",assessment_name=MARK+title+"原创教学量表",
                assessment_description=NOTE+" 此为原创录入示例，不是临床标准量表。",scale_min=0,scale_max=5,parameters=[dict(assessment_parameter=parameter)])
        if not self.name("cga-bundle"):
            result=command("config_save",stable("cga-bundle"),dict(menu="04",kind="CGABundle",company=COMPANY,title=MARK+"六维教学评估组合",
                values=dict(version="DEMO-1",dimensions=dimensions,partial_allowed=True,conditions=NOTE,interval_days=7,approval=NOTE)))
            self.remember("cga-bundle",RECORD,result["name"])
            self.commit("cga-bundle-draft")
        bundle=frappe.get_doc(RECORD,self.name("cga-bundle"))
        if bundle.status=="Draft":
            with acting("rehab_demo_manager_20261025@example.invalid"):
                command("config_review",stable("cga-bundle-review"),dict(name=bundle.name,modified=str(bundle.modified),confirmed=True,reason=NOTE))
        for index in range(50):
            key=f"patient-{index}"
            if not self.name(key+"-cga"):
                assignees={domain:("rehab_demo_nurse_20261025@example.invalid" if domain in ("frailty","fall") else reviewer if domain=="nutrition" else self.name(f"staff-{index%3}")) for domain in dimensions}
                result=command("cga_assign",stable(key+"-cga"),dict(patient=self.name(key),encounter=self.data["objects"][key]["encounter"],
                    episode=self.name(key+"-episode"),bundle=bundle.name,due=str(frappe.utils.add_days(nowdate(),2)),confirmed=True,assignees=assignees))
                self.remember(key+"-cga",RECORD,result["name"])
            if index%10==9:self.commit(f"cga-teaching-{index+1}")
        self.commit("specialty_foundation")

    def roster_supplement(self):
        from rehab import roster_api
        key="roster-plan-1"
        doc=frappe.get_doc("Rehab Staff Roster Plan",self.name(key))
        if "roster-supplement-plan" not in self.data["stages"]:
            roster_api.save(dict(company=COMPANY,department=DEPARTMENT,plan_title=MARK+"教学补充班次",
                starts_on=frappe.utils.add_days(nowdate(),1),ends_on=frappe.utils.add_days(nowdate(),30),
                slots=[dict(weekday=day,start="17:00",end="18:00",kind="Work",projects=[self.name("therapy-1")]) for day in range(7)],
                people=[dict(therapist=self.name(f"staff-{i}"),evidence=NOTE) for i in range(3)]),doc.name,str(doc.modified))
            self.commit("roster-supplement-plan")
        doc.reload()
        if "roster_supplement" not in self.data["stages"]:
            roster_api.generate(doc.name,str(doc.modified),str(frappe.utils.add_days(nowdate(),1)),str(frappe.utils.add_days(nowdate(),20)),
                                [self.name(f"staff-{i}") for i in range(3)])
            self.commit("roster_supplement")

    def referrals(self):
        from rehab.referral_api import submit
        reviewer="rehab_demo_reviewer_20261025@example.invalid"
        for index in range(60):
            key=f"patient-{index}"
            if not self.name(key+"-referral"):
                result=submit(self.name(key),self.data["objects"][key]["encounter"],reviewer,DEPARTMENT,
                    dict(reason=NOTE,clinical_question=f"【演示】病例{index+1:02}功能评估、康复目标与后续安排的站内转介",
                        contact="【演示】通过站内消息联系，不含真实电话",expected_at=str(now_datetime()+timedelta(days=1))),stable(key+"-referral"))
                self.remember(key+"-referral","Rehab Referral",result["name"])
            if index%10==9:self.commit(f"referrals-{index+1}")
        self.commit("referrals")

    def quality_checks(self):
        from time import sleep
        from rehab.document_v10_api import command
        from rehab import document_v10_metrics as metrics,document_v10_quality as quality
        dt="Rehab Document Workspace"
        reviewer="rehab_demo_reviewer_20261025@example.invalid"
        account=frappe.get_doc("User",reviewer)
        if "Rehab Auditor" not in frappe.get_roles(reviewer):account.add_roles("Rehab Auditor")
        if not self.name("document-completeness-rule"):
            result=command("metric_save",stable("document-completeness-rule"),dict(company=COMPANY,
                title=MARK+"文书待签核对",rule_code="DEMO-MENU-DOC-COMPLETE",rule_type="document_completeness",
                numerator="【演示】完整提交并完成签署核对的文书",denominator="【演示】本机构当前沟通记录",
                exclusions="【演示】作废及不可读取来源单列",deduplication="每份原始文书一次",responsible="Administrator",
                time_basis="recorded",threshold_hours=0,department=DEPARTMENT,
                warning=dict(mode="提示",channel="站内通知",recipient=reviewer,threshold=80,dedupe_hours=24)))
            self.remember("document-completeness-rule",dt,result["name"])
            self.commit("document-completeness-rule-draft")
        rule=frappe.get_doc(dt,self.name("document-completeness-rule"))
        if rule.status=="Draft":
            if not self.name("document-completeness-trial"):
                result=command("metric_trial",stable("document-completeness-trial"),dict(name=rule.name,expected_modified=str(rule.modified),
                    starts_on=nowdate(),ends_on=nowdate(),reason=NOTE))
                self.remember("document-completeness-trial",dt,result["name"])
                self.commit("document-completeness-trial-created")
            trial=frappe.get_doc(dt,self.name("document-completeness-trial"))
            if trial.status=="Queued":metrics.calculate_job(trial.name)
            trial.reload()
            if trial.status!="Succeeded":raise RuntimeError("文书规则试算尚未通过："+trial.status)
            command("metric_submit",stable("document-completeness-submit"),dict(name=rule.name,expected_modified=str(rule.modified),reviewer=reviewer,note=NOTE,confirmed=True))
            self.commit("document-completeness-rule-submitted")
        rule.reload()
        if rule.status=="Pending Review":
            with acting(reviewer):
                command("metric_review",stable("document-completeness-review"),dict(name=rule.name,expected_modified=str(rule.modified),
                    decision="approve",note=NOTE,effective_at=str(now_datetime()+timedelta(seconds=30)),confirmed=True))
            self.commit("document-completeness-rule-approved")
        rule.reload()
        while rule.status=="Scheduled" and frappe.utils.get_datetime(rule.effective_at)>now_datetime():
            sleep(min(5,(frappe.utils.get_datetime(rule.effective_at)-now_datetime()).total_seconds()+0.1))
        quality.current_rule(frappe.get_doc(dt,rule.name))
        self.commit("document-completeness-rule-effective")
        for index in range(50):
            key=f"patient-{index}-quality-check"
            if not self.name(key):
                result=command("qc_run",stable(key),dict(company=COMPANY,department=DEPARTMENT,patient=self.name(f"patient-{index}"),
                    starts_on=nowdate(),ends_on=nowdate(),rule_names=[rule.name]))
                self.remember(key,dt,result["name"])
                self.commit(f"quality-check-{index+1}-created")
            batch=frappe.get_doc(dt,self.name(key))
            if batch.status=="Queued":quality.run_batch(batch.name)
            batch.reload()
            if batch.status not in ("Succeeded","Partial"):raise RuntimeError("检查批次尚未完成："+batch.status)
            if not self.name(key+"-issue"):
                result=command("qc_generate_issues",stable(key+"-issues"),dict(name=batch.name,expected_modified=str(batch.modified),confirmed=True))
                if len(result.get("issue_names",[]))<1:raise RuntimeError("原待签文书没有生成可核验问题")
                self.remember(key+"-issue",dt,result["issue_names"][0])
            self.commit(f"quality-check-{index+1}-issues")
        self.commit("quality_checks")

    def equipment(self):
        from rehab.operations_v13_api import command
        manager="rehab_demo_manager_20261025@example.invalid"
        if "Accounts User" not in frappe.get_roles(manager):frappe.get_doc("User",manager).add_roles("Accounts User")
        asset_account=frappe.db.get_value("Account",dict(company=COMPANY,account_type="Fixed Asset",is_group=0),"name")
        assert asset_account
        category=self.insert("equipment-asset-category","Asset Category",asset_category_name=MARK+"教学设备资产",
            accounts=[dict(company_name=COMPANY,fixed_asset_account=asset_account)])
        location=self.insert("equipment-location","Location",location_name=MARK+"教学设备保管室",is_group=0)
        item=self.insert("equipment-asset-item","Item",item_code="DEMO-MENU-EQUIPMENT-ASSET",item_name=MARK+"虚构设备资产物料",
            item_group=frappe.db.get_value("Item Group",{"is_group":0},"name"),stock_uom="Nos",is_stock_item=0,is_fixed_asset=1,
            asset_category=category,auto_create_assets=0,description=NOTE)
        area=self.insert("equipment-area","Rehab Treatment Area",area_name=MARK+"设备教学区",company=COMPANY,department=DEPARTMENT,
            display_label="【演示】设备教学",enabled=1,notes=NOTE)
        for index in range(60):
            key=f"equipment-{index}"
            asset=self.insert(key+"-asset","Asset",asset_name=f"{MARK}虚构设备资产 {index+1:02}",item_code=item,
                company=COMPANY,location=location,asset_category=category,asset_type="Existing Asset",
                purchase_date=nowdate(),available_for_use_date=nowdate(),net_purchase_amount=1000,
                gross_purchase_amount=1000,calculate_depreciation=0,opening_accumulated_depreciation=0)
            original=frappe.get_doc("Asset",asset)
            if original.docstatus==0:original.submit()
            assert not frappe.db.exists("GL Entry",dict(voucher_type="Asset",voucher_no=asset)),"教学资产不应产生总账过账"
            if not self.name(key+"-intake"):
                with acting(manager):
                    result=command("10/01","intake",stable(key+"-intake"),COMPANY,DEPARTMENT,
                        dict(code=f"DEMO-MENU-DEV-{index+1:03}",title=f"{MARK}教学设备 {index+1:02}",serial=f"DEMO-MENU-SN-{index+1:03}",
                             identifier=f"DEMO-MENU-ID-{index+1:03}",vendor="【演示】虚构软件教学设备",model="DEMO-M1",firmware="DEMO-F1",
                             asset=asset,area=area,evidence=NOTE))
                self.remember(key+"-intake","Rehab Operations Workspace",result["name"])
                self.remember(key,"Rehab Resource",result["source_name"])
            device=self.name(key)
            if not self.name(key+"-work-order"):
                with acting(manager):
                    result=command("10/02","work_order",stable(key+"-work-order"),COMPANY,DEPARTMENT,
                        dict(device=device,reason=NOTE+" 设备待启用核对教学工单，不代表真实设备故障。",priority="Routine",
                             assignee=manager,confirmed=True,planned=False,stop=False))
                self.remember(key+"-work-order","Rehab Operations Workspace",result["name"])
            if not self.name(key+"-protocol"):
                with acting(manager):
                    result=command("10/03","protocol",stable(key+"-protocol"),COMPANY,DEPARTMENT,
                        dict(device=device,version="DEMO-LOCAL-1",documentation=NOTE+" 本地字段映射教学，不代表已连接真实设备。",
                             mapping=[dict(source="duration",target="duration",unit="min")]))
                self.remember(key+"-protocol","Rehab Operations Workspace",result["name"])
            if index%10==9:self.commit(f"equipment-{index+1}")
        self.commit("equipment")

    def workbench(self):
        from rehab import assessment_api,workbench_v15_api,patient_episode_api
        parameter=self.insert("personal-parameter","Patient Assessment Parameter",assessment_parameter=MARK+"个人待办教学项")
        template=self.insert("personal-template","Patient Assessment Template",assessment_name=MARK+"个人评估操作教学表",
            assessment_description=NOTE+" 原创软件操作示例，不是临床标准量表。",scale_min=0,scale_max=5,
            parameters=[dict(assessment_parameter=parameter)])
        for index in range(60):
            key=f"patient-{index}"
            encounter=self.data["objects"][key]["encounter"]
            if not self.name(key+"-personal-task"):
                result=assessment_api.assign_assessments(self.name(key),COMPANY,"Outpatient" if encounter.startswith("pe:") else "Inpatient",
                    DEPARTMENT,"Interim",nowdate(),[dict(template=template,assignee="Administrator",role="Rehab Physician")],remarks=NOTE,
                    request_id=stable(key+"-personal-task"),inpatient_record=encounter[3:] if encounter.startswith("ip:") else None,
                    patient_encounter=encounter[3:] if encounter.startswith("pe:") else None)
                self.remember(key+"-personal-task","Rehab Assessment Task",result["tasks"][0]["name"])
            name=self.name(key+"-personal-task")
            patient_episode_api.add_source(self.name(key+"-episode"),"assessments",name,stable(key+"-link-personal"),NOTE,True)
            if not self.name(key+"-personal-message"):
                doc=frappe.get_doc("Rehab Assessment Task",name)
                result=workbench_v15_api.command("nudge",stable(key+"-personal-message"),dict(kind="assessment",name=name,
                    version=str(doc.modified),confirmed=True))
                self.remember(key+"-personal-message","Rehab Workbench Entry",result["name"])
            if index%10==9:self.commit(f"workbench-{index+1}")
        self.commit("workbench")

    def goals(self):
        from rehab.clinical_v8_api import command
        for index in range(60):
            key=f"patient-{index}"
            if not self.name(key+"-goal"):
                result=command("goal_save",stable(key+"-goal"),dict(patient=self.name(key),encounter=self.data["objects"][key]["encounter"],
                    episode=self.name(key+"-episode"),content=dict(title=f"{MARK}功能目标 {index+1:02}",goal_type="Short Term",
                        description=NOTE,baseline=self.name(key+"-assessment-report"),method="【演示】比较原创教学量表与观察记录",
                        due_on=str(frappe.utils.add_days(nowdate(),7)),responsible=self.name(f"staff-{index%3}"),
                        baseline_observation=f"【演示】虚构评分 {2+index%3}/5，供软件操作教学",
                        target=f"【演示】教学目标评分 {min(5,3+index%3)}/5，用于目标登记及评估反馈测试")))
                self.remember(key+"-goal","Rehab Clinical Workspace",result["name"])
            if "goal-linked-"+str(index) not in self.data["stages"]:
                doc=frappe.get_doc("Rehab Clinical Workspace",self.name(key+"-plan"))
                content=json.loads(doc.content_json)
                if self.name(key+"-goal") not in content["goals"]:
                    content["goals"].append(self.name(key+"-goal"))
                    command("plan_save",stable(key+"-link-goal"),dict(name=doc.name,expected_modified=str(doc.modified),content=content))
                self.data["stages"].append("goal-linked-"+str(index))
            if index%10==9:self.commit(f"goals-{index+1}")
        self.commit("goals")

    def teaching_actors(self):
        from frappe import share
        from rehab import assessment_api,patient_episode_api
        for index in range(60):
            key=f"teaching-actor-{index}"
            account=self.insert(key,"User",email=f"rehab.menu.teaching.{index+1:03}.20261107@example.invalid",
                first_name=f"【演示】{NAMES[index%len(NAMES)]}（教学治疗师{index+1:02}）",enabled=1,user_type="System User",
                send_welcome_email=0,new_password=secrets.token_urlsafe(32),roles=[dict(role="Rehab Therapist")])
            self.permit(key+"-company",account,"Company",COMPANY)
            self.permit(key+"-department",account,"Medical Department",DEPARTMENT)
            patient=self.name(f"patient-{index}")
            self.permit(key+"-patient",account,"Patient",patient)
            self.insert(key+"-practitioner","Healthcare Practitioner",first_name=f"【演示】{NAMES[index%len(NAMES)]}（教学治疗师{index+1:02}）",
                user_id=account,department=DEPARTMENT,status="Active")
            encounter=self.data["objects"][f"patient-{index}"]["encounter"]
            share.add("Patient Encounter" if encounter.startswith("pe:") else "Inpatient Record",encounter[3:],user=account,read=1,write=0,share=0,notify=0)
            if not self.name(key+"-assessment"):
                result=assessment_api.assign_assessments(patient,COMPANY,"Outpatient" if encounter.startswith("pe:") else "Inpatient",DEPARTMENT,
                    "Interim",nowdate(),[dict(template=self.name("assessment-template"),assignee=account,role="Rehab Therapist")],remarks=NOTE,
                    request_id=stable(key+"-assessment"),inpatient_record=encounter[3:] if encounter.startswith("ip:") else None,
                    patient_encounter=encounter[3:] if encounter.startswith("pe:") else None)
                self.remember(key+"-assessment","Rehab Assessment Task",result["tasks"][0]["name"])
            task=frappe.get_doc("Rehab Assessment Task",self.name(key+"-assessment"))
            if task.status!="Completed":
                with acting(account):
                    assessment_api.submit_assessment(task.name,[dict(idx=row.idx,answered=1,score=index%4+1) for row in task.responses],
                        NOTE+" 原创软件教学评估结果，不作诊断依据。","【演示】用于测试按实际提交人汇总评估工作量。",str(task.modified),
                        assessed_at=str(now_datetime()-timedelta(minutes=1)))
            patient_episode_api.add_source(self.name(f"patient-{index}-episode"),"assessments",task.name,stable(key+"-link-assessment"),NOTE,True)
            if index%5==4:self.commit(f"teaching-actors-{index+1}")
        self.commit("teaching_actors")

    def specialty_tasks(self):
        from rehab import scheduling_api,workflow,patient_episode_api,care_template_api
        from rehab.specialty_v14_api import command
        reviewer="rehab_demo_reviewer_20261025@example.invalid"
        manager="rehab_demo_manager_20261025@example.invalid"
        group=frappe.db.get_value("Item Group",{"is_group":0},"name")
        domains=(("01","TCM","中医记录教学"),("02","PT","运动与作业治疗教学"),("03","Speech","言语与吞咽记录教学"),("05","VR","VR认知训练安排教学"))
        for index in range(60):
            patient_key=f"patient-{index}";actor=self.name(f"teaching-actor-{index}")
            assert actor,"请先建立有原生权限的教学治疗师"
            old=frappe.get_doc("Rehab Treatment Task",self.name(patient_key+"-task"))
            clock_key=f"specialty-anchor-{index}"
            if clock_key not in self.data:
                self.data[clock_key]=str(max(now_datetime().replace(second=0,microsecond=0)+timedelta(minutes=60),frappe.utils.get_datetime(old.ends_at)+timedelta(minutes=5)))
            anchor=frappe.utils.get_datetime(self.data[clock_key])
            room=self.insert(f"specialty-room-{index}","Rehab Resource",resource_name=f"{MARK}专科教学室 {index+1:02}",display_label=f"专科演示室{index+1:02}",
                resource_type="Room",company=COMPANY,department=DEPARTMENT,enabled=1,notes=NOTE)
            encounter=self.data["objects"][patient_key]["encounter"]
            for offset,(menu,domain,title) in enumerate(domains):
                key=f"specialty-{domain}-{index}"
                project=self.name(f"tcm-project-{index}") if domain=="TCM" else self.insert(key+"-project","Therapy Type",
                    therapy_type=f"{MARK}{title} {index+1:02}",item_code=f"DEMO-MENU-{domain}-{index+1:03}",item_name=f"{MARK}{title} {index+1:02}",
                    item_group=group,description=NOTE,is_billable=0,default_duration=20)
                if domain=="TCM":
                    template=frappe.get_doc("Rehab Clinical Template",self.name(f"tcm-template-{index}"))
                    if template.status=="Draft":
                        with acting(reviewer):care_template_api.transition(template.name,str(template.modified),"publish",NOTE+" 仅审核软件教学字段，不作为临床规范。")
                else:
                    if not self.name(key+"-config"):
                        result=command("config_save",stable(key+"-config"),dict(menu=menu,kind="ClinicalConfiguration",company=COMPANY,
                            title=f"{MARK}{title}配置 {index+1:02}",values=dict(version="DEMO-1",therapy_type=project,assessment_template=None,
                                domain=domain,methods=[],instructions=NOTE+" 仅配置演示任务分类，不代表设备已接入或临床方法已授权。")))
                        self.remember(key+"-config","Rehab Specialty Record",result["name"])
                    config=frappe.get_doc("Rehab Specialty Record",self.name(key+"-config"))
                    if config.status=="Draft":
                        with acting(manager):command("config_review",stable(key+"-config-review"),dict(name=config.name,modified=str(config.modified),confirmed=True,reason=NOTE))
                if not self.name(key+"-order"):
                    order=frappe.get_doc(dict(doctype="Rehab Order",patient=self.name(patient_key),company=COMPANY,clinical_department=DEPARTMENT,
                        therapy_type=project,clinical_reviewer=reviewer,care_setting="Outpatient" if encounter.startswith("pe:") else "Inpatient",
                        patient_encounter=encounter[3:] if encounter.startswith("pe:") else None,inpatient_record=encounter[3:] if encounter.startswith("ip:") else None,
                        start_date=nowdate(),end_date=frappe.utils.add_days(nowdate(),30),sessions_planned=1,frequency="【演示】一次软件操作教学",clinical_notes=NOTE,
                        prescription_json=json.dumps(dict(schema="rehab-prescription-v1",duration_min=20,duration_max=20,period_kind="Calendar",period_days=1,
                            period_limit=1,gap_minutes=0,weekdays=list(range(7)),equipment="Optional",risk=dict(disposition="Clear",assessed_at=str(now_datetime()),
                                checks=[dict(key="demo_only",label="【演示】虚构病例教学核对",result="Clear",finding="软件教学")],precautions=NOTE)),ensure_ascii=False))).insert()
                    workflow.submit_order(order.name)
                    with acting(reviewer):workflow.review_order(order.name,"accept",NOTE)
                    self.remember(key+"-order","Rehab Order",order.name)
                order=self.name(key+"-order")
                patient_episode_api.add_source(self.name(patient_key+"-episode"),"orders",order,stable(key+"-link-order"),NOTE,True)
                start=anchor+timedelta(minutes=offset*25)
                self.insert(key+"-shift","Rehab Staff Shift",therapist=actor,company=COMPANY,department=DEPARTMENT,therapy_type=project,
                    starts_at=anchor-timedelta(minutes=30),ends_at=anchor+timedelta(minutes=120),credential_reference=NOTE,enabled=1)
                if not self.name(key+"-task"):
                    result=scheduling_api.schedule(order,actor,str(start),str(start+timedelta(minutes=20)),room,notes=NOTE,risk_acknowledged=1,request_id=stable(key+"-task"))
                    self.remember(key+"-task","Rehab Treatment Task",result["task"]["name"])
            if index%5==4:self.commit(f"specialty-tasks-{index+1}")
        self.commit("specialty_tasks")

    def cancellation_history(self):
        from rehab import workflow,scheduling_api,schedule_change_api,patient_episode_api
        reviewer="rehab_demo_reviewer_20261025@example.invalid"
        for index in range(60):
            key=f"cancellation-history-{index}";patient_key=f"patient-{index}"
            actor=self.name(f"teaching-actor-{index}");episode=self.name(patient_key+"-episode")
            original=frappe.get_doc("Rehab Order",self.name(patient_key+"-order"))
            if not self.name(key+"-order"):
                fields=("patient","company","clinical_department","therapy_type","care_setting","patient_encounter","inpatient_record","prescription_json")
                order=frappe.get_doc(dict(doctype="Rehab Order",**{field:original.get(field) for field in fields},clinical_reviewer=reviewer,
                    start_date=nowdate(),end_date=frappe.utils.add_days(nowdate(),30),sessions_planned=1,frequency="【演示】取消预约操作测试",
                    clinical_notes=NOTE+" 此记录用于预约取消及历史追溯，不表示发生治疗。" )).insert()
                workflow.submit_order(order.name)
                with acting(reviewer):workflow.review_order(order.name,"accept",NOTE)
                self.remember(key+"-order","Rehab Order",order.name)
            order=self.name(key+"-order")
            patient_episode_api.add_source(episode,"orders",order,stable(key+"-link-order"),NOTE,True)
            last=frappe.get_doc("Rehab Treatment Task",self.name(f"specialty-VR-{index}-task"))
            start=max(now_datetime().replace(second=0,microsecond=0)+timedelta(minutes=60),frappe.utils.get_datetime(last.ends_at)+timedelta(minutes=5))
            self.insert(key+"-shift","Rehab Staff Shift",therapist=actor,company=COMPANY,department=DEPARTMENT,therapy_type=original.therapy_type,
                starts_at=start-timedelta(minutes=30),ends_at=start+timedelta(minutes=50),credential_reference=NOTE,enabled=1)
            if not self.name(key+"-task"):
                result=scheduling_api.schedule(order,actor,str(start),str(start+timedelta(minutes=20)),self.name(f"specialty-room-{index}"),
                    notes=NOTE,risk_acknowledged=1,request_id=stable(key+"-task"))
                self.remember(key+"-task","Rehab Treatment Task",result["task"]["name"])
            task=frappe.get_doc("Rehab Treatment Task",self.name(key+"-task"))
            if task.status=="Scheduled":
                data=dict(action="Cancel",name=task.name,expected_modified=str(task.modified),episode=episode,next_step="NoFurther")
                preview=schedule_change_api.preview(**data)
                schedule_change_api.confirm(**data,preview_token=preview["preview_token"],
                    reason=NOTE+" 本次取消为软件教学预约的真实操作记录，未发生实际治疗，也不生成费用。",
                    request_id=stable(key+"-cancel"),notice_text="【演示】本次教学预约已取消；不改变其他预约和疗程。",acknowledged=1,targets_confirmed=1)
            task.reload()
            assert task.status=="Cancelled" and not frappe.db.exists("Rehab Treatment Execution",dict(treatment_task=task.name))
            if index%10==9:self.commit(f"cancellation-history-{index+1}")
        self.commit("cancellation_history")

    def discharged_followup(self):
        from frappe import share
        from rehab import patient_episode_api,followup_api
        customer_group=frappe.db.get_value("Customer Group",{"is_group":0},"name")
        territory=frappe.db.get_value("Territory",{"is_group":0},"name")
        nurse="rehab_demo_nurse_20261025@example.invalid"
        bed_type=self.name("bed-type");ward=self.name("ward")
        rules=dict(schema="rehab-followup-v1",mode="Nodes",interval_days=None,repeat_count=None,
            nodes=[dict(key="n_demo",offset_days=3,label="【演示】出院后软件随访节点")],
            questions=[dict(key="q_demo",label="【演示】登记本次教学沟通内容，不作临床结论",kind="Text",required=True,choices=[])])
        for index in range(60):
            key=f"discharged-patient-{index}"
            label=f"【演示】{NAMES[(index+11)%len(NAMES)]}（出院教学{index+1:02}）"
            customer=self.insert(key+"-customer","Customer",customer_name=label,customer_type="Individual",customer_group=customer_group,territory=territory)
            patient=self.insert(key,"Patient",first_name=label,sex="Female" if index%2 else "Male",dob=f"{1955+index%35}-04-18",
                customer=customer,invite_user=0,patient_details=NOTE,medical_history=NOTE)
            self.permit(key+"-nurse",nurse,"Patient",patient)
            bed=self.insert(key+"-bed","Healthcare Service Unit",healthcare_service_unit_name=f"{MARK}出院教学床位 {index+1:02}",
                company=COMPANY,is_group=0,parent_healthcare_service_unit=ward,service_unit_type=bed_type)
            name=self.insert(key+"-admission","Inpatient Record",patient=patient,company=COMPANY,scheduled_date=nowdate(),
                medical_department=DEPARTMENT,expected_length_of_stay=1,expected_discharge=nowdate(),admission_service_unit_type=bed_type,
                primary_practitioner=self.name("staff-0-practitioner"))
            admission=frappe.get_doc("Inpatient Record",name)
            if admission.status=="Admission Scheduled":admission.admit(bed,str(now_datetime()-timedelta(hours=2)))
            share.add("Inpatient Record",name,user=nurse,read=1,write=0,share=0,notify=0)
            if not self.name(key+"-episode"):
                result=patient_episode_api.create_episode(patient,"ip:"+name,f"{MARK}出院教学疗程 {index+1:02}",stable(key+"-episode"))
                self.remember(key+"-episode","Rehab Patient Episode",result["episode"]["name"])
            admission.reload()
            if admission.status!="Discharged":admission.discharge()
            admission.reload()
            assert admission.status=="Discharged" and admission.discharge_datetime
            if not self.name(key+"-followup"):
                result=followup_api.create_plan(name,f"{MARK}出院随访草稿 {index+1:02}","【演示】出院后康复沟通教学",nowdate(),nurse,"Rehab Nurse",rules,
                    NOTE,"【演示】尚未取得实际联系授权，仅保留软件教学草稿，不发起电话或站外消息。",request_id=stable(key+"-followup"))
                self.remember(key+"-followup","Rehab Followup Plan",result["plan"]["name"])
            if index%10==9:self.commit(f"discharged-followup-{index+1}")
        self.commit("discharged_followup")

    def portal_authorizations(self):
        import csv
        from frappe.core.doctype.data_import.exporter import Exporter
        from frappe.core.doctype.data_import.importer import Importer
        from frappe.utils.file_manager import save_file
        from rehab import patient_portal_api
        from rehab.patient_portal_rules import ROLE
        accounts={index:f"rehab.portal.teaching.{index+1:03}.20261107@example.invalid" for index in range(60)}
        missing=[index for index,account in accounts.items() if not frappe.db.exists("User",account)]
        if missing:
            exporter=Exporter("User",export_fields={"User":["email","first_name","user_type","enabled","send_welcome_email"],"roles":["role"]})
            rows=list(exporter.get_csv_array())
            for index in missing:
                values=dict(email=accounts[index],first_name=f"【演示】{NAMES[(index+7)%len(NAMES)]}（患者本人教学{index+1:02}）",
                    user_type="Website User",enabled=1,send_welcome_email=0,role=ROLE)
                rows.append([values.get(field.fieldname,"") for field in exporter.fields])
            import io
            buffer=io.StringIO();csv.writer(buffer).writerows(rows)
            job=frappe.get_doc(dict(doctype="Data Import",reference_doctype="User",import_type="Insert New Records",mute_emails=1)).insert()
            attachment=save_file("rehab-labelled-portal-users-20261107.csv",buffer.getvalue().encode("utf-8"),"Data Import",job.name,is_private=1)
            job.import_file=attachment.file_url;job.save()
            self.commit("portal-user-import-created")
            Importer("User",data_import=job).import_data()
            assert all(frappe.db.exists("User",account) for account in accounts.values()),"请核对原生数据导入日志，患者本人教学账号尚未全部建立"
            self.commit("portal-users-imported")
        nurse="rehab_demo_nurse_20261025@example.invalid"
        for index,account in accounts.items():
            key=f"patient-{index}";patient=frappe.get_doc("Patient",self.name(key))
            assert patient.first_name.startswith("【演示】")
            assert not patient.user_id or patient.user_id==account
            if not patient.user_id:
                patient.user_id=account;patient.save(ignore_permissions=True)
            self.remember(key+"-portal-user","User",account)
            if not self.name(key+"-portal-access"):
                result=patient_portal_api.create_access(patient.name,COMPANY,account,nurse,str(frappe.utils.add_days(nowdate(),90)),
                    NOTE+" 原生患者与专用教学账号唯一关联；保留待本人同意状态。",stable(key+"-portal-access"),identity_confirmed=True)
                self.remember(key+"-portal-access","Rehab Patient Access",result["access"]["name"])
            grant=frappe.get_doc("Rehab Patient Access",self.name(key+"-portal-access"))
            assert grant.status=="Pending Consent" and not grant.get("consented_at")
            if index%10==9:self.commit(f"portal-authorizations-{index+1}")
        self.commit("portal_authorizations")

    def libraries(self):
        from rehab import assessment_profile_api as profiles,protocol_api,knowledge_api
        from rehab.protocol_rules import empty_defaults
        reviewer="rehab_demo_reviewer_20261025@example.invalid"
        topics=("患者检索","门诊患者筛选","住院患者筛选","床旁患者筛选","患者基本信息","就诊记录","康复疗程",
            "风险筛查","转介登记","评估任务","逐项评分","评估结果","康复目标","治疗方案","医嘱核对","临床路径",
            "多学科协作","治疗预约","排程调整","签到候诊","治疗工作站","治疗交接","护理任务","执行记录查询",
            "中医记录","运动治疗记录","言语训练记录","老年综合评估","认知训练安排","科研项目草稿","文书草稿",
            "签署状态查询","文书归档查询","质控检查","问题整改","质控规则","费用来源核对","对账申请查询",
            "收费目录查询","医保规则查询","运营分析","工作量查询","报表申请","学科项目","设备台账","维修工单",
            "设备协议草稿","随访计划","家庭训练记录","宣教资料","服务授权","量表版本","诊疗模板","专业知识",
            "人员目录","治疗组","角色菜单授权","人员资质","排班计划","排程规则")
        for index,topic in enumerate(topics):
            key=f"library-{index}"
            parameter=self.insert(key+"-parameter","Patient Assessment Parameter",assessment_parameter=f"{MARK}{topic}教学观察项")
            template=self.insert(key+"-template","Patient Assessment Template",assessment_name=f"{MARK}{topic}原创操作量表",
                assessment_description=NOTE+" 原创软件操作示例，分数仅核验录入与计算，不作临床判断。",scale_min=0,scale_max=5,
                parameters=[dict(assessment_parameter=parameter)])
            if not self.name(key+"-scoring"):
                source=profiles.template_version(template)
                result=profiles.create_profile(template,source["base_digest"],f"{MARK}{topic}教学评分规则",NOTE,
                    [dict(idx=1,parameter=parameter,description="【演示】0至5为软件录入示例，没有临床阈值或诊断含义。",
                        kind="Range",minimum=0,maximum=5,options=[])],reviewer,stable(key+"-scoring"))
                self.remember(key+"-scoring","Rehab Assessment Profile",result["profile"]["name"])
            if not self.name(key+"-protocol"):
                result=protocol_api.create_protocol(COMPANY,dict(schema="rehab-protocol-v1",title=f"{MARK}{topic}诊疗模板草稿",
                    kind="Order Set",category="【演示】软件操作教学",impairment="【演示】不含临床诊断与适应证",description=NOTE,
                    review_due_on=str(frappe.utils.add_days(nowdate(),90)),recommend_enabled=False,recommend_default=False,
                    combination="Select",business_type="Treatment",assessment_dispatch=False,treatment_dispatch=False,rule=None,
                    items=[dict(key="teaching_project",kind="Treatment",title="【演示】项目关联核对",default_selected=False,
                        therapy_type=self.name(f"therapy-{index}"),sessions_planned=1,frequency="【演示】待医师制定",clinical_notes=NOTE,
                        order_term="",defaults=empty_defaults())],reference=NOTE),stable(key+"-protocol"))
                self.remember(key+"-protocol","Rehab Protocol",result["protocol"]["name"])
            if not self.name(key+"-knowledge"):
                content=dict(schema="rehab-knowledge-v1",title=f"{MARK}{topic}操作指南",audience="Professional",
                    category="【演示】系统操作指南",impairment="",tags=["演示","软件操作",topic],summary=f"【演示】{topic}的软件操作练习，不提供临床治疗建议。",
                    blocks=[dict(key="scope",kind="Paragraph",text=NOTE),dict(key="steps",kind="Bullets",items=[
                        f"打开{topic}页面，先核对所选机构、患者和本次就诊。",
                        "使用检索与筛选查找明确标记为演示的记录；查看状态及来源，选择本人有权办理的操作。",
                        "保存后核对提示并刷新查询回显；待审核、待签章、待接口处理的记录应保留原状态。"]),
                        dict(key="feedback",kind="Paragraph",text="遇到权限、版本冲突或前置条件提示，应按提示核对来源后重试；本教学草稿不作为医院制度或临床规范。")],
                    references=[],rights_basis="Original",rights_note="【演示】本系统原创软件操作教学内容，不引用患者资料或第三方临床量表。",
                    public_access=False,review_due_on=str(frappe.utils.add_days(nowdate(),90)))
                result=knowledge_api.create_article(COMPANY,content,stable(key+"-knowledge"))
                self.remember(key+"-knowledge","Rehab Knowledge Article",result["article"]["name"])
            if index%10==9:self.commit(f"libraries-{index+1}")
        self.commit("libraries")

    def protocol_scenarios(self):
        from rehab import protocol_api
        from rehab.protocol_rules import empty_defaults
        reviewer="rehab_demo_reviewer_20261025@example.invalid"
        for index in range(60):
            key=f"protocol-scenario-{index}"
            source=protocol_api.source_result(self.name(f"teaching-actor-{index}-assessment"))
            category=f"【演示】结果映射教学 {index+1:02}"
            impairment="【演示】软件计分场景，不作临床诊断"
            if not self.name(key):
                defaults=dict(empty_defaults(),duration_min=20,duration_max=30,period_kind="Calendar",period_days=7,period_limit=3,
                    gap_minutes=5,weekdays=[0,1,2,3,4],equipment="Optional")
                value=dict(schema="rehab-protocol-v1",title=f"{MARK}评估结果匹配方案 {index+1:02}",kind="Recommendation",category=category,
                    impairment=impairment,description=NOTE+" 仅验证软件按冻结量表版本及总分匹配，不代表临床干预建议。",
                    reference=NOTE+" 原创软件功能教学配置；区间与默认值均为虚构测试值，须在临床使用前由医院另行制定。",
                    review_due_on=str(frappe.utils.add_days(nowdate(),90)),recommend_enabled=True,recommend_default=True,
                    combination="Select",business_type="Treatment",assessment_dispatch=False,treatment_dispatch=True,
                    rule=dict(template=source['assessment_template'],template_digest=source['template_digest'],minimum=source['total_score'],maximum=source['total_score']),
                    items=[dict(key="teaching_project",kind="Treatment",title=f"【演示】软件配置项目 {index+1:02}",default_selected=True,
                        therapy_type=self.name(f"therapy-{index}"),sessions_planned=3,frequency="【演示】软件教学频次",clinical_notes=NOTE,
                        order_term="Temporary",defaults=defaults)])
                result=protocol_api.create_protocol(COMPANY,value,stable(key))
                self.remember(key,"Rehab Protocol",result['protocol']['name'])
            doc=frappe.get_doc("Rehab Protocol",self.name(key))
            if doc.status=='Draft':
                protocol_api.change_protocol(doc.name,str(doc.modified),'submit',NOTE+" 提交软件匹配配置独立审核。",assigned_reviewer=reviewer)
            doc.reload()
            if doc.status=='In Review':
                with acting(reviewer):protocol_api.change_protocol(doc.name,str(doc.modified),'publish',NOTE+" 独立核对软件演示数据及原创内容；不作为临床规范。",clinical_confirmed=True,rights_confirmed=True)
            doc.reload();assert doc.status=='Published' and doc.reviewed_by==reviewer and doc.reviewed_by!=doc.created_by
            match=protocol_api.get_recommendations(source['name'],category,impairment)
            assert match['default_protocol']==doc.name and any(row['name']==doc.name for row in match['recommendations'])
            self.data['objects'][key].update(source=source['name'],category=category,impairment=impairment)
            if index%10==9:self.commit(f"protocol-scenarios-{index+1}")
        self.commit("protocol_scenarios")

    def education(self):
        from rehab import knowledge_api
        topics=("本人身份核对","门诊预约查询","住院信息核对","治疗地点查询","预约时间核对","取消预约申请",
            "改期申请","到诊签到","候诊信息查询","检查服务授权","撤回服务授权","修改联系方式申请",
            "查看训练计划","查看注意事项","反馈训练情况","反馈身体不适","联系责任团队","查询随访安排",
            "阅读随访说明","查询既往记录","查看评估预约","核对评估地点","查看评估结果","查询报告状态",
            "查看疗程目标","查询疗程进度","查看医嘱状态","查看签署状态","查看文书状态","阅读宣教资料",
            "区分草稿与发布","核对资料复审日期","区分患者与就诊","核对本次住院","查询历史住院","查看门诊记录",
            "查询床旁安排","了解暂停状态","了解恢复申请","了解疗程结束","查询出院记录","查询院后服务",
            "查看留言回执","登记沟通问题","保存操作草稿","处理输入校验提示","识别权限提示","识别版本变化提示",
            "刷新列表数据","使用姓名检索","使用日期筛选","切换结果分页","打开记录详情","返回列表",
            "退出当前账号","保护个人账号","区分演示资料","核对机构名称","核对患者姓名","联系人工服务")
        for index,topic in enumerate(topics):
            key=f"education-{index}"
            if not self.name(key):
                result=knowledge_api.create_article(COMPANY,dict(schema="rehab-knowledge-v1",title=f"{MARK}{topic}患者端操作说明",
                    audience="Education",category="【演示】患者服务操作",impairment="",tags=["演示","患者服务",topic],
                    summary=f"【演示】说明如何在软件中办理{topic}，不包含诊断、训练处方或临床治疗建议。",
                    blocks=[dict(key="scope",kind="Paragraph",text=NOTE),dict(key="steps",kind="Bullets",items=[
                        f"使用本人已获授权的账号进入患者服务，办理{topic}前核对机构、姓名和本次就诊。",
                        f"打开与{topic}对应的服务页面，核对状态、时间和负责团队；资料不一致时联系医院工作人员。",
                        "提交后查看系统提示及原记录回显；待审核或待确认表示尚未完成，不重复提交。",
                        "本条是未发布的软件操作教学草稿；出现不适或紧急情况应联系医护人员，不依赖软件留言等待处理。"] )],
                    references=[],rights_basis="Original",rights_note="【演示】原创软件操作教学文字，不引用真实患者资料。",
                    public_access=False,review_due_on=str(frappe.utils.add_days(nowdate(),90))),stable(key))
                self.remember(key,"Rehab Knowledge Article",result["article"]["name"])
            if index%10==9:self.commit(f"education-{index+1}")
        self.commit("education")

    def knowledge_media_samples(self):
        """Real private image/video bytes through native upload, never clinical claims."""
        from io import BytesIO
        from tempfile import TemporaryDirectory
        import subprocess
        from PIL import Image,ImageDraw
        from werkzeug.test import EnvironBuilder
        from rehab import knowledge_api as K
        for audience,prefix in (("Professional","library"),("Education","education")):
            for index in range(60):
                article_key=f"library-{index}-knowledge" if audience=="Professional" else f"education-{index}"
                name=self.name(article_key)
                if not name:raise RuntimeError("请先准备专业知识及宣教文字草稿")
                doc=K.get_article(name)
                keys=[f"knowledge-media-{prefix}-{index}-{kind}" for kind in ("image","video")]
                if doc["article"]["status"]!="Draft":
                    if all(self.name(key) for key in keys):continue
                    raise RuntimeError("演示素材仅允许补入清单内的未发布教学草稿")
                with TemporaryDirectory(prefix="rehab-teaching-media-") as directory:
                    root=Path(directory); image=root/"fixture.png"; video=root/"fixture.mp4"
                    picture=Image.new("RGB",(640,360),"white");pen=ImageDraw.Draw(picture)
                    for line,text in enumerate(("DEMO - SOFTWARE TEST ONLY",f"{audience} sample {index+1:02}","Fictional workflow. No patient information.","Not a clinical training instruction.")):
                        pen.text((32,48+line*55),text,fill="black",font_size=22)
                    picture.save(image,format="PNG")
                    for kind,key,path in (("image",keys[0],image),("video",keys[1],video)):
                        if self.name(key):continue
                        if kind=="video":
                            subprocess.run(["/usr/bin/ffmpeg","-nostdin","-loglevel","error","-loop","1","-i",str(image),"-t","1.2",
                                "-r","12","-an","-c:v","libx264","-pix_fmt","yuv420p","-movflags","+faststart",str(video)],check=True,timeout=30)
                        filename=f"DEMO-{audience}-{index+1:02}-software-test.{path.suffix.lstrip('.')}"
                        builder=EnvironBuilder(method="POST",data={"file":(BytesIO(path.read_bytes()),filename)})
                        previous=getattr(frappe.local,"request",None)
                        request=builder.get_request();frappe.local.request=request
                        try:
                            current=K.get_article(name)["article"]
                            uploaded=K.upload_media(name,str(current["modified"]),"Original",NOTE+" 原创软件测试色板与短视频，不用于诊疗指导。","No","",stable(key))
                        finally:
                            frappe.local.request=previous;request.close();builder.close()
                        self.remember(key,"Rehab Knowledge Media",uploaded["media"]["name"])
                        self.commit(f"knowledge-media-{prefix}-{index+1}-{kind}")
                current=K.get_article(name);content=current["content"]
                blocks=[row for row in content["blocks"] if row["key"] not in ("demo_image","demo_video")]
                blocks.extend(dict(key="demo_"+kind,kind="Media",media=self.name(key),caption=f"【演示】{audience} {index+1:02} 的原创软件素材{kind}，不包含真实患者资料，不提供临床训练指导。") for kind,key in zip(("image","video"),keys))
                if content["blocks"]!=blocks:
                    content["blocks"]=blocks
                    K.update_article(name,str(current["article"]["modified"]),content)
                self.commit(f"knowledge-media-{prefix}-{index+1}")
        self.commit("knowledge_media_samples")

    def education_actor(self,number):
        from rehab import patient_portal_api as P
        from rehab.patient_portal_rules import ROLE
        from frappe.utils.password import update_password
        key='education-portal' if number==1 else 'education-portal2'
        suffix='' if number==1 else '2'
        portal_user=f'rehab.portal.education{suffix}.20261107@example.invalid'
        credential=Path('/tmp')/(DATASET+f'-education-browser{suffix}-'+frappe.local.site+'.json')
        if not frappe.db.exists('User',portal_user):
            password=secrets.token_urlsafe(32)
            user=frappe.get_doc(dict(doctype='User',email=portal_user,first_name=f'【演示】宣教患者本人{suffix}（交互演练）',user_type='Website User',enabled=1,send_welcome_email=0,
                roles=[dict(role=ROLE)])).insert()
            update_password(user.name,password,logout_all_sessions=False)
            credential.write_text(json.dumps(dict(user=portal_user,password=password),ensure_ascii=False),encoding='utf-8');credential.chmod(0o600)
            self.commit(key+'-user')
        if not credential.exists():raise RuntimeError('专用虚构患者已有账号但无本次演练凭据；不会重设已有密码。')
        self.remember(key+'-user','User',portal_user)
        customer_group=frappe.db.get_value('Customer Group',{'is_group':0},'name');territory=frappe.db.get_value('Territory',{'is_group':0},'name')
        customer=self.insert(key+'-customer','Customer',customer_name=f'【演示】宣教闭环专用患者{suffix}',customer_type='Individual',customer_group=customer_group,territory=territory)
        patient=self.insert(key+'-patient','Patient',first_name=f'【演示】宣教闭环专用患者{suffix}',sex='Male',dob='1980-01-01',customer=customer,invite_user=0,user_id=portal_user,patient_details=NOTE)
        nurse='rehab_demo_nurse_20261025@example.invalid'
        self.permit(key+'-nurse',nurse,'Patient',patient)
        if not self.name(key+'-access'):
            access=P.create_access(patient,COMPANY,portal_user,nurse,str(frappe.utils.add_days(nowdate(),90)),NOTE+' 虚构专用账号与虚构档案的唯一关联；仅用于患者入口自动化交互演练，非真实患者授权凭证。',stable(key+'-access'),identity_confirmed=True)
            self.remember(key+'-access','Rehab Patient Access',access['access']['name'])
        self.commit(key+'-ready')

    def staff_project_mappings(self):
        """Explicit personnel/project pairs, independent of credentials and shifts."""
        from rehab import staff_project_api as S,staff_project_scope as scope
        for index in range(60):
            key=f'staff-project-mapping-{index}'
            if not self.name(key):
                therapist=self.name(f'teaching-actor-{index}')
                project=self.name(f'therapy-{index}')
                assert therapist and project,'请先建立独立教学治疗师和演示治疗项目'
                current=scope.profile(COMPANY,therapist)
                S.change_project(COMPANY,therapist,project,'allow',NOTE+' 仅演示人员项目范围维护，不代表专业资质、排班覆盖、医嘱签章或执行授权。',
                                 expected=str(current.modified) if current else None)
                self.remember(key,scope.SCOPE,scope.key(COMPANY,therapist))
            if index%10==9:self.commit('staff-project-mappings-'+str(index+1))
        self.commit('staff_project_mappings')

    def clinical_content(self):
        """Create clinical reference drafts, without approving or sending them."""
        from rehab import knowledge_api as K
        from rehab.clinical_content_samples import articles
        for index,sample in enumerate(articles(nowdate()),1):
            key=sample['key']
            if not self.name(key):
                value=K.create_article(COMPANY,sample['content'],stable(key))
                self.remember(key,'Rehab Knowledge Article',value['article']['name'])
            # Never overwrite an edited, reviewed, published or discarded sample.
            # The immutable dataset version gives future source revisions a new key.
            if index%10==0:self.commit('clinical-content-'+str(index))
        self.commit('clinical_content')

    def education_assignments(self):
        """Reviewed software-only education and unsent drafts; never consents on a patient's behalf."""
        import copy
        from rehab import knowledge_api as K,education_api as E
        self.education_actor(1);self.education_actor(2)
        for index in range(60):
            key=f'education-reviewed-{index}'
            if not self.name(key):
                original=K.get_article(self.name(f'education-{index}'));content=copy.deepcopy(original['content'])
                content['title']=content['title'].replace('患者端操作说明','患者端操作教学（审核版）')
                content['category']='【演示】患者端操作教学'
                for block in content['blocks']:
                    if block['kind']=='Bullets':block['items']=[line.replace('本条是未发布的软件操作教学草稿','本条是经独立演示审核的原创软件操作说明') for line in block['items']]
                value=K.create_article(COMPANY,content,stable(key),copy_from=original['article']['name']);name=value['article']['name'];self.remember(key,'Rehab Knowledge Article',name)
                self.commit(key+'-created')
            article=K.get_article(self.name(key))['article']
            if article['status']=='Draft':
                K.change_article(article['name'],str(article['modified']),'submit',NOTE+' 仅审核原创软件操作演示，不作为临床指南或训练处方。',assigned_reviewer='rehab_demo_reviewer_20261025@example.invalid')
                self.commit(key+'-submitted');article=K.get_article(article['name'])['article']
            if article['status']=='In Review':
                with acting('rehab_demo_reviewer_20261025@example.invalid'):
                    K.change_article(article['name'],str(article['modified']),'publish',NOTE+' 独立核对原创文字、软件测试图文视频及使用范围；无真实患者资料，不含临床处方。',rights_confirmed=True,clinical_confirmed=True)
                self.commit(key+'-reviewed')
            if not self.name(f'education-assignment-{index}'):
                result=E.create_assignment(self.name(f'patient-{index}-portal-access'),article['name'],NOTE+' 待患者本人开启服务后，由医护核对发送。',stable(f'education-assignment-{index}'))
                self.remember(f'education-assignment-{index}','Rehab Patient Education',result['record']['name'])
            self.commit(f'education-assignments-{index+1}')
        self.commit('education_assignments')
        key='education-batch-reference'
        if not self.name(key):
            content=copy.deepcopy(K.get_article(self.name('education-reviewed-0'))['content'])
            content.update(title='【演示】批量宣教发送交互核验',blocks=[dict(key='software',kind='Paragraph',text=NOTE+' 原创软件批量发送操作示例；不包含患者资料、临床处方或治疗建议。')])
            result=K.create_article(COMPANY,content,stable(key));self.remember(key,'Rehab Knowledge Article',result['article']['name']);self.commit(key+'-created')
        article=K.get_article(self.name(key))['article']
        if article['status']=='Draft':
            K.change_article(article['name'],str(article['modified']),'submit',NOTE+' 原创软件示例独立审核。',assigned_reviewer='rehab_demo_reviewer_20261025@example.invalid');self.commit(key+'-submitted')
            article=K.get_article(article['name'])['article']
        if article['status']=='In Review':
            with acting('rehab_demo_reviewer_20261025@example.invalid'):K.change_article(article['name'],str(article['modified']),'publish',NOTE+' 已核对仅为软件批量操作示例，不作为临床规范。',rights_confirmed=True,clinical_confirmed=True)
            self.commit(key+'-reviewed')

    def education_sends(self):
        """Requires an actual prior patient-portal interaction; never creates or edits consent."""
        from rehab import education_api as E
        grant=frappe.get_doc('Rehab Patient Access',self.name('education-portal-access'))
        if grant.status!='Active':raise RuntimeError('请先通过专用虚构患者账号的原生界面完成患者服务确认。')
        E.consent_for(grant)
        for index in range(60):
            key=f'education-sent-{index}'
            with acting('rehab_demo_nurse_20261025@example.invalid'):
                if not self.name(key):
                    value=E.create_assignment(grant.name,self.name(f'education-reviewed-{index}'),NOTE+' 为专用虚构患者提供软件操作教学，不作为诊疗建议。',stable(key))
                    self.remember(key,'Rehab Patient Education',value['record']['name']);self.commit(key+'-draft')
                current=E.get_assignment(self.name(key))['record']
                if current['status']=='Draft':E.change_assignment(current['name'],str(current['modified']),'send',NOTE+' 已核对专用演练账号的实际服务确认，发送到患者站内入口。',True)
            self.commit(key)
        self.commit('education_sends')

    def patient_services(self):
        from rehab import patient_home_api as home,assistant_api as assistant
        for index in range(60):
            key=f"patient-{index}"
            if not self.name(key+"-home-plan"):
                result=home.create_plan(self.name(key),self.data["objects"][key]["encounter"],f"{MARK}家庭训练沟通草稿 {index+1:02}",
                    NOTE+" 本草稿用于测试训练计划录入和医护沟通，具体训练动作、强度和适应性须经负责医师核定后填写。",
                    "【演示】频次待医师核定",NOTE+" 未确认前不发送、不执行。",nowdate(),str(frappe.utils.add_days(nowdate(),14)),stable(key+"-home-plan"))
                self.remember(key+"-home-plan","Rehab Home Training Plan",result["plan"]["name"])
            if not self.name(key+"-assistant-session"):
                result=assistant.create_session(COMPANY,"Workflow",stable(key+"-assistant-session"),title=f"{MARK}病例{index+1:02}流程操作帮助")
                self.remember(key+"-assistant-session","Rehab AI Session",result["name"])
            if index%10==9:self.commit(f"patient-services-{index+1}")
        self.commit("patient_services")

    def research(self):
        from rehab.specialty_v14_api import command
        owner="Administrator";reviewer="rehab_demo_reviewer_20261025@example.invalid"
        for account,role in ((owner,"Rehab Researcher"),(reviewer,"Rehab Research Reviewer")):
            if not frappe.db.exists("Has Role",dict(parent=account,parenttype="User",role=role)):
                frappe.get_doc("User",account).add_roles(role)
        self.commit("research-demo-roles")
        for index in range(60):
            key=f"research-project-{index}"
            if not self.name(key):
                result=command("project_save",stable(key),dict(company=COMPANY,values=dict(title=f"{MARK}科研操作项目 {index+1:02}",
                    code=f"DEMO-MENU-{index+1:03}",purpose=NOTE+" 仅测试项目草稿、成员和权限管理，不采集信号或参与人体研究。",
                    protocol=f"DEMO-DRAFT-{index+1:03}",approval_ref=f"DEMO-NOT-APPROVED-{index+1:03}",retention="Restricted",
                    members={owner:["operator"],reviewer:["reviewer"]},starts_on=nowdate(),ends_on=str(frappe.utils.add_days(nowdate(),90)))))
                self.remember(key,"Rehab Specialty Record",result["name"])
            if index%10==9:self.commit(f"research-{index+1}")
        self.commit("research")

    def screening(self):
        from rehab import screening_api
        reviewer="rehab_demo_reviewer_20261025@example.invalid"
        admissions=frappe.get_list("Inpatient Record",user=reviewer,
            filters=dict(company=COMPANY,status=["in",["Admitted","Discharge Scheduled"]]),
            fields=["name","patient"],order_by="name",limit_page_length=100)
        candidates=[row for row in admissions if frappe.db.get_value("Patient",row.patient,"first_name").startswith("【演示】")]
        diagnoses=sorted({row.diagnosis for admission in candidates for row in frappe.get_doc("Inpatient Record",admission.name).diagnosis
                          if str(row.diagnosis).startswith("【演示】")})
        assert diagnoses,"须先具备明确标记的虚构诊断字典"
        assert len(diagnoses)<=30
        for index in range(60):
            key=f"patient-{index}"
            encounter=self.data["objects"][key]["encounter"]
            if not encounter.startswith("ip:"):continue
            doc=frappe.get_doc("Inpatient Record",encounter[3:])
            assert doc.company==COMPANY and doc.patient==self.name(key)
            assert frappe.db.get_value("Patient",doc.patient,"first_name").startswith("【演示】")
            if not doc.diagnosis:
                doc.append("diagnosis",dict(diagnosis=diagnoses[index%len(diagnoses)]))
                doc.save(ignore_permissions=True)
        self.commit("screening-synthetic-source-diagnoses")
        if not self.name("screening-rule"):
            content=dict(schema="rehab-screening-v1",title=MARK+"康复接诊复核教学规则",diagnoses=diagnoses,diagnosis_mode="Any",
                age_min=None,age_max=None,admission_hours_max=None,vitals=[],vital_max_age_hours=None,risk="Review",region="Other",
                disease_group="【演示】虚构病例接诊复核",suggestion="【演示】仅产生待专业复核线索，须由经办医护核对本次来源。",
                reference=NOTE,review_due_on=str(frappe.utils.add_days(nowdate(),90)),recipient=reviewer,automatic=False)
            result=screening_api.create_rule(COMPANY,content,stable("screening-rule"))
            self.remember("screening-rule","Rehab Screening Rule",result["rule"]["name"])
            self.commit("screening-rule-draft")
        rule=frappe.get_doc("Rehab Screening Rule",self.name("screening-rule"))
        if rule.status=="Draft":
            screening_api.change_rule(rule.name,str(rule.modified),"submit",NOTE,assigned_reviewer=reviewer)
            self.commit("screening-rule-submitted")
        rule.reload()
        if rule.status=="In Review":
            with acting(reviewer):screening_api.change_rule(rule.name,str(rule.modified),"publish",NOTE,confirmed=True)
            self.commit("screening-rule-published")
        assert len(candidates)>=50,"至少需要50次明确标记的虚构在院就诊"
        for index,row in enumerate(candidates[:50]):
            key="screening-case-"+row.name
            if not self.name(key):
                result=screening_api.screen_admission(row.name,rule.name)
                self.remember(key,"Rehab Screening Case",result["case"]["name"])
            if index%10==9:self.commit(f"screening-{index+1}")
        self.commit("screening")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--site",choices=["test_rehab_adminv11_20261106","rehab.myyr.top"],required=True)
    parser.add_argument("--section",choices=["masters","patients","clinical","collaboration","paths","documents","quality_rules","quality_checks","administration","operations","directories","roster_supplement","specialty_foundation","referrals","equipment","workbench","goals","screening","libraries","research","patient_services","education","education_assignments","education_sends","clinical_content","staff_project_mappings","knowledge_media_samples","protocol_scenarios","teaching_actors","specialty_tasks","cancellation_history","discharged_followup","portal_authorizations"],required=True)
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args()
    if (args.site=="rehab.myyr.top")!=args.apply:raise RuntimeError("正式站须明确使用 --apply")
    frappe.init(args.site)
    frappe.connect()
    try:
        frappe.set_user("Administrator")
        seed=Seed(args.site)
        if args.section=="operations":
            with acting("rehab_demo_manager_20261025@example.invalid"):seed.operations()
        else:getattr(seed,{"masters":"staff"}.get(args.section,args.section))()
        print("LIVE_MENU_SEED_SECTION_OK",args.site,args.section,str(seed.path),flush=True)
    finally:frappe.destroy()


if __name__=="__main__":main()
