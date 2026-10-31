"""Factual indicator IDs, operands and units from the official 2022 annex.

Annual improvement goals are separate references, not replacement definitions.
No hospital figures, clinical defaults or claimed regulatory acceptance are seeded.
"""
VERSION='CN-NHC-REH-2022-v1'
SOURCE_PAGE='https://www.nhc.gov.cn/yzygj/c100068/202205/164e6556f6d34c33a3344fec9a2c5074.shtml'
NHC_PDF_URL='https://www.nhc.gov.cn/cms-search/downFiles/5953de87ca0c4a1ab921dc68af92c1f8.pdf'
PDF_URL='https://wjw.xinjiang.gov.cn/hfpc/ylzl/202205/109056f7f97a4a4e820dd2be44348605/files/2.%E5%BA%B7%E5%A4%8D%E5%8C%BB%E5%AD%A6%E4%B8%93%E4%B8%9A%E5%8C%BB%E7%96%97%E8%B4%A8%E9%87%8F%E6%8E%A7%E5%88%B6%E6%8C%87%E6%A0%87%EF%BC%882022%E5%B9%B4%E7%89%88%EF%BC%89.pdf'
PDF_SHA='b0e48ecd382c73cc7360fe375c95fa7f4b3a84ff71fb7eea8b0916351e02877a'
GOAL_PAGE='https://wsjk.ln.gov.cn/wsjk/zfxxgk/zc/gjjwj/2026031722341795803/index.shtml'
GOAL_URL='https://wsjk.ln.gov.cn/wsjk/zfxxgk/zc/gjjwj/2026031722341795803/2026031722335971439.pdf'
GOAL_SHA='c93286ab48d2613da04f9659713a81d1ae6ba9832826bee6e40ba0515d224a17'
VARIABLES=dict(
 beds_rehab='康复医学科同期开放床位数',beds_hospital='医院同期开放床位数',physicians='本机构注册且专门从事康复医疗的执业医师人数',nurses='康复医学科护士人数',therapists='康复医学科治疗师人数',
 inpatients='康复医学科同期住院患者总数',stroke_hospital='全院同期住院脑卒中患者数',spinal_hospital='全院同期住院脊髓损伤患者数',replacement_hospital='全院同期髋膝关节置换术后住院患者数',stroke='康复医学科同期脑卒中住院患者数',spinal='康复医学科同期脊髓损伤住院患者数',replacement='康复医学科同期髋膝置换术后住院患者数',spinal_bladder='康复医学科同期脊髓损伤神经源性膀胱患者数',
 early_stroke='生命体征和神经功能缺损稳定后48小时内首次接受康复诊疗的脑卒中患者数',early_spinal='专科处置完成后48小时内首次接受康复诊疗的脊髓损伤患者数',early_replacement='术后24小时内首次接受康复诊疗的髋膝关节置换患者数',
 adl_all='同期ADL改善的康复医学科住院患者数',adl_spinal='同期ADL改善的康复医学科脊髓损伤患者数',adl_stroke='同期ADL改善的康复医学科脑卒中患者数',
 eval_motor='同期完成运动功能评定的脑卒中患者数',eval_speech='同期完成言语功能评定的脑卒中患者数',eval_swallow='同期完成吞咽功能评定的脑卒中患者数',eval_spinal='同期完成神经损伤平面与ASIA损伤分级评定的脊髓损伤患者数',eval_joint='同期完成功能评定的髋膝置换术后患者数',
 ivg='同期接受静脉输液治疗的康复医学科住院患者数',shoulder_pain='康复医学科住院期间发生肩痛的脑卒中患者数',shoulder_prevent='同期实施肩痛预防的脑卒中患者数',urinary_infection='康复医学科住院期间发生泌尿系感染的脊髓损伤患者数',catheter='同期实施间歇性导尿的脊髓损伤神经源性膀胱患者数',vte='同期发生静脉血栓栓塞症的康复医学科住院患者数',vte_prevent='同期进行静脉血栓栓塞症规范预防的康复医学科住院患者数')


def metric(code,title,numerator,denominator,unit='%',page=1):
    return dict(code=code,title=title,numerator=numerator,denominator=denominator,unit=unit,page=page)


METRICS=[
 metric('REH-RES-01','康复医学科床位占比','beds_rehab','beds_hospital'),
 metric('REH-HR-01','康复医学科医师床配比','physicians','beds_rehab','X:1'),metric('REH-HR-02','康复医学科护士床配比','nurses','beds_rehab','X:1',2),metric('REH-HR-03','康复医学科治疗师床配比','therapists','beds_rehab','X:1',2),
 metric('REH-ER-01','脑卒中患者早期康复介入率','early_stroke','stroke_hospital',page=2),metric('REH-ER-02','脊髓损伤患者早期康复介入率','early_spinal','spinal_hospital',page=3),metric('REH-ER-03','髋膝关节置换术后患者早期康复介入率','early_replacement','replacement_hospital',page=3),
 metric('REH-ADL-01','日常生活活动能力改善率','adl_all','inpatients',page=4),metric('REH-ADL-02','脊髓损伤患者ADL改善率','adl_spinal','spinal',page=4),metric('REH-ADL-03','脑卒中患者ADL改善率','adl_stroke','stroke',page=5),
 metric('REH-EVA-01','脑卒中患者运动功能评定率','eval_motor','stroke',page=5),metric('REH-EVA-02','脑卒中患者言语功能评定率','eval_speech','stroke',page=6),metric('REH-EVA-03','脑卒中患者吞咽功能评定率','eval_swallow','stroke',page=6),metric('REH-EVA-04','脊髓损伤患者神经功能评定率','eval_spinal','spinal',page=7),metric('REH-EVA-05','髋膝置换术后患者功能评定率','eval_joint','replacement',page=8),
 metric('REH-IVG-01','住院患者静脉输液使用率','ivg','inpatients',page=8),metric('REH-AE-01','脑卒中后肩痛发生率','shoulder_pain','stroke',page=9),metric('REH-AE-02','脑卒中后肩痛预防实施率','shoulder_prevent','stroke',page=9),metric('REH-AE-03','脊髓损伤患者泌尿系感染发生率','urinary_infection','spinal',page=10),metric('REH-AE-04','脊髓损伤神经源性膀胱患者间歇性导尿实施率','catheter','spinal_bladder',page=10),metric('REH-AE-05','住院患者静脉血栓栓塞症发生率','vte','inpatients',page=11),metric('REH-AE-06','住院患者静脉血栓栓塞症规范预防率','vte_prevent','inpatients',page=11)]

SUBSETS=[('beds_rehab','beds_hospital'),('stroke','stroke_hospital'),('spinal','spinal_hospital'),('replacement','replacement_hospital'),('spinal_bladder','spinal'),('stroke','inpatients'),('spinal','inpatients'),('replacement','inpatients')]+[(m['numerator'],m['denominator']) for m in METRICS if m['unit']=='%']
