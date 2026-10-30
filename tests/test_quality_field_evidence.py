import unittest
from rehab.quality_field_evidence import compare_fields, extract
from rehab.quality_form_rules import hints

def pages(*values):
    return {'total_pages':len(values),'pages':[{'page':i+1,'text':v} for i,v in enumerate(values)]}

class FieldEvidenceTests(unittest.TestCase):
    def test_original_lines_and_pages_preserved_without_creating_formula(self):
        source=pages('一、测试指标（REH-ER-01）\n分子：本期已完成患者人数',
                     '分母：本期应评估患者人数\n单位：%\n二、其他（REH-HR-01）\n说明')
        row=extract(source)['fields']['REH-ER-01']
        self.assertEqual(row['numerator']['clues'][0]['text'],'分子：本期已完成患者人数')
        self.assertEqual(row['numerator']['clues'][0]['page'],1)
        self.assertEqual(row['denominator']['clues'][0]['page'],2)
        self.assertEqual(row['unit']['clues'][0]['value'],'%')
        form=hints(source)['rows'][0]
        self.assertNotIn('numerator',form)
        self.assertEqual(form['field_clues']['denominator']['clues'][0]['page'],2)

    def test_multiple_empty_nested_or_truncated_clues_are_ambiguous(self):
        source=pages('标题（REH-ER-01）\n分子：甲\n分子：乙\n分母：\n单位：% 分子：丙')
        fields=extract(source)['fields']['REH-ER-01']
        self.assertEqual({k:v['state'] for k,v in fields.items()},dict(numerator='Ambiguous',denominator='Ambiguous',unit='Ambiguous'))
        long=extract(pages('标题（REH-ER-01）\n分子：'+'长'*600))['fields']['REH-ER-01']['numerator']
        self.assertEqual(long['state'],'Ambiguous');self.assertFalse(long['clues'][0]['complete_line'])
        many=extract(pages('标题（REH-ER-01）\n'+'\n'.join('分子：'+str(i) for i in range(12))))['fields']['REH-ER-01']['numerator']
        self.assertTrue(many['truncated']);self.assertEqual(len(many['clues']),10)

    def test_unreliable_section_never_exposes_clues(self):
        duplicate=pages('标题（REH-ER-01）\n分子：甲\n再次（REH-ER-01）\n分子：乙')
        row=extract(duplicate)['fields']['REH-ER-01']
        self.assertTrue(all(v['state']=='Unavailable' and not v['clues'] for v in row.values()))
        blank=pages('标题（REH-ER-01）\n分子：甲','','下一项（REH-HR-01）')
        self.assertEqual(extract(blank)['fields']['REH-ER-01']['numerator']['state'],'Unavailable')

    def test_comparison_only_claims_single_line_equality(self):
        left=pages('标题（REH-ER-01）\n分子：甲\n分母：乙\n单位：%')
        right=pages('标题（REH-ER-01）\n分子：甲\n分母：丙\n单位：\n单位：%')
        rows={r['key']:r for r in compare_fields(left,right,'REH-ER-01')}
        self.assertEqual(rows['numerator']['state'],'Equal')
        self.assertEqual(rows['denominator']['state'],'Changed')
        self.assertEqual(rows['unit']['state'],'Uncertain')
        self.assertEqual(rows['denominator']['right']['clues'][0]['page'],1)
        self.assertTrue(all(r['state']=='Uncertain' for r in compare_fields(left,pages('其他（REH-HR-01）'),'REH-ER-01')))
        with self.assertRaises(ValueError):compare_fields(left,right,'REH-X-99')

if __name__=='__main__':unittest.main()
