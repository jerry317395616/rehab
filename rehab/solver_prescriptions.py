"""Exact microsecond cumulative clinical constraints for the anonymous model."""
US=1000000
MINUTE=60*US
DAY=86400*US


def add_constraints(model,values,orders,horizon,alias,number,fields):
    if values is None:return
    if not isinstance(values,dict) or len(values)>30:raise ValueError('Invalid prescription scope')
    for key,value in values.items():
        alias(key)
        if key not in orders:raise ValueError('Unknown prescription order')
        fields(value,('schema','period_kind','period_days','period_limit','anchor_phase_days','gap_minutes','history'))
        if not isinstance(value,dict) or value.get('schema')!='rehab-prescription-model-v1':raise ValueError('Invalid clinical constraint schema')
        kind=value.get('period_kind')
        if kind not in ('Calendar','Rolling'):raise ValueError('Invalid clinical period')
        days=number(value.get('period_days'),'period days',1,366);period=days*DAY
        limit=number(value.get('period_limit'),'clinical period limit',1,10000)
        offset=number(value.get('anchor_phase_days'),'calendar phase',0,days-1)*DAY
        gap=number(value.get('gap_minutes'),'clinical gap',0,527040)*MINUTE
        history=value.get('history')
        if not isinstance(history,list) or len(history)>20000:raise ValueError('Invalid clinical history')
        gaps=[];rolling=[];calendars=[];demands=[];calendar_counts={}
        maximum=(horizon*MINUTE+offset)//period
        for i,row in enumerate(history):
            fields(row,('start_us','end_us'))
            start=number(row.get('start_us'),'clinical historical start',-10**15,10**15)
            end=number(row.get('end_us'),'clinical historical end',start+1,start+720*MINUTE)
            gaps.append(model.new_fixed_size_interval_var(start,end-start+gap,key+'_history_gap_'+str(i)))
            if kind=='Rolling':rolling.append(model.new_fixed_size_interval_var(start,period,key+'_history_window_'+str(i)))
            else:
                block=(start+offset)//period
                if 0<=block<=maximum:calendar_counts[block]=calendar_counts.get(block,0)+1
        for i,row in enumerate(orders[key]):
            start_min=row[1];duration=row[3]*MINUTE
            start=model.new_int_var(0,horizon*MINUTE,key+'_clinical_start_'+str(i));model.add(start==start_min*MINUTE)
            finish=model.new_int_var(0,horizon*MINUTE+gap,key+'_clinical_finish_'+str(i));model.add(finish==start+duration+gap)
            gaps.append(model.new_interval_var(start,duration+gap,finish,key+'_clinical_gap_'+str(i)))
            if kind=='Rolling':
                finish_window=model.new_int_var(period,horizon*MINUTE+period,key+'_window_end_'+str(i));model.add(finish_window==start+period)
                rolling.append(model.new_interval_var(start,period,finish_window,key+'_clinical_window_'+str(i)))
            else:
                block=model.new_int_var(0,maximum,key+'_calendar_block_'+str(i));model.add_division_equality(block,start+offset,period)
                end_block=model.new_int_var(1,maximum+1,key+'_calendar_end_'+str(i));model.add(end_block==block+1)
                calendars.append(model.new_interval_var(block,1,end_block,key+'_calendar_period_'+str(i)));demands.append(1)
        model.add_no_overlap(gaps)
        if kind=='Rolling':model.add_cumulative(rolling,[1]*len(rolling),limit)
        else:
            for block,count in calendar_counts.items():
                calendars.append(model.new_fixed_size_interval_var(block,1,key+'_history_calendar_'+str(block)));demands.append(count)
            model.add_cumulative(calendars,demands,limit)
