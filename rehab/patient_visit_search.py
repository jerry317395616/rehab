"""Resolve visible native visit identifiers without revealing other patients."""
from rehab import patient_center_api as P


def patients(search,company='',department='',current=False):
    result=set()
    for dt,dept in (('Inpatient Record','medical_department'),('Patient Encounter','medical_department')):
        fields={'patient','company',dept}|({'status'} if dt=='Inpatient Record' else set())
        if not P.allowed(dt,fields):continue
        filters={'name':['like',P.literal(search)]}
        if company:filters['company']=company
        if department:filters[dept]=department
        if dt=='Inpatient Record' and current:filters['status']=['in',['Admitted','Discharge Scheduled']]
        for row in P.visible_rows(dt,filters,fields=sorted(fields)):
            person=P.readable_document('Patient',row.patient)
            if not person:continue
            if current and dt=='Inpatient Record' and person.get('inpatient_record')!=row.name:continue
            result.add(row.patient)
    return result
