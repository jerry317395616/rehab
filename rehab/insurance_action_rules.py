"""Clinical projections contain no financial values or free policy text."""
TYPES={'check':'Rehab Insurance Action Check','ack':'Rehab Insurance Action Ack','use':'Rehab Insurance Action Use'}
LABELS={'qualification':'岗位资质条件','department':'临床科室条件','order_total':'医嘱计划总次数条件','max_units':'数量条件','max_days':'治疗日期条件','max_amount':'费用条件','min_gap':'服务间隔条件','combination':'项目组合条件','catalog':'项目目录与场景','source':'来源完整性'}


def fingerprint(value):
    from rehab.patient_portal_rules import digest
    return digest({k:v for k,v in value.items() if k not in ('clock','facts')}|dict(day=value['clock'][:10],current=value['facts']['current'] if value['facts'] else None))


def clinical_result(value):
    result=value['result'];kinds={r['key']:r['kind'] for r in value.get('policy_content',{}).get('rules',[])};rows=[];current={r['id']:r for r in (value.get('facts') or {}).get('current',[])}
    for f in result['findings']:
        status=f['status'];kind=kinds.get(f['rule'],f['rule'])
        message='所需原始依据不完整，请联系医保核对岗位处理。' if status=='Unknown' else '触发本机构已审核的提示条件，请核对并记录实际处理说明。' if status=='Risk' and f.get('severity')=='Warn' else '触发本机构已审核的阻断条件，请联系医保核对岗位处理。' if status=='Risk' else '本项已配置条件未触发风险。'
        target=current.get(f.get('entry'));rows.append(dict(condition=LABELS.get(kind,'医保配置条件'),target=(str(target['therapy_type'])+' · '+str(target['service_at'])) if target else '本次来源',status=status,severity=f.get('severity','Block'),message=message))
    return dict(status=result['status'],findings=rows,applied_checks=result['applied_checks'],clinical_execution_authorized=False,billing_authorized=False,scope='仅本机构已审核规则及本系统来源；原生权限、CA、护理、资源、费用与额度条件仍单独校验。')
