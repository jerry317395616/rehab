"""Only an own reviewed link is added; native coverage is never overwritten."""
from build_insurance_schema import f,write,common,R
rows=[dict(x,options='Draft\nPending Review\nVerified\nRejected\nWithdrawn') if x['fieldname']=='status' else x for x in common]
name='Rehab Insurance Coverage Link'
write(name,[*rows,f('patient','患者','Link','Patient',reqd=1,search_index=1),f('insurance_case','已核对资费分类','Link','Rehab Insurance Case',reqd=1),f('therapy_type','原生治疗项目','Link','Therapy Type',reqd=1,search_index=1),f('coverage','原生患者保障单','Link','Patient Insurance Coverage',reqd=1),f('billing_uom','原生计量单位','Link','UOM',reqd=1),f('currency','保障价目表币种','Link','Currency',reqd=1),f('valid_from','关联适用开始','Date',reqd=1),f('valid_to','关联适用结束','Date',reqd=1),f('reference','就诊项目、计量与币种核对依据','Small Text',reqd=1,ignore_xss_filter=1),f('family','项目关联系列',reqd=1,search_index=1),f('version','系列版本','Int',reqd=1),f('version_key','版本唯一键',unique=1,hidden=1)])
slug=name.lower().replace(' ','_');(R/slug/(slug+'.py')).write_text('from rehab.insurance_coverage_models import CoverageLinkDocument\n\nclass RehabInsuranceCoverageLink(CoverageLinkDocument):\n    pass\n',encoding='utf-8')
