"""Frozen whole-scope screening statistics, independent of UI page boundaries."""
from collections import Counter
from rehab.assessment_rules import digest

RUN='Rehab Screening Census'


def summarize(rows):
    states=Counter();risk=Counter();regions=Counter();diseases=Counter();departments=Counter()
    for row in rows:
        states[row['state']]+=1;departments[row['department'] or '未登记科室']+=1
        matched=[m for m in row['matches'] if m['state']=='Matched']
        for name,counts in (('risk',risk),('region',regions),('disease_group',diseases)):
            for value in {m[name] for m in matched}:counts[value]+=1
    return dict(patients=len(rows),states=dict(states),risk=dict(risk),regions=dict(regions),diseases=dict(diseases),departments=dict(departments))


def snapshot_digest(rows,refs,summary):
    return digest(dict(rows=rows,refs=refs,summary=summary))
