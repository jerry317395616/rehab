"""Synthetic directory imports; these are not Xi'an codes, policies or rates."""
import csv
import io
import unittest
from rehab.insurance_import_rules import columns,template,parse_catalog_csv,combine_catalog,MAX_BYTES

V1='rehab-insurance-policy-v1'
V2='rehab-insurance-policy-v2'


def sample(**changes):
    row=dict(key='test_a',therapy_type='TEST_THERAPY',item_code='TEST_ITEM',code_system='TEST_SYSTEM',code_value='TEST_CODE_RECORD',unit='TEST_UNIT',unit_basis='每次服务',units_per_basis='1',care_settings='门诊;住院',source_uom='TEST_UOM')
    row.update(changes);return row


def content(rows=None,schema=V2,headers=None):
    fields=columns(schema);headers=headers or [title for title,_ in fields];lookup=dict(fields)
    out=io.StringIO(newline='');writer=csv.writer(out);writer.writerow(headers)
    for row in rows if rows is not None else [sample()]:writer.writerow([row.get(lookup.get(title,title),'') for title in headers])
    return out.getvalue()


class CatalogImportContracts(unittest.TestCase):
    def test_empty_template_has_only_declared_headers_and_no_policy_values(self):
        for schema in (V1,V2):
            self.assertEqual(list(csv.reader(io.StringIO(template(schema)))),[[k for k,_ in columns(schema)]])
            self.assertRaises(ValueError,parse_catalog_csv,template(schema),schema)

    def test_bom_reordered_headers_crlf_and_normalized_exact_decimal(self):
        headers=[k for k,_ in reversed(columns(V2))]
        rows=parse_catalog_csv('\ufeff'+content([sample(units_per_basis='0.100000000000')],headers=headers),V2)
        self.assertEqual(rows[0]['units_per_basis'],'0.1');self.assertEqual(rows[0]['care_settings'],['Outpatient','Inpatient']);self.assertEqual(rows[0]['unit_basis'],'Session')

    def test_native_record_ids_and_leading_code_zeros_are_literal(self):
        row=parse_catalog_csv(content([sample(code_value='000123',unit='TEST,quoted\nline',item_code='=TEST_LITERAL')]),V2)[0]
        self.assertEqual(row['code_value'],'000123');self.assertEqual(row['item_code'],'=TEST_LITERAL');self.assertEqual(row['unit'],'TEST,quoted\nline')

    def test_v1_and_v2_columns_do_not_mix(self):
        self.assertNotIn('source_uom',parse_catalog_csv(content(schema=V1),V1)[0])
        self.assertRaises(ValueError,parse_catalog_csv,content(schema=V1),V2)
        self.assertRaises(ValueError,parse_catalog_csv,content(),V1)
        self.assertRaises(ValueError,template,'guess')

    def test_headers_reject_extra_price_missing_and_duplicate_columns(self):
        headers=[k for k,_ in columns(V2)]
        for values in (headers+['报销比例'],headers[:-1],headers[:-1]+[headers[0]]):
            with self.subTest(headers=values):self.assertRaises(ValueError,parse_catalog_csv,content(headers=values),V2)

    def test_bad_quoting_extra_values_and_blank_internal_rows_rejected(self):
        for value in (content()+'\n',content()+'extra,row\r\n',template(V2)+'"unfinished',template(V2)+'"a"unexpected,rest'):
            self.assertRaises(ValueError,parse_catalog_csv,value,V2)

    def test_errors_identify_physical_csv_line(self):
        with self.assertRaisesRegex(ValueError,'第2行'):parse_catalog_csv(content([sample(units_per_basis='NaN')]),V2)

    def test_ambiguous_mapping_and_duplicate_keys_rejected(self):
        for row in (sample(),sample(key='test_b'),sample(item_code='TEST_OTHER')):
            self.assertRaises(ValueError,parse_catalog_csv,content([sample(),row]),V2)

    def test_fields_must_be_explicit_no_inferred_care_or_measurement(self):
        for changes in ({'unit_basis':'Session'},{'unit_basis':''},{'care_settings':'门诊;门诊'},{'care_settings':'门诊;'},{'care_settings':'门诊,住院'},{'source_uom':''},{'code_value':''},{'units_per_basis':'0'},{'units_per_basis':'1e-9'}):
            with self.subTest(changes=changes):self.assertRaises(ValueError,parse_catalog_csv,content([sample(**changes)]),V2)

    def test_all_explicit_measurement_and_care_values_are_supported(self):
        rows=parse_catalog_csv(content([sample(unit_basis='每分钟',care_settings='床旁'),sample(key='test_b',therapy_type='TEST_B',item_code='TEST_B',unit_basis='每单位原生计费数量',care_settings='门诊;住院;床旁')]),V2)
        self.assertEqual([r['unit_basis'] for r in rows],['Minute','InvoiceQuantity'])

    def test_byte_and_row_limits_reject_instead_of_partial_import(self):
        for value in (None,'\x00', '中'*(MAX_BYTES//3+1),'x'*(MAX_BYTES+1),'\ud800'):
            self.assertRaises(ValueError,parse_catalog_csv,value,V2)
        rows=[sample(key='test_'+str(i),therapy_type='TEST_'+str(i),item_code='TEST_'+str(i)) for i in range(1001)]
        self.assertEqual(len(parse_catalog_csv(content(rows[:1000]),V2)),1000)
        self.assertRaises(ValueError,parse_catalog_csv,content(rows),V2)

    def test_append_checks_existing_rows_without_overwriting_them(self):
        first=parse_catalog_csv(content(),V2);other=parse_catalog_csv(content([sample(key='test_b',therapy_type='TEST_B',item_code='TEST_B')]),V2)
        value=combine_catalog(first,other,V2);self.assertEqual(len(value),2);self.assertEqual(len(first),1)
        self.assertRaises(ValueError,combine_catalog,first,first,V2)
        for previous in ('{',{},None):self.assertRaises(ValueError,combine_catalog,previous,other,V2)
        self.assertEqual(combine_catalog('[]',first,V2),first)


if __name__=='__main__':unittest.main()
