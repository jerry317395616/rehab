import copy,json,unittest
from datetime import date,datetime,timedelta
from rehab.prescription_rules import normalize,canonical,safety_error,interval_error,validate_occurrences,execution_schema_error
from rehab.prescription_rules import project_duration, saved_duration
from rehab.state import CURRENT_CONTENT_SCHEMA,authorization_error,content_digest


def prescription(**changes):
    value={'schema':'rehab-prescription-v1','duration_min':10,'duration_max':60,'period_kind':'Calendar','period_days':1,'period_limit':2,
        'gap_minutes':15,'weekdays':list(range(7)),'equipment':'Optional','risk':{'disposition':'Clear','assessed_at':'2026-10-25 07:00:00',
            'checks':[{'key':'test_review','label':'TEST clinician verification','result':'Clear','finding':''}],'precautions':''}}
    value.update(changes);return value


class StructuredPrescriptionTests(unittest.TestCase):
    def test_optional_execution_role_is_part_of_the_signed_prescription(self):
        old = canonical(prescription())
        self.assertNotIn("execution_role", normalize(old))
        special = canonical(prescription(execution_role="Rehab Physician"))
        self.assertEqual(normalize(special)["execution_role"], "Rehab Physician")
        self.assertNotEqual(
            content_digest(dict(content_schema=CURRENT_CONTENT_SCHEMA, prescription_json=old)),
            content_digest(dict(content_schema=CURRENT_CONTENT_SCHEMA, prescription_json=special)),
        )
        with self.assertRaises(ValueError):
            canonical(prescription(execution_role="System Manager"))

    def test_appointment_duration_is_canonical_without_rewriting_legacy_content(self):
        legacy = canonical(prescription())
        self.assertNotIn('planned_duration', json.loads(legacy))
        self.assertEqual(canonical(legacy), legacy)
        self.assertIsNone(saved_duration(json.loads(legacy)))
        self.assertEqual(saved_duration(normalize(prescription(duration_min=30, duration_max=30))), 30)
        current = canonical(prescription(planned_duration=30))
        self.assertEqual(saved_duration(normalize(current)), 30)
        self.assertEqual(canonical(current), current)
        for invalid in (None, True, 9, 61):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize(prescription(planned_duration=invalid))

    def test_project_can_define_a_fixed_time_or_a_complete_range(self):
        self.assertEqual(project_duration(30, 0, 0), dict(planned_duration=30, duration_min=30, duration_max=30))
        self.assertEqual(project_duration(30, 20, 40), dict(planned_duration=30, duration_min=20, duration_max=40))
        for values in ((30, 20, 0), (30, 0, 40), (30, 40, 20), (30, 40, 50), (721, 0, 0)):
            with self.subTest(values=values), self.assertRaises(ValueError):
                project_duration(*values)

    def test_specialty_scope_is_signed_and_legacy_schema_stays_canonical(self):
        legacy = prescription()
        self.assertNotIn('specialty', normalize(legacy))
        value = prescription(schema='rehab-prescription-v2', specialty={
            'points': [{'point': 'TEST-B', 'side': 'Right'}, {'point': 'TEST-A', 'side': 'Left'}],
            'device_modes': [{'resource': 'TEST-EQUIPMENT', 'mode': 'TEST-MODE'}],
            'vr_scenes': [{'scene': 'TEST-SCENE', 'difficulty': 'TEST-LEVEL'}],
        })
        self.assertEqual(canonical(value), canonical(json.loads(canonical(value))))
        self.assertNotEqual(canonical(value), canonical(legacy))
        self.assertEqual(normalize(value)['specialty']['points'][0]['point'], 'TEST-A')

    def test_specialty_scope_rejects_missing_side_and_duplicate_device_mode(self):
        empty = {'points': [], 'device_modes': [], 'vr_scenes': []}
        for change in ({'points': [{'point': 'TEST-POINT', 'side': 'Unspecified'}]},
                       {'device_modes': [{'resource': 'TEST-DEVICE', 'mode': 'TEST-MODE'}] * 2}):
            with self.assertRaises(ValueError):
                normalize(prescription(schema='rehab-prescription-v2', specialty=dict(empty, **change)))
        with self.assertRaises(ValueError):
            normalize(prescription(specialty=empty))

    def row(self,start,duration=30,key='a',**values):
        start=datetime.fromisoformat(start)
        return dict(key=key,start=start,end=start+timedelta(minutes=duration),**values)

    def test_normalization_is_canonical_and_never_interprets_prose(self):
        value=prescription();value['weekdays']=[6,0,0]
        first=canonical(value);self.assertEqual(first,canonical(json.loads(first)));self.assertEqual(normalize(value)['weekdays'],[0,6])
        with self.assertRaises(ValueError):normalize('每日两次')

    def test_unknown_fields_and_malformed_payload_are_rejected(self):
        for value in (None,'not JSON',{},prescription(patient_name='unexpected')):
            with self.subTest(value=value),self.assertRaises(ValueError):normalize(value)

    def test_times_limits_and_boolean_numbers_fail_closed(self):
        for change in ({'duration_min':True},{'duration_min':0},{'duration_min':61},{'period_days':0},{'period_limit':-1},{'gap_minutes':-1},{'weekdays':[]},{'equipment':'unknown'},{'period_kind':'unknown'}):
            with self.subTest(change=change),self.assertRaises(ValueError):normalize(prescription(**change))

    def test_risk_review_is_required_and_duplicate_check_keys_rejected(self):
        value=prescription();value['risk']['checks']=[]
        with self.assertRaises(ValueError):normalize(value)
        value=prescription();value['risk']['checks']*=2
        with self.assertRaises(ValueError):normalize(value)

    def test_unknown_and_contraindicated_findings_cannot_be_declared_clear(self):
        for outcome in ('Unknown','Contraindicated'):
            value=prescription();value['risk']['checks'][0].update(result=outcome,finding='TEST unresolved')
            with self.assertRaises(ValueError):normalize(value)
            value['risk']['disposition']='Do Not Treat';self.assertIsNotNone(safety_error(normalize(value)))

    def test_precautions_require_explicit_response_and_safe_disposition(self):
        value=prescription();value['risk']['checks'][0].update(result='Precaution',finding='TEST documented finding')
        with self.assertRaises(ValueError):normalize(value)
        value['risk'].update(disposition='Precautions',precautions='TEST clinician response')
        self.assertIsNone(safety_error(normalize(value)))

    def test_future_review_and_zoned_timestamps_are_rejected(self):
        value=normalize(prescription());self.assertIsNotNone(safety_error(value,datetime(2026,10,25,6)))
        value=prescription();value['risk']['assessed_at']+='Z'
        with self.assertRaises(ValueError):normalize(value)

    def test_duration_range_and_equipment_requirements_cannot_be_loosened(self):
        value=normalize(prescription(equipment='Required'));a=datetime(2026,10,25,9)
        self.assertIsNotNone(interval_error(value,a,a+timedelta(minutes=61)))
        self.assertIsNotNone(interval_error(value,a,a+timedelta(minutes=9)))
        self.assertIsNotNone(interval_error(value,a,a+timedelta(minutes=30),False))
        self.assertIsNone(interval_error(value,a,a+timedelta(minutes=30),True))

    def test_weekday_and_observation_time_constraints_are_enforced(self):
        value=normalize(prescription(weekdays=[0]));a=datetime(2026,10,25,9)
        self.assertIsNotNone(interval_error(value,a,a+timedelta(minutes=30)))
        value=normalize(prescription());a=datetime(2026,10,25,6)
        self.assertIsNotNone(interval_error(value,a,a+timedelta(minutes=30)))

    def test_calendar_periods_use_signed_start_anchor(self):
        value=normalize(prescription(period_days=3,period_limit=1,gap_minutes=0))
        rows=[self.row('2026-10-25 08:00'),self.row('2026-10-27 08:00',key='b')]
        with self.assertRaises(ValueError):validate_occurrences(value,rows,date(2026,10,25))
        rows[-1]=self.row('2026-10-28 08:00',key='b');validate_occurrences(value,rows,date(2026,10,25))

    def test_rolling_periods_span_midnight_and_allow_exact_boundary(self):
        value=normalize(prescription(period_kind='Rolling',period_limit=1,gap_minutes=0))
        rows=[self.row('2026-10-25 23:00'),self.row('2026-10-26 00:00',key='b')]
        with self.assertRaises(ValueError):validate_occurrences(value,rows,date(2026,10,25))
        rows[-1]=self.row('2026-10-26 23:00',key='b');validate_occurrences(value,rows,date(2026,10,25))

    def test_rolling_microseconds_are_not_rounded_away(self):
        value=normalize(prescription(period_kind='Rolling',period_limit=1,gap_minutes=0))
        rows=[self.row('2026-10-25 08:00:00.000001'),self.row('2026-10-26 08:00:00',key='b')]
        with self.assertRaises(ValueError):validate_occurrences(value,rows,date(2026,10,25))

    def test_gap_uses_previous_end_and_is_half_open(self):
        value=normalize(prescription(period_limit=10));rows=[self.row('2026-10-25 08:00'),self.row('2026-10-25 08:44',key='b')]
        with self.assertRaises(ValueError):validate_occurrences(value,rows,date(2026,10,25))
        rows[-1]=self.row('2026-10-25 08:45',key='b');validate_occurrences(value,rows,date(2026,10,25))

    def test_joint_reserved_and_actual_count_cannot_exceed_total(self):
        value=normalize(prescription(period_limit=10,gap_minutes=0));rows=[self.row('2026-10-25 08:00'),self.row('2026-10-25 09:00',key='b')]
        with self.assertRaises(ValueError):validate_occurrences(value,rows,date(2026,10,25),total=1)

    def test_v3_hash_covers_all_prescription_constraints(self):
        order={'content_schema':CURRENT_CONTENT_SCHEMA,'prescription_json':canonical(prescription()),'status':'Authorized','clinical_reviewer':'test',
            'reviewed_by':'test','signed_by':'test','submitted_at':'2026-10-25','reviewed_at':'2026-10-25','signed_at':'2026-10-25',
            'signature_verified':1,'signature_provider':'unit-test-only','signature_reference':'synthetic'}
        order['order_digest']=content_digest(order);self.assertIsNone(authorization_error(order))
        for key,value in (('period_limit',3),('gap_minutes',0),('equipment','Required')):
            changed=dict(order);payload=json.loads(order['prescription_json']);payload[key]=value;changed['prescription_json']=canonical(payload)
            self.assertIsNotNone(authorization_error(changed))

    def test_v3_cannot_authorize_missing_or_noncanonical_constraints(self):
        order={'content_schema':CURRENT_CONTENT_SCHEMA,'status':'Authorized'}
        self.assertIsNotNone(authorization_error(order))
        order['prescription_json']=json.dumps(prescription());self.assertIsNotNone(authorization_error(order))

    def test_historical_hash_compatibility_does_not_authorize_new_unstructured_execution(self):
        for schema in (None,'rehab-order-v1','rehab-order-v2'):
            self.assertIsNotNone(execution_schema_error({'content_schema':schema}))
        self.assertIsNone(execution_schema_error({'content_schema':CURRENT_CONTENT_SCHEMA}))

    def test_previous_structured_signature_stays_valid_but_cannot_gain_unsigned_encounter(self):
        import hashlib
        from rehab.state import CONTENT_FIELDS_V3
        order={'content_schema':'rehab-order-v3','prescription_json':canonical(prescription()),'status':'Authorized',
            'clinical_reviewer':'test','reviewed_by':'test','signed_by':'test','submitted_at':'2026-10-25',
            'reviewed_at':'2026-10-25','signed_at':'2026-10-25','signature_verified':1,
            'signature_provider':'unit-test-only','signature_reference':'synthetic'}
        payload={key:str(order.get(key) or '') for key in CONTENT_FIELDS_V3}
        payload.update(order_name='',schema_version='rehab-order-v3')
        expected=hashlib.sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        self.assertEqual(content_digest(order),expected)
        order['order_digest']=expected
        self.assertIsNone(authorization_error(order))
        self.assertIsNone(execution_schema_error(order))
        order['patient_encounter']='unverified-visit'
        self.assertIsNotNone(authorization_error(order))

    def test_new_signature_freezes_outpatient_encounter(self):
        order={'content_schema':CURRENT_CONTENT_SCHEMA,'prescription_json':canonical(prescription()),'status':'Authorized',
            'care_setting':'Outpatient','patient_encounter':'visit-a','clinical_reviewer':'test','reviewed_by':'test',
            'signed_by':'test','submitted_at':'2026-10-25','reviewed_at':'2026-10-25','signed_at':'2026-10-25',
            'signature_verified':1,'signature_provider':'unit-test-only','signature_reference':'synthetic'}
        order['order_digest']=content_digest(order)
        self.assertIsNone(authorization_error(order))
        for changes in ({'patient_encounter':'visit-b'},{'care_setting':'Bedside'},{'inpatient_record':'stay'}):
            self.assertIsNotNone(authorization_error({**order,**changes}))
