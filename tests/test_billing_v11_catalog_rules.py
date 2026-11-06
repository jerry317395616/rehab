import unittest
from rehab.billing_v11_catalog_rules import catalogue_row, classify_import, quantity, overlaps, effective


def row(**kw):
    return dict(code='source-1',label='实际目录项目',uom='次',rate='60',currency='CNY',native_item='native-item',
                source_version='v1',effective_from='2026-11-06 00:00:00',effective_to='',disabled=False,amount_precision=2,rounding='HALF_UP',**kw)


class CatalogRules(unittest.TestCase):
    def test_replayed_version_only_deduplicates_identical_content(self):
        source=row();normalized=catalogue_row(source)
        self.assertEqual(classify_import([source],{('source-1','v1'):normalized})[0]['status'],'Duplicate')
        changed={**source,'rate':'61'}
        self.assertEqual(classify_import([changed],{('source-1','v1'):normalized})[0]['status'],'Failed')

    def test_duplicate_source_codes_are_all_isolated(self):
        rows=[row(),{**row(),'source_version':'v2'}, {**row(),'code':'source-2'}]
        self.assertEqual([x['status'] for x in classify_import(rows,{})],['Failed','Failed','Ready'])

    def test_malformed_and_normalized_codes_are_isolated_per_row(self):
        rows=[{**row(),'code':['invalid']},{**row(),'code':{'invalid':'object'}},{**row(),'code':' source-1 '},row(),{**row(),'code':'source-2'}]
        result=classify_import(rows,{})
        self.assertEqual([x['status'] for x in result],['Failed','Failed','Failed','Failed','Ready'])
        self.assertTrue(all(isinstance(x.get('code',''),str) for x in result))

    def test_large_exact_amount_does_not_depend_on_global_decimal_context(self):
        source=catalogue_row({**row(),'rate':'1000000000','amount_precision':6})
        result=quantity({'source_unit':'次','units_per_charge':'0.000001'},source,'1000000000','次')
        self.assertEqual(result['amount'],'1000000000000000000000000.000000')

    def test_unknown_unit_cannot_be_silently_converted(self):
        with self.assertRaisesRegex(ValueError,'单位'):
            quantity({'source_unit':'部位','units_per_charge':'1'},catalogue_row(row()),'2','次')

    def test_exact_quantity_and_money(self):
        result=quantity({'source_unit':'分钟','units_per_charge':'20'},catalogue_row(row()),'30','分钟')
        self.assertEqual((result['quantity'],result['amount']),('1.5','90.00'))
        self.assertEqual(result['actual_unit'],'分钟')

    def test_recurring_fraction_requires_explicit_rule(self):
        with self.assertRaisesRegex(ValueError,'精确'):
            quantity({'source_unit':'分钟','units_per_charge':'3'},catalogue_row(row()),'1','分钟')

    def test_source_rounding_and_precision_are_not_guessed(self):
        source={**row(),'rate':'1.005','rounding':'HALF_EVEN'}
        self.assertEqual(quantity({'source_unit':'次','units_per_charge':'1'},catalogue_row(source),'1','次')['amount'],'1.00')
        source['amount_precision']=3
        self.assertEqual(quantity({'source_unit':'次','units_per_charge':'1'},catalogue_row(source),'1','次')['amount'],'1.005')
        source.pop('rounding')
        self.assertEqual(classify_import([source],{})[0]['status'],'Failed')

    def test_nonfinite_negative_and_guessed_amounts_rejected(self):
        for amount in ('NaN','Infinity','-1','0',None,True):
            with self.subTest(amount=amount),self.assertRaises(ValueError):
                quantity({'source_unit':'次','units_per_charge':'1'},catalogue_row(row()),amount,'次')

    def test_invalid_price_or_period_never_enters_preview(self):
        for changes in ({'rate':'NaN'},{'effective_to':'2026-11-05'},{'code':''},{'rate':'-1'}):
            result=classify_import([{**row(),**changes}],{})
            self.assertEqual(result[0]['status'],'Failed')

    def test_scope_overlap_and_half_open_period(self):
        a=dict(department='',valid_from='2026-11-01',valid_to='2026-11-08')
        b=dict(department='一科',valid_from='2026-11-08',valid_to='')
        self.assertFalse(overlaps(a,b));self.assertFalse(effective(a,'2026-11-08'))
        self.assertTrue(overlaps(a,{**b,'valid_from':'2026-11-07'}))
        self.assertFalse(overlaps({**a,'department':'二科'},{**b,'valid_from':'2026-11-07'}))


if __name__=='__main__':unittest.main()
