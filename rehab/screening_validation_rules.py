"""Bounded, explicitly labelled screening validation samples."""
from collections import Counter
import json

MAX_SAMPLES=50
MAX_AGGREGATE_BATCHES=10
MAX_AGGREGATE_SAMPLES=500


def batch_names(value):
    if isinstance(value,str):
        if len(value)>3000:raise ValueError('验证批次列表过长。')
        try:value=json.loads(value)
        except ValueError:raise ValueError('验证批次列表格式无效。')
    if not isinstance(value,list) or not 2<=len(value)<=MAX_AGGREGATE_BATCHES:
        raise ValueError('请选择2至10个已完成审核的验证批次。')
    if any(not isinstance(x,str) or not x.strip() or len(x)>140 or any(ord(c)<32 for c in x) for x in value):
        raise ValueError('验证批次编号无效。')
    if len(set(value))!=len(value):raise ValueError('验证批次不能重复选择。')
    return sorted(value)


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


def aggregate(entries):
    """Recompute every result; count no patient or encounter more than once."""
    if not isinstance(entries,list) or not 2<=len(entries)<=MAX_AGGREGATE_BATCHES:
        raise ValueError('请选择2至10个已完成审核的验证批次。')
    identities=set();patients=set();episodes=set();samples=[];references=[];names=set()
    for entry in entries:
        if not isinstance(entry,dict):raise ValueError('验证批次内容无效。')
        name=entry.get('name');batch=entry.get('samples');refs=entry.get('labels')
        if not isinstance(name,str) or not name or name in names:raise ValueError('验证批次编号缺失或重复。')
        names.add(name)
        identity=(entry.get('company'),entry.get('rule'),entry.get('rule_digest'))
        if not all(isinstance(x,str) and x for x in identity):raise ValueError('机构或规则版本来源不完整。')
        identities.add(identity)
        if not isinstance(batch,list) or not 1<=len(batch)<=MAX_SAMPLES:raise ValueError('验证批次样本范围无效。')
        try:
            expected=[x['admission'] for x in batch]
            normalized=labels(refs,expected)
            if summarize(batch,normalized)!=entry.get('summary'):raise ValueError('验证批次计算结果不一致。')
            for item in batch:
                encounter=item['admission'];patient=item['source']['patient']
                if not isinstance(encounter,str) or not encounter or not isinstance(patient,str) or not patient:raise ValueError('患者或住院来源缺失。')
                if encounter in episodes or patient in patients:raise ValueError('所选批次包含重复患者或住院，不能合并计数。')
                episodes.add(encounter);patients.add(patient)
        except (KeyError,TypeError):raise ValueError('验证批次来源不完整。')
        samples.extend(batch);references.extend(normalized)
        if len(samples)>MAX_AGGREGATE_SAMPLES:raise ValueError('汇总样本超过500条，请分组处理。')
    if len(identities)!=1:raise ValueError('仅可汇总同一机构、同一筛查规则版本的批次。')
    return summarize(samples,references)
