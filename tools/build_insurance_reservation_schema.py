"""Only two new own DocTypes; importing this generator never rewrites old schemas."""
from pathlib import Path
import json
R=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
def f(name,label,kind='Data',options=None,**kw):return dict(fieldname=name,label=label,fieldtype=kind,read_only=1,**({'options':options} if options else {}),**kw)
def write(name,fields,base):
    slug=name.lower().replace(' ','_');p=R/slug;p.mkdir(exist_ok=True)
    (p/'__init__.py').touch();(p/(slug+'.py')).write_text('from rehab.insurance_reservation_models import '+base+'\n\nclass '+name.replace(' ','')+'('+base+'):\n    pass\n',encoding='utf-8')
    d=dict(doctype='DocType',name=name,module='Rehab',custom=0,engine='InnoDB',autoname='hash',track_changes=1,allow_rename=0,field_order=[r['fieldname'] for r in fields],fields=fields,permissions=[])
    (p/(slug+'.json')).write_text(json.dumps(d,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
write('Rehab Insurance Reservation',[f('task','实际治疗任务',reqd=1,unique=1),f('company','机构','Link','Company',reqd=1),f('patient','患者','Link','Patient',reqd=1),f('rehab_order','康复医嘱',reqd=1),f('insurance_case','已核对本次就诊分类',reqd=1),f('coverage_link','已核对项目保障关联',reqd=1),f('coverage','共享保障池',reqd=1,search_index=1),f('qty','精确预留数量',reqd=1),f('coverage_amount','精确预留医保金额',reqd=1),f('currency','冻结币种',reqd=1),f('billing_uom','冻结原生单位',reqd=1),f('status','实际预留状态','Select','Held\nSettled\nReleased',reqd=1,search_index=1),f('revision','状态版本','Int',reqd=1),f('created_by','本次预留人','Link','User',reqd=1),f('created_at','本次预留时间','Datetime',reqd=1),f('invoice','已结转原生发票'),f('invoice_line','已结转原生明细'),f('content_json','冻结任务与来源','Code','JSON',reqd=1),f('content_digest','冻结依据摘要',reqd=1),f('state_digest','当前状态摘要',reqd=1)],'ReservationDocument')
write('Rehab Insurance Reservation Event',[f('reservation','实际预留记录',reqd=1,search_index=1),f('task','实际治疗任务',reqd=1,search_index=1),f('company','机构','Link','Company',reqd=1),f('patient','患者','Link','Patient',reqd=1),f('action','实际状态转换','Select','Hold\nRelease\nSettle\nRestore',reqd=1),f('revision','实际状态版本','Int',reqd=1),f('event_key','预留版本唯一键',reqd=1,unique=1),f('actor','实际操作人','Link','User',reqd=1),f('event_time','实际操作时间','Datetime',reqd=1),f('payload_json','冻结转换回执','Code','JSON',reqd=1),f('payload_digest','回执摘要',reqd=1)],'ReservationEventDocument')
print('TWO_OWN_RESERVATION_TYPES_GENERATED')
