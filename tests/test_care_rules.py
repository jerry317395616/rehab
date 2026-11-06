import unittest
from rehab.care_rules import build_schema, normalize_answers, parse_object, finite_number, csv_cell, care_operation, operation, point_writeback


class ClinicalFormRulesTests(unittest.TestCase):
    def test_blueprints_are_complete_original_recording_drafts(self):
        from rehab.care_blueprints import blueprints
        rows=blueprints()
        self.assertEqual(len(rows),12)
        self.assertEqual(len({row['id'] for row in rows}),12)
        self.assertEqual(sum(row['kind']=='TCM' for row in rows),11)
        for row in rows:
            schema=build_schema({'kind':row['kind'],'template_title':row['title'],'form_fields':row['fields']})
            self.assertTrue(schema['fields'])
            self.assertTrue(row['reference'])

    def schema(self):
        return build_schema({"kind":"TCM","template_title":"院内 TEST 表单","therapy_type":"TEST",
            "form_fields":[
                {"field_key":"f001","field_label":"测量值","value_type":"Number","is_required":1,"use_bounds":1,"minimum_value":0,"maximum_value":10,"unit":"分"},
                {"field_key":"f002","field_label":"处置","value_type":"Choice","choices":"完成\n暂停","is_required":1},
                {"field_key":"f003","field_label":"已核对","value_type":"Check","is_required":1},
                {"field_key":"f004","field_label":"选穴","value_type":"Acupoints"},
                {"field_key":"f005","field_label":"过程记录","value_type":"Text","is_required":1},
            ]})

    def complete(self):return {"f001":0,"f002":"完成","f003":0,"f004":[],"f005":"TEST"}

    def test_zero_and_false_are_answers_not_missing_values(self):
        result=normalize_answers(self.schema(),self.complete(),complete=True)
        self.assertEqual(result['f001'],'0');self.assertEqual(result['f003'],0)

    def test_empty_draft_and_required_submission_differ(self):
        self.assertTrue(all(value is None for value in normalize_answers(self.schema(),{}).values()))
        with self.assertRaisesRegex(ValueError,'测量值'):normalize_answers(self.schema(),{},complete=True)

    def test_field_version_unknown_fields_and_invalid_choices_are_rejected(self):
        for update in ({"forged":1},{"f002":"非院内选项"},{"f003":"0"},{"f003":2},
                       {"f001":11},{"f001":-1},{"f001":True},{"f005":"  "}):
            with self.subTest(update=update),self.assertRaises(ValueError):
                normalize_answers(self.schema(),{**self.complete(),**update},complete=True)

    def test_decimal_values_preserve_precision(self):
        value=normalize_answers(self.schema(),{**self.complete(),"f001":"0.1250000001"},complete=True)
        self.assertEqual(value['f001'],'0.1250000001')

    def test_non_finite_numbers_and_overflow_are_rejected(self):
        for value in ('NaN','Infinity',float('nan'),float('inf'),"1000000001",{},[]):
            with self.subTest(value=value),self.assertRaises(ValueError):finite_number(value,'数值')

    def test_acupoints_are_distinct_ids_not_raw_objects(self):
        self.assertEqual(normalize_answers(self.schema(),{"f004":["point-a","point-b"]})['f004'],['point-a','point-b'])
        for points in (['same','same'],[{}],[''],['x'*141],'point-a'):
            with self.subTest(points=points),self.assertRaises(ValueError):normalize_answers(self.schema(),{'f004':points})

    def test_confirmed_sides_write_one_point_into_single_field(self):
        chosen = [{'point': 'a', 'side': 'Left'}, {'point': 'a', 'side': 'Right'}, {'point': 'b', 'side': 'Midline'}]
        fields = self.schema()['fields']
        self.assertEqual(point_writeback(fields, {}, chosen, True), {'f004': ['a', 'b']})
        self.assertEqual(point_writeback(fields, {'f004': []}, chosen, False), {'f004': []})

    def test_multiple_fields_allow_split_selection_but_require_complete_submission(self):
        fields = self.schema()['fields'] + [{'type': 'Acupoints', 'key': 'f006'}]
        chosen = [{'point': 'a'}, {'point': 'b'}]
        self.assertEqual(point_writeback(fields, {'f004': ['a'], 'f006': ['b']}, chosen, True)['f006'], ['b'])
        with self.assertRaisesRegex(ValueError, '全部写入'):
            point_writeback(fields, {'f004': ['a']}, chosen, True)
        with self.assertRaisesRegex(ValueError, '已核对'):
            point_writeback(fields, {'f004': ['outside']}, chosen, False)

    def test_duplicate_or_unbounded_template_definitions_are_rejected(self):
        row={"field_key":"f001","field_label":"项目","value_type":"Text"}
        for fields in ([],[row]*2,[{**row,'value_type':'HTML'}],[{**row,'value_type':'Choice','choices':'重复\n重复'}],
            [{**row,'value_type':'Number','use_bounds':1,'minimum_value':10,'maximum_value':0}]):
            with self.subTest(fields=fields),self.assertRaises(ValueError):build_schema({'kind':'TCM','form_fields':fields})

    def test_json_payload_must_be_an_object(self):
        for value in ('bad','[]','null',[],True):
            with self.subTest(value=value),self.assertRaises(ValueError):parse_object(value)
        self.assertEqual(parse_object('{"f001":0}'),{'f001':0})

    def test_csv_formula_cells_cannot_execute(self):
        for value in ('=1+1',' +SUM(A1:A2)','-1','@command','\tformula'):
            self.assertTrue(csv_cell(value).startswith("'"))
        self.assertEqual(csv_cell('正常内容'),'正常内容')

    def test_clinical_capability_never_escapes_its_context(self):
        with self.assertRaises(RuntimeError):
            with care_operation('record_submit'):
                self.assertEqual(operation(),'record_submit')
                raise RuntimeError()
        self.assertIsNone(operation())
