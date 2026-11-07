"""Local CP-SAT protocol. Anonymous resource aliases only; no Frappe imports.

Run in a dedicated pinned OR-Tools runtime. Input never becomes shell/code, and
solver search logs are disabled. Optimality applies to the complete supplied
scope, fixed reservations and configured objective. Feasible is not optimal.
"""
import json
import re
import sys
import time

MAX_BYTES = 4 * 1024 * 1024


def number(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"Invalid {name}")
    return value


def alias(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", value):
        raise ValueError("Invalid anonymous alias")
    return value


def fields(value, allowed):
    if not isinstance(value, dict) or set(value) - set(allowed):
        raise ValueError('Unexpected protocol fields')


def solve(payload, deadline=None, *, ignore_frequency=False):
    from ortools.sat.python import cp_model
    import ortools
    if ortools.__version__ != '9.15.6755':raise ValueError('Unpinned solver runtime')
    if not isinstance(payload, dict) or payload.get('schema') != 'rehab-solver-v1':
        raise ValueError('Invalid model protocol')
    fields(payload,('schema','horizon','grid','seconds','time_weight','load_weight','staff','jobs','prescriptions','units','appointments','group_limits'))
    horizon = number(payload.get('horizon'), 'horizon', 5, 31 * 1440)
    grid = number(payload.get('grid'), 'grid', 1, 60)
    seconds = number(payload.get('seconds', 10), 'seconds', 1, 15)
    time_weight = number(payload.get('time_weight', 1), 'time weight', 0, 100)
    load_weight = number(payload.get('load_weight', 1), 'load weight', 0, 100)
    if not time_weight + load_weight:
        raise ValueError('An objective is required')
    staff = payload.get('staff'); jobs = payload.get('jobs')
    if not isinstance(staff, dict) or not 1 <= len(staff) <= 100 or not isinstance(jobs, list) or not 1 <= len(jobs) <= 100:
        raise ValueError('Invalid scheduling scope')
    for key, data in staff.items():
        alias(key)
        fields(data,('capacity','baseline'))
        if not isinstance(data, dict):raise ValueError('Invalid staff capacity')
        number(data.get('capacity'), 'capacity seconds', 1, horizon * 60)
        number(data.get('baseline'), 'baseline seconds', 0, horizon * 60)
        if data['baseline'] > data['capacity']:raise ValueError('Baseline exceeds shift capacity')
    units=payload.get('units',{})
    if not isinstance(units,dict) or len(units)>2000:raise ValueError('Invalid service-unit scope')
    model = cp_model.CpModel(); intervals = {}; terms = {key: [] for key in staff}; selected = {}; order_jobs = {}
    unit_intervals={key:[] for key in units};unit_demands={key:[] for key in units};unit_limits={};busy_count=0
    for key,data in units.items():
        alias(key);fields(data,('capacity','busy'));limit=number(data.get('capacity'),'unit capacity',1,10000);unit_limits[key]=limit
        busy=data.get('busy')
        if not isinstance(busy,list):raise ValueError('Invalid unit occupancy')
        last=0
        for i,segment in enumerate(busy):
            busy_count+=1
            if busy_count>20000 or not isinstance(segment,list) or len(segment)!=3:raise ValueError('Invalid unit occupancy')
            lo=number(segment[0],'unit start',0,horizon-1);hi=number(segment[1],'unit end',lo+1,horizon)
            demand=number(segment[2],'unit occupied capacity',1,limit)
            if lo<last:raise ValueError('Unit occupancy segments overlap')
            last=hi;unit_intervals[key].append(model.new_fixed_size_interval_var(lo,hi-lo,key+'_busy_'+str(i)));unit_demands[key].append(demand)
    appointments=payload.get('appointments',{})
    if not isinstance(appointments,dict) or len(appointments)>100:raise ValueError('Invalid appointment scope')
    appointment_choices={}
    for key,data in appointments.items():
        alias(key);fields(data,('patient','therapist','unit','start','end','order'))
        alias(data.get('patient'));therapist=alias(data.get('therapist'));unit=alias(data.get('unit'))
        if therapist not in staff or unit not in units:raise ValueError('Unknown appointment resource')
        left=number(data.get('start'),'appointment start',0,horizon-1);right=number(data.get('end'),'appointment end',left+1,horizon)
        cursor=left
        for lo,hi,demand in units[unit]['busy']:
            if hi<=cursor:continue
            if lo>cursor:break
            cursor=min(right,hi)
            if cursor==right:break
        if cursor!=right:raise ValueError('Appointment is not represented in occupied unit capacity')
        appointment_choices[key]=[]
    delays = []; choices = []; count = 0; priorities = 0; duration_sum = 0; seen_variants = set();order_patients={}
    for job in jobs:
        fields(job,('id','patient','order','duration','earliest','priority','ordinal','daily_limit','gap_days','gap_minutes','variants'))
        if not isinstance(job, dict):raise ValueError('Invalid job')
        key = alias(job.get('id')); patient = alias(job.get('patient')); order = alias(job.get('order'))
        if order_patients.setdefault(order,patient)!=patient:raise ValueError('One order cannot mix patients')
        if key in selected:raise ValueError('Duplicate job')
        duration = number(job.get('duration'), 'duration', 5, 720)
        earliest = number(job.get('earliest'), 'earliest', 0, horizon - 1)
        if earliest + duration > horizon:raise ValueError('Job extends beyond horizon')
        priority = number(job.get('priority', 1), 'priority', 1, 10)
        ordinal = number(job.get('ordinal'), 'ordinal', 1, 100)
        daily_limit = number(job.get('daily_limit', 1), 'daily limit', 1, 20)
        gap_days = number(job.get('gap_days', 0), 'gap days', 0, 30)
        gap_minutes = number(job.get('gap_minutes', 0), 'gap minutes', 0, 7 * 1440)
        variants = job.get('variants')
        if not isinstance(variants, list) or len(variants) > 2000:raise ValueError('Invalid variants')
        start = model.new_int_var(earliest, horizon - duration, key + '_start')
        day = model.new_int_var(0, 31, key + '_day'); model.add_division_equality(day, start, 1440)
        day_end = model.new_int_var(1, 32, key + '_day_end'); model.add(day_end == day + 1)
        day_interval = model.new_interval_var(day, 1, day_end, key + '_day_interval')
        selected[key] = (start, day); order_jobs.setdefault(order, []).append((ordinal, start, day, duration, daily_limit, gap_days, gap_minutes, day_interval))
        delays.append((start - earliest) * priority); priorities += priority; duration_sum += duration
        presences = []
        for variant in variants:
            count += 1
            if count > 10000 or not isinstance(variant, dict):raise ValueError('Model scope too large')
            fields(variant,('id','therapist','room','equipment','unit','starts','appointment'))
            vid = alias(variant.get('id'))
            if vid in seen_variants:raise ValueError('Duplicate variant')
            seen_variants.add(vid)
            therapist = alias(variant.get('therapist')); room = alias(variant.get('room'))
            equipment = alias(variant['equipment']) if variant.get('equipment') else None
            service_unit = alias(variant['unit']) if variant.get('unit') else None
            appointment = alias(variant['appointment']) if variant.get('appointment') else None
            if service_unit and service_unit not in units:raise ValueError('Unknown service unit')
            if therapist not in staff:raise ValueError('Unknown therapist')
            domains = variant.get('starts')
            if not isinstance(domains, list) or not 1 <= len(domains) <= 2000:raise ValueError('Invalid start domains')
            previous = -1
            for segment in domains:
                if not isinstance(segment, list) or len(segment) != 2:raise ValueError('Invalid domain segment')
                lo = number(segment[0], 'domain lower bound', earliest, horizon - duration)
                hi = number(segment[1], 'domain upper bound', lo, horizon - duration)
                if lo <= previous:raise ValueError('Overlapping domain segments')
                previous = hi
            if appointment:
                if appointment not in appointments:raise ValueError('Unknown appointment')
                source=appointments[appointment]
                if (source.get('order') not in (None,order) or source['patient']!=patient or source['therapist']!=therapist or source['unit']!=service_unit
                    or source['end']-source['start']!=duration or domains!=[[source['start'],source['start']]]):
                    raise ValueError('Appointment variant does not match its source')
            present = model.new_bool_var(vid + '_chosen'); presences.append(present)
            variable = model.new_int_var(0, horizon - duration, vid + '_start')
            model.add_linear_expression_in_domain(variable, cp_model.Domain.from_intervals(domains)).only_enforce_if(present)
            model.add_modulo_equality(0, variable, grid)
            finish = model.new_int_var(0, horizon, vid + '_end'); model.add(finish == variable + duration)
            period = model.new_optional_interval_var(variable, duration, finish, present, vid + '_interval')
            model.add(start == variable).only_enforce_if(present)
            for resource in (('patient', patient), ('therapist', therapist), ('room', room), ('equipment', equipment)):
                if resource[1]:intervals.setdefault(resource, []).append(period)
            if service_unit and not appointment:unit_intervals[service_unit].append(period);unit_demands[service_unit].append(1)
            if appointment:appointment_choices[appointment].append(present)
            else:terms[therapist].append(present * duration * 60)
            choices.append((key, vid, present, variable, duration))
        model.add_exactly_one(presences)
    for values in appointment_choices.values():model.add_exactly_one(values)
    for values in intervals.values():model.add_no_overlap(values)
    for key,values in unit_intervals.items():
        if values:model.add_cumulative(values,unit_demands[key],unit_limits[key])
    for values in order_jobs.values():
        values.sort(key=lambda row: row[0])
        if len({row[0] for row in values}) != len(values) or len({(r[4], r[5], r[6]) for r in values}) != 1:
            raise ValueError('Inconsistent order recurrence')
        if not ignore_frequency:
            for previous, following in zip(values, values[1:]):
                model.add(following[1] >= previous[1] + previous[3] + following[6])
                model.add(following[2] >= previous[2] + following[5])
            model.add_cumulative([row[7] for row in values], [1] * len(values), values[0][4])
    if not ignore_frequency:
        if __package__:
            from .solver_prescriptions import add_constraints
            from .solver_group_limits import add_group_constraints
        else:
            from solver_prescriptions import add_constraints
            from solver_group_limits import add_group_constraints
        add_constraints(model,payload.get('prescriptions'),order_jobs,horizon,alias,number,fields)
        add_group_constraints(model,payload.get('group_limits'),order_jobs,order_patients,horizon,alias,number,fields)
    utilizations = []
    for key, data in staff.items():
        load = model.new_int_var(0, data['capacity'], key + '_load')
        model.add(load == data['baseline'] + sum(terms[key]))
        utilization = model.new_int_var(0, 10000, key + '_utilization')
        model.add_division_equality(utilization, load * 10000 + data['capacity'] - 1, data['capacity'])
        utilizations.append(utilization)
    maximum = model.new_int_var(0, 10000, 'maximum_utilization'); model.add_max_equality(maximum, utilizations)
    model.minimize(time_weight * sum(delays) * 10000 + load_weight * maximum * duration_sum * priorities)
    validation = model.validate()
    if validation:raise ValueError('Invalid constraint model')
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = seconds if deadline is None else max(0, min(seconds, deadline-time.monotonic()))
    solver.parameters.num_search_workers = 2; solver.parameters.random_seed = 0; solver.parameters.log_search_progress = False
    clock = time.monotonic(); status = solver.solve(model)
    name = solver.status_name(status); result = {'schema': 'rehab-solver-result-v1', 'status': name, 'version': ortools.__version__,
        'seconds': round(time.monotonic() - clock, 4), 'jobs': len(jobs), 'variants': count, 'assignments': [], 'optimal': status == cp_model.OPTIMAL}
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        result.update(objective=solver.objective_value, best_bound=solver.best_objective_bound,
            gap=max(0.0, solver.objective_value - solver.best_objective_bound) / max(abs(solver.objective_value), 1),
            maximum_utilization=solver.value(maximum))
        result['assignments'] = [{'job': key, 'variant': vid, 'start': solver.value(start), 'end': solver.value(start) + duration}
            for key, vid, chosen, start, duration in choices if solver.boolean_value(chosen)]
        if len(result['assignments']) != len(jobs):raise ValueError('Incomplete solver result')
    return result


def solve_request(payload):
    if not isinstance(payload, dict) or 'suggest' not in payload:
        return solve(payload)
    if payload['suggest'] is not True:raise ValueError('Invalid suggestion request')
    payload = {key: value for key, value in payload.items() if key != 'suggest'}
    deadline = time.monotonic() + number(payload.get('seconds', 10), 'seconds', 1, 15)
    for appointment in payload.get('appointments', {}).values():
        alias(appointment.get('order'))
    result = solve(payload, deadline)
    if result['status'] == 'INFEASIBLE':
        if __package__:from .solver_suggestions import suggest
        else:from solver_suggestions import suggest
        result['suggestion'] = suggest(payload, solve, deadline)
    return result


def main():
    data = sys.stdin.buffer.read(MAX_BYTES + 1)
    try:
        if len(data) > MAX_BYTES:raise ValueError('Input too large')
        result = solve_request(json.loads(data))
    except (ValueError, TypeError, KeyError, ImportError) as error:
        result = {'schema': 'rehab-solver-result-v1', 'status': 'ERROR', 'error_type': type(error).__name__, 'assignments': [], 'optimal': False}
        print(json.dumps(result));return 2
    print(json.dumps(result, separators=(',', ':')));return 0


if __name__ == '__main__':sys.exit(main())
