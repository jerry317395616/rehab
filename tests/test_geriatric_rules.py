import copy
import unittest
from rehab.geriatric_rules import DOMAINS, empty, normalize

class GeriatricRulesTest(unittest.TestCase):
    def complete(self):
        value=empty();value.update(assessed_at='2026-11-03 09:00:00',conclusion='人工评估结论',plan='后续计划')
        for key,_ in DOMAINS:value['domains'][key].update(state='NoConcern',note='人工核对依据')
        return value

    def test_empty_draft_never_assumes_normal(self):
        value=normalize(empty())
        self.assertTrue(all(not row['state'] for row in value['domains'].values()))
        with self.assertRaises(ValueError):normalize(value,True)

    def test_final_requires_each_domain_and_basis(self):
        value=self.complete();self.assertEqual(normalize(value,True),value)
        for key,_ in DOMAINS:
            missing=copy.deepcopy(value);missing['domains'][key]['note']=' '
            with self.assertRaises(ValueError):normalize(missing,True)
            missing=copy.deepcopy(value);missing['domains'][key]['state']=''
            with self.assertRaises(ValueError):normalize(missing,True)

    def test_uncertain_or_not_applicable_must_explain(self):
        for state in ('Unable','NotApplicable','Concern'):
            value=self.complete();value['domains']['cognition'].update(state=state,note='说明')
            self.assertEqual(normalize(value,True)['domains']['cognition']['state'],state)
        value=self.complete();value['domains']['cognition'].update(state='Unable',note='')
        with self.assertRaises(ValueError):normalize(value,True)

    def test_invalid_structure_time_and_unexpected_fields_rejected(self):
        value=self.complete();value['assessed_at']='not-a-date'
        with self.assertRaises(ValueError):normalize(value,True)
        value=self.complete();value['domains']['function']['score']=1
        with self.assertRaises(ValueError):normalize(value)
        value=self.complete();del value['domains']['mood']
        with self.assertRaises(ValueError):normalize(value)

if __name__=='__main__':unittest.main()
