import base64,unittest
from rehab.quality_manual_source_rules import method,pdf_bytes,source_note
from rehab.quality_discovery_rules import MAX_BYTES

class ManualSourceRulesTests(unittest.TestCase):
    def test_bounded_strict_pdf_encoding(self):
        sample=b'%PDF-1.7\nTEST only';self.assertEqual(pdf_bytes(base64.b64encode(sample).decode()),sample)
        for value in (None,'','%%%','data:application/pdf;base64,JVBERi0=',base64.b64encode(b'not pdf').decode(),base64.b64encode(b'%PDF-'+b'x'*MAX_BYTES).decode()):
            with self.subTest(value_type=type(value).__name__,size=len(value) if value else 0),self.assertRaises(ValueError):pdf_bytes(value)
    def test_provenance_and_capture_methods(self):
        self.assertEqual(method(None),'Fetched');self.assertEqual(method('Provided Copy'),'Provided Copy')
        self.assertEqual(source_note(' TEST source '),'TEST source')
        for value in ('','\x00invalid',None):
            with self.subTest(value=value),self.assertRaises(ValueError):source_note(value)
        with self.assertRaises(ValueError):method('verified')

if __name__=='__main__':unittest.main()
