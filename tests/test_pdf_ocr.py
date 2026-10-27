import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rehab.pdf_ocr import available, extract_scan, _run


class PdfOcrTests(unittest.TestCase):
    def test_missing_runtime_is_unavailable(self):
        self.assertFalse(available(''))
        self.assertFalse(available('relative/path'))
        with tempfile.TemporaryDirectory() as root:self.assertFalse(available(root))

    def test_range_and_runtime_fail_closed(self):
        with patch('rehab.pdf_ocr.pdf_info',return_value=(1,4,4)),self.assertRaises(ValueError):
            extract_scan(b'%PDF-test',1,4,'/missing')
        with patch('rehab.pdf_ocr.pdf_info',return_value=(1,1,1)),patch('rehab.pdf_ocr.available',return_value=False),self.assertRaises(ValueError):
            extract_scan(b'%PDF-test',1,1,'/missing')

    def test_ocr_keeps_page_identity_blank_page_and_removes_temporary_image(self):
        paths=[]
        def fake(command,**kwargs):
            if command[0]=='/usr/bin/pdftoppm':
                path=Path(command[-1]+'.png');path.write_bytes(b'synthetic');paths.append(path);return ''
            return 'TEST 康复\f' if len(paths)==1 else ''
        with patch('rehab.pdf_ocr.pdf_info',return_value=(1,2,2)),patch('rehab.pdf_ocr.available',return_value=True),patch('rehab.pdf_ocr._run',side_effect=fake):
            result=extract_scan(b'%PDF-test',1,2,'/synthetic/runtime')
        self.assertEqual(result['pages'],[{'page':1,'text':'TEST 康复'},{'page':2,'text':''}])
        self.assertTrue(paths and all(not path.exists() for path in paths))

    def test_parser_output_and_timeout_fail_closed(self):
        with patch('rehab.pdf_ocr.subprocess.run',side_effect=subprocess.TimeoutExpired('test',1)),self.assertRaises(ValueError):
            _run(['/synthetic/program'],deadline=10**20)
        with patch('rehab.pdf_ocr.pdf_info',return_value=(1,1,1)),patch('rehab.pdf_ocr.available',return_value=True):
            def fake(command,**kwargs):
                if command[0]=='/usr/bin/pdftoppm':Path(command[-1]+'.png').write_bytes(b'x');return ''
                return 'x'*30001
            with patch('rehab.pdf_ocr._run',side_effect=fake),self.assertRaises(ValueError):extract_scan(b'%PDF-test',1,1,'/synthetic')


if __name__=='__main__':unittest.main()
