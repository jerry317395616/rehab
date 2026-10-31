import copy,unittest
from rehab.quality_case_batch_rules import parameters,blank,extract_scales,references,admission_names
from rehab.quality_case_rules import normalize,result


def params():return dict(schema='rehab-quality-case-batch-v1',admissions=['I2','I1'],diagnosis_map='D',scale_maps=[],note='TEST actual source selection')
def source(purposes=('ADL','Motor')):return dict(name='M',version='TEST-v1',definition_digest='a'*64,definition=dict(purposes=[dict(purpose=p,reference='TEST') for p in purposes],adl=dict(direction='Higher',minimum_change=2,reference='TEST sourced change rule')))
def row(name,stage,time):return dict(name=name,stage=stage,observed_at=time,score=0)

class CaseBatchRulesTests(unittest.TestCase):
    def test_event_batch_admission_names_are_explicit_unique_and_bounded(self):
        self.assertEqual(admission_names('["I2","I1"]'),['I1','I2'])
        for invalid in (None,{},[],['I','I'],[''] ,['I'+str(i) for i in range(21)],'[invalid]'):
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):admission_names(invalid)

    def test_closed_sorted_parameters_and_bounds(self):
        self.assertEqual(parameters(params())['admissions'],['I1','I2'])
        for admissions in ([],['I']*2,['I'+str(i) for i in range(21)]):
            c=params();c['admissions']=admissions
            with self.assertRaises(ValueError):parameters(c)
        c=params();c['diagnosis_map']=''
        with self.assertRaises(ValueError):parameters(c)
    def test_duplicate_map_and_empty_note_rejected(self):
        for change in ({'scale_maps':['M','M']},{'note':''},{'extra':'bad'}):
            with self.assertRaises(ValueError):parameters({**params(),**change})
    def test_unknowns_not_converted_to_negative_and_first_not_inferred(self):
        c=normalize(blank('TEST review scope'));self.assertTrue(all(v['state']=='Unknown' for v in c['facts'].values()));self.assertTrue(all(v['state']=='Unknown' for v in c['classification'].values()));self.assertEqual(c['first_intervention']['state'],'Unknown')
    def test_unique_adl_pair_adopted_without_guessing_ambiguous_motor(self):
        c=blank('TEST');rows=[row('A','Initial','2026-10-01 10:00:00'),row('B','Final','2026-10-02 10:00:00')];warnings=extract_scales(c,[dict(source=source(),rows=rows,issues=[])])
        self.assertEqual([r['purpose'] for r in c['bindings']],['ADL','ADL']);self.assertEqual(c['assessments']['adl']['state'],'Done');self.assertEqual(c['assessments']['motor']['state'],'Unknown');self.assertTrue(warnings);self.assertEqual(c['adl']['minimum_change'],2)
        sources={name:dict(stage=stage,template='T',template_digest='fixed',score=score) for name,stage,score in [('A','Initial',0),('B','Final',2)]};self.assertTrue(result(normalize(c),sources)['adl_improved'])
    def test_multiple_initial_or_invalid_order_remains_unknown(self):
        rows=[row('A','Initial','2026-10-02 10:00:00'),row('B','Final','2026-10-01 10:00:00')]
        for values in (rows,[rows[0],dict(rows[0],name='C'),dict(rows[1],observed_at='2026-10-03 10:00:00')],rows[:1]):
            c=blank('TEST');self.assertTrue(extract_scales(c,[dict(source=source(('ADL',)),rows=values,issues=[])]));self.assertFalse(c['bindings']);self.assertEqual(c['adl']['direction'],'Unknown')
    def test_single_actual_motor_is_done_and_referenced(self):
        c=blank('TEST');extract_scales(c,[dict(source=source(('Motor',)),rows=[row('A','Initial','2026-10-01 10:00:00')],issues=[])]);self.assertEqual(c['bindings'][0]['scale_map'],'M');self.assertEqual(c['assessments']['motor']['state'],'Done')
    def test_conflicting_purpose_maps_reject_before_mutating(self):
        c=blank('TEST');a=dict(source=source(('Motor',)),rows=[],issues=[])
        with self.assertRaises(ValueError):extract_scales(c,[a,a])
        self.assertFalse(c['bindings'])
    def test_partial_neurological_purpose_is_not_complete(self):
        c=blank('TEST');extract_scales(c,[dict(source=source(('ASIA',)),rows=[row('A','Initial','2026-10-01 10:00:00')],issues=[])]);self.assertEqual(c['assessments']['spinal']['state'],'Unknown')
    def test_source_indexes_bind_actual_case_and_admission(self):
        refs=references([dict(admission='I',patient='P',company='C',department='D',case='Q')]);self.assertEqual(refs['cases'][0],dict(name='Q',admission='I',patient='P',company='C'))

    def test_v2_accepts_explicit_first_event_without_a_map(self):
        first=dict(admission='I1',kind='Assessment',name='A',occurred_at='2026-10-01 12:30:00',reference='TEST verified hospital scope')
        value={**params(),'schema':'rehab-quality-case-batch-v2','diagnosis_map':'','first_sources':[first]}
        self.assertEqual(parameters(value)['first_sources'],[first])

    def test_first_event_rejects_duplicate_foreign_unreviewed_or_invalid_sources(self):
        first=dict(admission='I1',kind='Treatment',name='S',occurred_at='2026-10-01 12:30:00',reference='TEST actual hospital scope')
        base={**params(),'schema':'rehab-quality-case-batch-v2','first_sources':[]}
        for rows in ([first,first],[{**first,'admission':'OTHER'}],[{**first,'kind':'Predicted'}],[{**first,'occurred_at':'2026-10-01'}],[{**first,'reference':''}],[{**first,'name':''}]):
            with self.subTest(rows=rows),self.assertRaises(ValueError):parameters({**base,'first_sources':rows})

    def test_first_event_indexes_retain_original_source_after_case_edit(self):
        event=dict(session='S',order='O',patient='P',company='C',department='D')
        row=dict(admission='I',patient='P',company='C',department='D',case='Q',first_refs={'interventions':[event]})
        self.assertEqual(references([row])['interventions'],[event])
        other={**row,'first_refs':{'interventions':[{**event,'order':'DIFFERENT'}]}}
        with self.assertRaises(ValueError):references([row,other])

if __name__=='__main__':unittest.main()
