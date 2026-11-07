import copy
import unittest
from rehab.demo_catalog import COMPANY, validate_pack
from rehab.billing_v11_catalog_rules import catalogue_row


def pack():
    row=catalogue_row(dict(code='DEMO-BILL-REHAB-001',label='【演示】软件价格样本',native_item='DEMO-BILL-REHAB-001',
        uom='次',currency='CNY',source_version='DEMO-V1',rate='30.00',amount_precision=2,rounding='HALF_UP',
        effective_from='2026-11-08 00:00:00',effective_to='',disabled=False))
    return dict(schema='rehab-demo-catalog-v1',company=COMPANY,version='DEMO-V1',batches=[dict(key='REHAB-1',row=row)])


class DemoCatalogueRules(unittest.TestCase):
    def test_valid_price_book_preserves_exact_decimal_and_authority_marker(self):
        value=validate_pack(pack())
        self.assertEqual(value['batches'][0]['row']['rate'],'30.00')
        self.assertTrue(value['company'].startswith('【演示】'))

    def test_formal_organization_and_items_cannot_be_repurposed(self):
        for field,value in [('company','Real Hospital'),('code','HIS-001'),('native_item','REAL-ITEM'),('label','Unmarked tariff')]:
            data=pack()
            if field=='company':data[field]=value
            else:data['batches'][0]['row'][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):validate_pack(data)

    def test_duplicate_batches_and_codes_are_not_extra_scenarios(self):
        value=pack();value['batches'].append(copy.deepcopy(value['batches'][0]))
        with self.assertRaises(ValueError):validate_pack(value)
        value['batches'][1]['key']='different-batch'
        with self.assertRaises(ValueError):validate_pack(value)

    def test_source_rows_are_closed_and_money_cannot_be_guessed(self):
        for field,value in [('amount_precision',None),('rounding','guess'),('rate','NaN'),('effective_from','2026-11-08T00:00:00+08:00'),('untrusted','field')]:
            data=pack();data['batches'][0]['row'][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):validate_pack(data)

    def test_empty_or_unbounded_source_is_not_a_price_book(self):
        for rows in ([],pack()['batches']*1001):
            data=pack();data['batches']=rows
            with self.assertRaises(ValueError):validate_pack(data)


if __name__=='__main__':unittest.main()
