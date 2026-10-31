"""Only changes that can affect the current screening projection trigger a hint."""

FIELDS = {
    'Inpatient Record': ('name','patient','company','medical_department','status','docstatus','admitted_datetime'),
    'Patient': ('inpatient_record','patient_name','dob'),
    'Vital Signs': ('inpatient_record','patient','company','docstatus','signs_date','signs_time',
                    'temperature','pulse','respiratory_rate','bp_systolic','bp_diastolic'),
}


def fingerprint(doctype, doc):
    if doctype not in FIELDS:
        raise ValueError('unsupported screening source')
    if doc is None or (doctype == 'Vital Signs' and int(doc.get('docstatus') or 0) != 1):
        return None
    values=tuple(str(doc.get(field) if doc.get(field) is not None else '') for field in FIELDS[doctype])
    if doctype=='Inpatient Record':
        diagnoses=tuple(sorted({str(row.get('diagnosis')) for row in (doc.get('diagnosis') or []) if row.get('diagnosis')}))
        values += (diagnoses,)
    return values


def admissions(doctype, before, after):
    if doctype not in FIELDS:
        raise ValueError('unsupported screening source')
    if before==after:
        return ()
    # The first field is the admission identity in each source type.
    return tuple(sorted({value[0] for value in (before,after) if value and value[0]}))
