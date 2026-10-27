import unittest
from rehab.quality_auto_rules import initial, add_attachments, final_status, outcome, MAX_PDFS


def notice(key='a'):
    return {'url': 'https://wjw.xinjiang.gov.cn/hfpc/ylzl/202601/' + key * 32 + '.shtml', 'title': '康复指标通知'}


def pdf(n, key='a'):
    return {'url': 'https://wjw.xinjiang.gov.cn/hfpc/ylzl/202601/' + key * 32 + '/files/' + str(n) + '.pdf', 'title': '附件 ' + str(n)}


class QualityAutoRulesTests(unittest.TestCase):
    def test_batch_starts_from_exact_public_notices(self):
        row = notice(); state = initial([row])
        self.assertEqual(state['tasks'][0]['status'], 'Pending')
        self.assertEqual(final_status(state), 'Processing')
        with self.assertRaises(ValueError): initial([row, row])
        with self.assertRaises(ValueError): initial([{'url': 'https://evil.test/', 'title': 'fake'}])

    def test_only_same_notice_attachments_and_no_duplicate(self):
        row = notice(); state = initial([row]); add_attachments(state, row['url'], [pdf(1), pdf(1)])
        self.assertEqual(len(state['tasks']), 2)
        with self.assertRaises(ValueError): add_attachments(state, row['url'], [pdf(2, 'b')])

    def test_failure_retries_then_partial_other_work_continues(self):
        row = notice(); state = initial([row]); add_attachments(state, row['url'], [pdf(1), pdf(2)]); outcome(state['tasks'][0], True)
        for attempt in (1, 2):
            outcome(state['tasks'][1], False, 'TimeoutError'); self.assertEqual(state['tasks'][1]['status'], 'Pending')
        outcome(state['tasks'][1], False, 'TimeoutError'); self.assertEqual(state['tasks'][1]['status'], 'Failed')
        self.assertEqual(final_status(state), 'Processing'); outcome(state['tasks'][2], True, evidence='document')
        self.assertEqual(final_status(state), 'Partial'); self.assertEqual(state['tasks'][2]['evidence'], 'document')

    def test_empty_and_successful_batch_are_completed(self):
        self.assertEqual(final_status(initial([])), 'Completed')
        row = notice(); state = initial([row]); add_attachments(state, row['url'], [pdf(1)]); outcome(state['tasks'][0], True); outcome(state['tasks'][1], True, evidence='evidence')
        self.assertEqual(final_status(state), 'Completed')

    def test_committed_attempt_is_not_counted_twice(self):
        state = initial([notice()]); task = state['tasks'][0]
        task['attempts'] = 1
        outcome(task, False, 'TimeoutError', started=True)
        self.assertEqual(task['attempts'], 1)
        task['attempts'] = 3
        outcome(task, False, 'TimeoutError', started=True)
        self.assertEqual(task['status'], 'Failed')

    def test_pdf_cap_records_omissions_and_prevents_false_completion(self):
        row = notice(); state = initial([row])
        for start in range(0, MAX_PDFS + 1, 50):
            add_attachments(state, row['url'], [pdf(i) for i in range(start, min(start + 50, MAX_PDFS + 1))])
        self.assertEqual(len(state['tasks']), MAX_PDFS + 1); self.assertEqual(state['omitted'], 1)
        for task in state['tasks']: outcome(task, True)
        self.assertEqual(final_status(state), 'Partial')


if __name__ == '__main__': unittest.main()
