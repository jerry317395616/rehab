"""Exact conditional shared limits, including a previously excessive baseline."""
from bisect import bisect_left
if __package__:from .solver_prescriptions import MINUTE,DAY
else:from solver_prescriptions import MINUTE,DAY

MAX_TERMS=250000


def add_group_constraints(model,values,orders,patients,horizon,alias,number,fields):
    if values is None:return
    if not isinstance(values,dict) or len(values)>100:raise ValueError('Invalid shared-limit scope')
    terms=0
    def spend():
        nonlocal terms
        terms+=1
        if terms>MAX_TERMS:raise ValueError('Shared-limit model too large')
    def var(label):spend();return model.new_bool_var('shared_'+str(terms)+'_'+label)
    def ge(expression,bound):
        if isinstance(expression,int):return expression>=bound
        b=var('ge');model.add(expression>=bound).only_enforce_if(b);model.add(expression<bound).only_enforce_if(~b);return b
    def eq(expression,bound):
        b=var('eq');model.add(expression==bound).only_enforce_if(b);model.add(expression!=bound).only_enforce_if(~b);return b
    def both(bits):
        if any(b is False for b in bits):return False
        bits=[b for b in bits if b is not True]
        if not bits:return True
        if len(bits)==1:return bits[0]
        b=var('and');model.add_bool_and(bits).only_enforce_if(b);model.add_bool_or([~v for v in bits]).only_enforce_if(~b);return b
    def any_of(bits):
        if any(b is True for b in bits):return True
        bits=[b for b in bits if b is not False]
        if not bits:return False
        if len(bits)==1:return bits[0]
        b=var('or');model.add_max_equality(b,bits);return b
    def window(start,anchor,period):return both([ge(start-anchor,0),ge(anchor+period-start,1)])
    for key,value in values.items():
        alias(key);fields(value,('schema','orders','period_kind','period_days','period_limit','anchor_phase_days','gap_minutes','active_start_us','active_end_us','review_end_us','history'))
        if value.get('schema')!='rehab-group-limits-v1':raise ValueError('Invalid shared-limit schema')
        selected=value.get('orders')
        if not isinstance(selected,list) or not 1<=len(selected)<=30 or len(selected)!=len(set(selected)):raise ValueError('Invalid shared orders')
        for name in selected:
            alias(name)
            if name not in orders:raise ValueError('Unknown shared order')
        if len({patients[name] for name in selected})!=1:raise ValueError('A shared limit cannot mix patients')
        kind=value.get('period_kind')
        if kind not in ('Calendar','Rolling'):raise ValueError('Invalid shared period')
        days=number(value.get('period_days'),'shared days',1,366);period=days*DAY
        limit=number(value.get('period_limit'),'shared count',0,10000)
        offset=number(value.get('anchor_phase_days'),'shared calendar phase',0,days-1)*DAY
        gap=number(value.get('gap_minutes'),'shared gap',0,527040)*MINUTE
        begin=number(value.get('active_start_us'),'shared activation start',-10**15,10**15)
        end=number(value.get('active_end_us'),'shared activation end',begin+1,10**15)
        reviewed=number(value.get('review_end_us'),'shared review end',-10**15,10**15)
        history=value.get('history')
        if not isinstance(history,list) or len(history)>20000:raise ValueError('Invalid shared history')
        fixed=[]
        for row in history:
            fields(row,('start_us','end_us'));a=number(row.get('start_us'),'shared historical start',-10**15,10**15);b=number(row.get('end_us'),'shared historical end',a+1,10**15);fixed.append((a,b))
        jobs=[]
        for name in selected:
            for row in orders[name]:
                start=model.new_int_var(0,horizon*MINUTE,key+'_start_'+str(len(jobs)));model.add(start==row[1]*MINUTE)
                active=both([ge(start,begin),ge(end-start,1)])
                model.add(start<reviewed).only_enforce_if(active)
                jobs.append((start,row[3]*MINUTE,active))
        # A source interval can be long and cover a later one; checking only
        # adjacent starts would miss such overlap. Check every proposed pair.
        for i,(start,duration,active) in enumerate(jobs):
            for a,b in fixed:model.add_bool_or([ge(start,b+gap),ge(a-start,duration+gap)]).only_enforce_if(active)
            for other,other_duration,other_active in jobs[i+1:]:
                model.add_bool_or([ge(start-other,other_duration+gap),ge(other-start,duration+gap)]).only_enforce_if(any_of([active,other_active]))
        starts=sorted(a for a,b in fixed)
        if kind=='Calendar':
            for block in range((horizon*MINUTE+offset)//period+1):
                bits=[];active_bits=[]
                for start,duration,active in jobs:
                    in_block=both([ge(start+offset,block*period),ge((block+1)*period-start-offset,1)])
                    bits.append(in_block);active_bits.append(both([active,in_block]))
                count=bisect_left(starts,(block+1)*period-offset)-bisect_left(starts,block*period-offset)
                model.add(sum(bits)+count<=limit).only_enforce_if(any_of(active_bits))
        else:
            # Every violating half-open window has an event as its left edge.
            # Fixed-only excessive windows are retained but do not activate a
            # restriction until a proposed applicable service is inside them.
            for anchor in sorted(set(starts)):
                if anchor+period<=0 or anchor>=horizon*MINUTE:continue
                bits=[window(start,anchor,period) for start,duration,active in jobs]
                active_bits=[both([active,bit]) for (_,_,active),bit in zip(jobs,bits)]
                count=bisect_left(starts,anchor+period)-bisect_left(starts,anchor)
                model.add(sum(bits)+count<=limit).only_enforce_if(any_of(active_bits))
            for anchor,duration,anchor_active in jobs:
                bits=[window(start,anchor,period) for start,duration,active in jobs]
                active_bits=[both([active,bit]) for (_,_,active),bit in zip(jobs,bits)]
                historical=[window(a,anchor,period) for a in starts]
                model.add(sum(bits)+sum(historical)<=limit).only_enforce_if(any_of(active_bits))
