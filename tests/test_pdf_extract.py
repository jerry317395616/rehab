import unittest
from unittest.mock import patch
from rehab.pdf_extract import extract, page_range


class PdfExtractionRulesTests(unittest.TestCase):
    def test_page_ranges_are_bounded_and_unambiguous(self):
        self.assertEqual(page_range("1", "10"), (1, 10))
        for start, end in ((0,1),(1,11),(5,4),(True,2),("-1",2),("１",2),("1.0",2),("9999999",9999999)):
            with self.subTest(start=start,end=end),self.assertRaises(ValueError):page_range(start,end)

    def test_preserves_page_boundaries_and_blank_page(self):
        with patch('rehab.pdf_extract._command',side_effect=['Pages: 3\nEncrypted: no\n','first\f\fthird\f']):
            result=extract(b'%PDF-test',1,3)
        self.assertEqual(result['total_pages'],3)
        self.assertEqual(result['pages'],[{'page':1,'text':'first'},{'page':2,'text':''},{'page':3,'text':'third'}])

    def test_rejects_protected_unknown_and_out_of_bounds_documents(self):
        for info in ('Pages: 1\nEncrypted: yes (copy:no)\n','Pages: 1\n','Encrypted: no\n','Pages: 0\nEncrypted: no\n','Pages: 1\nPages: 1\nEncrypted: no\n','Pages: 1\nEncrypted: no\nEncrypted: yes\n'):
            with self.subTest(info=info),patch('rehab.pdf_extract._command',return_value=info),self.assertRaises(ValueError):extract(b'%PDF-test',1,1)
        with patch('rehab.pdf_extract._command',return_value='Pages: 1\nEncrypted: no\n'),self.assertRaises(ValueError):extract(b'%PDF-test',1,2)

    def test_rejects_invalid_or_truncated_extraction(self):
        for text in ('one\ftwo\f', 'x'*30001+'\f', 'bad\x00text\f'):
            with self.subTest(),patch('rehab.pdf_extract._command',side_effect=['Pages: 1\nEncrypted: no\n',text]),self.assertRaises(ValueError):extract(b'%PDF-test',1,1)
        with self.assertRaises(ValueError):extract(b'not a pdf',1,1)


if __name__=='__main__':unittest.main()
