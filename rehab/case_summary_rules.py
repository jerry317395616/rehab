"""Deterministic source excerpts, without inferred clinical conclusions or missing values."""
from rehab.case_note_rules import SUMMARY_FIELDS

SPECS={
 'orders':('treatment','康复医嘱',[('项目','therapy_type'),('医嘱状态','status'),('计划开始日期','start_date'),('计划结束日期','end_date'),('计划次数','sessions_planned')]),
 'plans':('treatment','治疗计划',[('计划状态','status'),('计划开始日期','start_date'),('计划总次数','total_sessions'),('计划记载完成次数','total_sessions_completed')]),
 'assessments':('assessment','康复评估',[('量表','template_name_snapshot'),('阶段','stage'),('评估状态','status'),('归档时间','submitted_at')]),
 'native_assessments':('assessment','其他评估记录',[('量表','assessment_template'),('记录评估时间','assessment_datetime')]),
 'treatments':('treatment','治疗排程',[('项目','therapy_type'),('任务状态','status'),('排定开始','starts_at'),('排定结束','ends_at')]),
 'sessions':('treatment','原生治疗记录',[('项目','therapy_type'),('记录日期','start_date'),('记录时间','start_time')]),
 'nursing':('treatment','护理任务',[('项目','therapy_type'),('护理状态','status'),('计划到期时间','due_at')]),
 'native_nursing':('treatment','其他护理记录',[('标题','title'),('护理状态','status'),('记录日期','date')]),
 'clinical_records':('treatment','专项执行记录',[('项目','therapy_type'),('记录类型','kind'),('归档状态','status')]),
 'courses':('treatment','疗程',[('项目','therapy_type'),('疗程状态','status'),('配置治疗次数','session_count'),('接续前记载完成次数','baseline_completed_count')]),
 'followups':('followup','已登记随访计划',[('计划标题','title'),('计划状态','status'),('随访类型','followup_type'),('计划起始日期','starts_on')]),
 'notes':('assessment','临床文书索引',[('文书类型','clinical_note_type'),('记录日期','posting_date')]),
}
def summary_facts(rows):
 if not isinstance(rows,list) or not 1<=len(rows)<=30:raise ValueError('请选择1至30条来源后整理。')
 sections={k:[] for k in SUMMARY_FIELDS};warnings=[]
 for row in rows:
  ref=row['source'];section=ref['section']
  if section not in SPECS or ref['scope'] not in ('patient','encounter'):raise ValueError('来源类型或范围不支持整理。')
  target,title,fields=SPECS[section];v=row['values'];lines=[f"{title} · {ref['name']} · {'本次住院' if ref['scope']=='encounter' else '患者级记录，未推定归属本次就诊'}",'来源版本：'+ref['modified']]
  for label,key in fields:
   value=v.get(key)
   if value is not None and value!='':lines.append(label+'：'+str(value))
  if section in ('assessments','native_assessments','sessions'):
   submitted=v.get('docstatus')==1 and (section!='assessments' or v.get('status')=='Completed')
   lines.append('原记录提交状态：'+('已提交' if submitted else '未确认归档，不作为已完成诊疗'))
   if not submitted:warnings.append(title+' '+ref['name']+' 未确认归档，未提取完成评分或执行结论。')
   if submitted and section=='assessments' and v.get('total_score') is not None:lines.append('记录总分：'+str(v['total_score'])+'（未作疗效解释）')
   if submitted and section=='native_assessments' and v.get('total_score_obtained') is not None:lines.append('记录得分：'+str(v['total_score_obtained'])+'（未作疗效解释）')
  if section=='nursing' and v.get('status')=='Completed' and v.get('completed_at'):lines.append('记录护理完成时间：'+str(v['completed_at']))
  if section=='clinical_records' and v.get('status')=='Submitted' and v.get('actual_end'):lines.append('记录实际结束时间：'+str(v['actual_end']))
  sections[target].append('\n'.join(lines))
 result={key:'\n\n'.join(values) for key,values in sections.items()}
 if any(len(text)>8000 for text in result.values()):raise ValueError('所选来源事实超过单段8000字，请减少来源，不返回截断内容。')
 return dict(summary=result,warnings=warnings,source_count=len(rows),notice='仅整理已选且当前可读来源的登记事实，不证明全院或本次就诊完整。排程与实际执行分别标识；目标、疗效结论和新增建议由医护填写，归档仍需逐项核对。')
