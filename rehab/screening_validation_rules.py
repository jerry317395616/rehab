"""Bounded, explicitly labelled screening validation samples."""
from collections import Counter
import json

MAX_SAMPLES=50


def admissions(value):
    if isinstance(value,str):
        if len(value)>10000:raise ValueError('样本列表过长。')
        try:value=json.loads(value)
        except ValueError:raise ValueError('样本列表格式无效。')
    if not isinstance(value,list) or not 1<=len(value)<=MAX_SAMPLES:
        raise ValueError('每批须选择1至50次不同住院。')
    if any(not isinstance(x,str) or not x.strip() or len(x)>140 or any(ord(c)<32 for c in x) for x in value):
        raise ValueError('住院编号无效。')
    if len(set(value))!=len(value):raise ValueError('同次住院不能重复选择。')
    return sorted(value)


def labels(value,expected):
    if not isinstance(value,list) or len(value)!=len(expected):raise ValueError('须逐项完成所有样本的参考判断。')
    result={}
    for row in value:
        if not isinstance(row,dict) or set(row)!={'admission','reference','basis'}:raise ValueError('参考判断格式无效。')
        name=row['admission'];reference=row['reference'];basis=row['basis']
        if not isinstance(name,str) or name not in expected or name in result:raise ValueError('样本编号缺失或重复。')
        if reference not in ('Needed','Not Needed','Uncertain'):raise ValueError('请选择明确的临床参考判断或无法判断。')
        if not isinstance(basis,str) or not basis.strip() or len(basis)>1000 or '\x00' in basis:raise ValueError('每个样本须填写不超过1000字的判断依据。')
        result[name]=dict(admission=name,reference=reference,basis=basis.strip())
    if set(result)!=set(expected):raise ValueError('参考判断与样本不一致。')
    return [result[n] for n in expected]


def summarize(samples, references):
    if len(samples)!=len(references) or [s['admission'] for s in samples]!=[r['admission'] for r in references]:
        raise ValueError('样本与参考判断不一致。')
    counts=Counter();counts['sample_size']=len(samples)
    for sample,reference in zip(samples,references):
        prediction=sample['match']['state'];truth=reference['reference']
        if prediction not in ('Matched','NotMatched','Unknown','Closed') or truth not in ('Needed','Not Needed','Uncertain'):
            raise ValueError('样本判断无效。')
        if prediction in ('Unknown','Closed'):counts['screening_unknown']+=1
        if truth=='Uncertain':counts['reference_uncertain']+=1
        if prediction in ('Unknown','Closed') or truth=='Uncertain':counts['excluded_from_comparison']+=1;continue
        key={('Matched','Needed'):'true_positive',('Matched','Not Needed'):'false_positive',('NotMatched','Needed'):'false_negative',('NotMatched','Not Needed'):'true_negative'}[(prediction,truth)]
        counts[key]+=1
    keys=('sample_size','true_positive','false_positive','false_negative','true_negative','screening_unknown','reference_uncertain','excluded_from_comparison')
    out={k:counts[k] for k in keys};tp=out['true_positive'];fp=out['false_positive'];fn=out['false_negative'];tn=out['true_negative']
    out['compared']=tp+fp+fn+tn
    out['sensitivity']=tp/(tp+fn) if tp+fn else None
    out['specificity']=tn/(tn+fp) if tn+fp else None
    out['positive_predictive_value']=tp/(tp+fp) if tp+fp else None
    return out
