import copy,unittest
from rehab.video_edit_rules import normalize,sources,split_clip,total_ms,SCHEMA
from rehab.video_pipeline import wrap,seconds


def timeline():
    return dict(schema=SCHEMA,title='Explicit local timeline',canvas='Landscape720',quality='Standard',rights_basis='Permission',rights_note='Synthetic test use',no_patient_information=True,clips=[dict(id='a'*16,asset='one',start_ms=500,end_ms=3500,volume_percent=100,captions=[dict(start_ms=0,end_ms=1000,text='第一个字幕'),dict(start_ms=1000,end_ms=3000,text='第二个字幕')])])


class VideoRules(unittest.TestCase):
    def test_every_field_is_explicit(self):
        v=timeline()
        for key in v:
            bad=dict(v);bad.pop(key)
            with self.subTest(key=key),self.assertRaises(ValueError):normalize(bad)

    def test_commands_and_filter_protocol_are_not_accepted(self):
        for key in ('command','filter','url','shell'):
            with self.subTest(key=key),self.assertRaises(ValueError):normalize({**timeline(),key:'unexpected'})

    def test_normalization_preserves_order_and_source_reuse(self):
        v=timeline();v['clips'].append({**copy.deepcopy(v['clips'][0]),'id':'b'*16,'start_ms':0,'end_ms':3000});result=normalize(v)
        self.assertEqual([c['id'] for c in result['clips']],['a'*16,'b'*16]);self.assertEqual(total_ms(result),6000)

    def test_duplicate_clip_identity_is_not_silently_merged(self):
        v=timeline();v['clips']*=2
        with self.assertRaises(ValueError):normalize(v)

    def test_clip_boundaries_are_integer_milliseconds(self):
        for key,value in (('start_ms',True),('start_ms',-1),('end_ms',700),('end_ms',7200001),('volume_percent',201),('volume_percent',-1)):
            v=timeline();v['clips'][0][key]=value
            with self.subTest(key=key,value=value),self.assertRaises(ValueError):normalize(v)

    def test_zero_volume_is_explicit_and_retained(self):
        v=timeline();v['clips'][0]['volume_percent']=0;self.assertEqual(normalize(v)['clips'][0]['volume_percent'],0)

    def test_unsupported_canvas_is_a_controlled_error(self):
        for canvas in ('Unknown',None,['Landscape720']):
            with self.subTest(canvas=canvas),self.assertRaises(ValueError):normalize({**timeline(),'canvas':canvas})

    def test_source_rights_and_patient_attestation_are_required(self):
        for values in ({'rights_basis':'Unknown'},{'rights_note':''},{'no_patient_information':False},{'no_patient_information':1}):
            with self.subTest(values=values),self.assertRaises(ValueError):normalize({**timeline(),**values})

    def test_timeline_duration_cannot_be_truncated_to_fit(self):
        v=timeline();v['clips'][0].update(end_ms=1200501,captions=[])
        with self.assertRaises(ValueError):normalize(v)

    def test_clip_count_is_bounded(self):
        v=timeline();v['clips']=[{**copy.deepcopy(v['clips'][0]),'id':f'{i:016x}'} for i in range(13)]
        with self.assertRaises(ValueError):normalize(v)

    def test_caption_overlap_is_rejected_but_shared_boundary_is_valid(self):
        normalize(timeline());v=timeline();v['clips'][0]['captions'][1]['start_ms']=999
        with self.assertRaises(ValueError):normalize(v)

    def test_caption_is_relative_to_its_selected_clip(self):
        v=timeline();v['clips'][0]['captions'][1]['end_ms']=3001
        with self.assertRaises(ValueError):normalize(v)

    def test_caption_expression_and_html_remain_literal_data(self):
        text='中文字幕 %{eif:1:d} <script>not code</script>';v=timeline();v['clips'][0]['captions'][0]['text']=text
        self.assertEqual(normalize(v)['clips'][0]['captions'][0]['text'],text)

    def test_caption_count_and_text_are_bounded(self):
        for change in ('long','many'):
            v=timeline()
            if change=='long':v['clips'][0]['captions'][0]['text']='字'*81
            else:v['clips'][0]['captions']*=11
            with self.subTest(change=change),self.assertRaises(ValueError):normalize(v)

    def test_unavailable_source_and_actual_end_cannot_be_invented(self):
        v=normalize(timeline());base=dict(media_kind='Video',no_patient_information=True,duration_ms=3499,rights_basis='Permission')
        for rows in ({},{'one':base},{'one':{**base,'duration_ms':4000,'media_kind':'Image'}},{'one':{**base,'duration_ms':4000,'no_patient_information':False}}):
            with self.subTest(rows=rows),self.assertRaises(ValueError):sources(v,rows)

    def test_permission_source_cannot_be_relabeled_all_original(self):
        v=normalize({**timeline(),'rights_basis':'Original'})
        with self.assertRaises(ValueError):sources(v,{'one':dict(media_kind='Video',no_patient_information=True,duration_ms=4000,rights_basis='Permission')})

    def test_source_exact_end_is_allowed(self):
        v=normalize(timeline());self.assertIs(sources(v,{'one':dict(media_kind='Video',no_patient_information=True,duration_ms=3500,rights_basis='Permission')}),v)

    def test_split_preserves_crossing_caption_without_duplication_in_one_half(self):
        clip=timeline()['clips'][0];a,b=split_clip(clip,2000,'b'*16)
        self.assertEqual((a['start_ms'],a['end_ms'],b['start_ms'],b['end_ms']),(500,2000,2000,3500))
        self.assertEqual(a['captions'][1],dict(start_ms=1000,end_ms=1500,text='第二个字幕'))
        self.assertEqual(b['captions'],[dict(start_ms=0,end_ms=1500,text='第二个字幕')])

    def test_split_exact_caption_boundary_does_not_leave_empty_cue(self):
        a,b=split_clip(timeline()['clips'][0],1500,'b'*16)
        self.assertEqual(len(a['captions']),1);self.assertEqual(len(b['captions']),1);self.assertEqual(b['captions'][0]['start_ms'],0)

    def test_split_cannot_create_too_short_clip(self):
        for at in (500,999,3001,3500):
            with self.subTest(at=at),self.assertRaises(ValueError):split_clip(timeline()['clips'][0],at,'b'*16)

    def test_chinese_wrap_does_not_execute_or_drop_expression_characters(self):
        text='中文%{1+1}<script>literal</script>';self.assertEqual(wrap(text,12).replace('\n',''),text)

    def test_millisecond_render_argument_does_not_round_to_seconds(self):
        self.assertEqual(seconds(1234),'1.234');self.assertEqual(seconds(1000),'1')


if __name__=='__main__':unittest.main()
