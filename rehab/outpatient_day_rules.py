"""Pure rules for separating patient, visit, appointment and service counts."""
from collections import Counter

CARE_SETTINGS=('Outpatient','Inpatient','Bedside')

def care_setting(value):
    return value if value in CARE_SETTINGS else 'Unknown'

def scheduled_patients(tasks):
    """Current visible task cohort, not a count of actual visits or services."""
    patients=set();groups={value:set() for value in (*CARE_SETTINGS,'Unknown')}
    for row in tasks:
        if row.get('status')=='Cancelled' or not row.get('patient'):continue
        patient=row['patient'];patients.add(patient)
        groups[care_setting(row.get('care_setting'))].add(patient)
    return dict(total=len(patients),by_care={k:len(v) for k,v in groups.items()},
        task_count=sum(row.get('status')!='Cancelled' for row in tasks))

def distinct_patient_count(rows):
    return len({r.get('patient') for r in rows if r.get('patient')})

def status_counts(rows):
    return dict(Counter(row.get('status') or 'Unknown' for row in rows))
