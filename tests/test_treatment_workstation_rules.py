import unittest
from rehab.treatment_workstation_rules import state, tab_matches, task_context_matches


class TreatmentWorkspaceRulesTest(unittest.TestCase):
    def test_receipt_does_not_mean_treatment_in_progress(self):
        self.assertEqual(state('Accepted'), ('accepted', '待执行'))
        self.assertFalse(tab_matches('Accepted', 'running'))
        self.assertFalse(tab_matches('Scheduled', 'running'))

    def test_cancelled_tasks_do_not_disappear_from_closed_history(self):
        self.assertTrue(tab_matches('Not Completed', 'unfinished'))
        self.assertTrue(tab_matches('Cancelled', 'unfinished'))
        self.assertTrue(tab_matches('Completed', 'completed'))
        self.assertFalse(tab_matches('Cancelled', 'completed'))

    def test_unknown_states_and_tabs_rejected(self):
        for status in ('In Progress', 'Billed', 'Signed'):
            with self.assertRaises(ValueError):state(status)
        with self.assertRaises(ValueError):tab_matches('Accepted', 'invalid')

    def test_bedside_entry_requires_exact_patient_company_and_visit(self):
        task = dict(patient='P', company='H')
        order = dict(name='O', patient='P', company='H', care_setting='Bedside', inpatient_record='IP')
        self.assertTrue(task_context_matches(task, order, 'P', 'ip:IP'))
        for key, value in (('patient', 'Other'), ('company', 'Other'), ('inpatient_record', 'Old'), ('care_setting', 'Inpatient')):
            with self.subTest(key=key):
                self.assertFalse(task_context_matches(task, {**order, key:value}, 'P', 'ip:IP'))
        self.assertFalse(task_context_matches(task, order, 'Other', 'ip:IP'))

    def test_outpatient_or_ambiguous_order_cannot_become_bedside(self):
        task = dict(patient='P', company='H')
        self.assertFalse(task_context_matches(task, dict(name='O', patient='P', company='H', care_setting='Outpatient', patient_encounter='PE'), 'P', 'pe:PE'))
        self.assertFalse(task_context_matches(task, None, 'P', 'ip:IP'))

    def test_selected_episode_restricts_the_actual_order(self):
        task = dict(patient='P', company='H')
        order = dict(name='O', patient='P', company='H', care_setting='Bedside', inpatient_record='IP')
        self.assertTrue(task_context_matches(task, order, 'P', 'ip:IP', ['O']))
        self.assertFalse(task_context_matches(task, order, 'P', 'ip:IP', ['DifferentOrder']))
