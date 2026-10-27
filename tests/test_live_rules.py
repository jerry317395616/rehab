import copy
import unittest
from rehab.live_rules import content, timestamp, integer, probe_values, manifest, operation, OPERATION, live_window
from rehab.patient_portal_rules import allowed_request


def value():
    return dict(project='p', work='', title='公开课', presenter='讲师', summary='课程介绍',
        starts_at='2026-10-27 09:00:00', ends_at='2026-10-27 10:00:00', audience='Public',
        review_due_on='2027-10-27', rights_basis='Original', rights_note='自有内容', no_patient_information=True)


def info():
    return dict(format=dict(format_name='mpegts', duration='5.98'), streams=[dict(codec_type='video',codec_name='h264',width=1280,height=720),dict(codec_type='audio',codec_name='aac')])


class LiveRulesTests(unittest.TestCase):
    def test_explicit_publication(self):
        self.assertEqual(content(value())['audience'], 'Public')

    def test_whitelist_scope(self):
        v=value();v['audience']='Whitelist';self.assertEqual(content(v)['audience'],'Whitelist')

    def test_extra_fields(self):
        v=value();v['patient']='p'
        with self.assertRaises(ValueError):content(v)

    def test_patient_declaration_required(self):
        for b in (False, 'true', 1, None):
            v=value();v['no_patient_information']=b
            with self.assertRaises(ValueError):content(v)

    def test_period_and_review_dates(self):
        for k,v in [('starts_at','2026-10-28 09:00:00'),('ends_at','2026-10-28 10:00:00'),('review_due_on','2026-10-26'),('review_due_on','2031-01-01')]:
            p=value();p[k]=v
            with self.assertRaises(ValueError):content(p)

    def test_times_canonical_site_clock(self):
        for s in ('2026-1-1 01:02:03','2026-10-27T01:02:03Z','2026-10-27 09:00:00+08:00',None):
            with self.assertRaises(ValueError):timestamp(s,'time')

    def test_exact_integers(self):
        self.assertEqual(integer('0','sequence'),0)
        for n in (True, '01', -1, 7201, 1.0, '1.0', None):
            with self.assertRaises(ValueError):integer(n,'sequence')

    def test_local_ts_probe(self):
        self.assertEqual(probe_values(info())['width'],1280)

    def test_unsupported_probe(self):
        for fmt in ('hls','mov,mp4,m4a,3gp,3g2,mj2','mpegts,other'):
            p=info();p['format']['format_name']=fmt
            with self.assertRaises(ValueError):probe_values(p)

    def test_bad_duration(self):
        for n in ('nan','inf','-1','10.1','0'):
            p=info();p['format']['duration']=n
            with self.assertRaises(ValueError):probe_values(p)

    def test_codec_and_size(self):
        for k,v in [('codec_name','hevc'),('width',1921),('height',2160)]:
            p=info();p['streams'][0][k]=v
            with self.assertRaises(ValueError):probe_values(p)

    def test_no_hidden_data_stream(self):
        p=info();p['streams'].append(dict(codec_type='data',codec_name='bin_data'))
        with self.assertRaises(ValueError):probe_values(p)

    def test_safe_generated_uris(self):
        rows=[dict(name='a'*10,sequence=7,duration=6,discontinuity=False,discontinuity_before=2)]
        result=manifest(rows)
        self.assertIn('#EXT-X-MEDIA-SEQUENCE:7',result)
        self.assertIn('#EXT-X-DISCONTINUITY-SEQUENCE:2',result)
        self.assertNotIn('#EXT-X-ENDLIST',result)
        self.assertIn('/api/method/rehab.live_public.segment?name='+'a'*10,result)

    def test_complete_replay_and_discontinuity(self):
        result=manifest([dict(name='b'*10,sequence=0,duration=6,discontinuity=True,discontinuity_before=0)],True)
        self.assertIn('#EXT-X-DISCONTINUITY\n',result)
        self.assertIn('#EXT-X-PLAYLIST-TYPE:VOD',result)
        self.assertTrue(result.endswith('#EXT-X-ENDLIST\n'))

    def test_no_uri_injection(self):
        for name in ('https://example.invalid/a.ts','../a.ts','a\n#EXT-X-KEY:URI=x'):
            with self.assertRaises(ValueError):manifest([dict(name=name,sequence=0,duration=6,discontinuity=False,discontinuity_before=0)])

    def test_no_false_empty_signal(self):
        with self.assertRaises(ValueError):manifest([])

    def test_short_fragment_live_window_has_three_target_durations(self):
        rows=[dict(sequence=i,duration=2) for i in range(39,-1,-1)]
        result=live_window(rows)
        self.assertEqual(len(result),15)
        self.assertEqual([r['sequence'] for r in result],list(range(25,40)))

    def test_live_window_keeps_recent_eight_with_normal_fragment_size(self):
        result=live_window([dict(sequence=i,duration=6) for i in range(20,-1,-1)])
        self.assertEqual(len(result),8)
        self.assertEqual(result[0]['sequence'],13)

    def test_starting_feed_does_not_invent_missing_segments(self):
        self.assertEqual(live_window([dict(sequence=0,duration=2)]),[dict(sequence=0,duration=2)])

    def test_operation_is_scoped(self):
        self.assertIsNone(OPERATION.get())
        with operation('ingest'):self.assertEqual(OPERATION.get(),'ingest')
        self.assertIsNone(OPERATION.get())

    def test_patient_live_projection_only(self):
        for p in ('','v1/','v2/'):
            for m in ('catalog','course','playlist','segment'):
                self.assertTrue(allowed_request('/api/'+p+'method/rehab.live_public.'+m))
            for m in ('rehab.live_api.add_viewer','rehab.live_ingest.upload_segment','frappe.client.get'):
                self.assertFalse(allowed_request('/api/'+p+'method/'+m))
        self.assertTrue(allowed_request('/rehab-live'))


if __name__=='__main__':
    unittest.main()
