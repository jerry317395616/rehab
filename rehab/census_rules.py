"""Frozen whole-scope screening statistics, independent of UI page boundaries."""
from collections import Counter
from rehab.assessment_rules import digest

RUN='Rehab Screening Census'


def summarize(rows):
    # One person may have an active admission and several outpatient encounters.
    # Count each patient identifier once per dimension; distinct risks can overlap.
    patients={}
    priority={'Unconfigured':0,'NotMatched':1,'Unknown':2,'Matched':3}
    for row in rows:
        key=row['patient'];entry=patients.setdefault(key,dict(state='Unconfigured',risk=set(),regions=set(),diseases=set(),departments=set()))
        state=row['state']
        if priority.get(state,-1)>priority.get(entry['state'],-1):entry['state']=state
        entry['departments'].add(row['department'] or '未登记科室')
        for m in row['matches']:
            if m['state']=='Matched':
                entry['risk'].add(m['risk']);entry['regions'].add(m['region']);entry['diseases'].add(m['disease_group'])
    states=Counter();risk=Counter();regions=Counter();diseases=Counter();departments=Counter()
    for entry in patients.values():
        states[entry['state']]+=1
        for dest,key in ((risk,'risk'),(regions,'regions'),(diseases,'diseases'),(departments,'departments')):dest.update(entry[key])
    return dict(patients=len(patients),visits=len(rows),states=dict(states),risk=dict(risk),regions=dict(regions),diseases=dict(diseases),departments=dict(departments))


def snapshot_digest(rows,refs,summary):
    return digest(dict(rows=rows,refs=refs,summary=summary))
