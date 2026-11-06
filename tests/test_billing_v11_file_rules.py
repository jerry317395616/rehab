import hashlib
from io import BytesIO
import unittest
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, TextStringObject
from rehab.billing_v11_file_rules import validate_pdf


def pdf(change=None):
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    if change:
        change(writer)
    stream = BytesIO()
    writer.write(stream)
    return stream.getvalue()


class EvidencePdfValidation(unittest.TestCase):
    def test_passive_pdf_keeps_exact_bytes_hash(self):
        content = pdf()
        self.assertEqual(validate_pdf(content, 'evidence.PDF'), hashlib.sha256(content).hexdigest())

    def test_header_and_eof_do_not_make_fake_content_valid(self):
        self.assertRaises(ValueError, validate_pdf, b'%PDF-1.7\nforged %%EOF', 'evidence.pdf')

    def test_size_extension_and_truncation_rejected(self):
        content = pdf()
        for data, name in ((content, 'evidence.html'), (content[:-30], 'evidence.pdf'), (content + b' ' * (16 * 1024 * 1024), 'evidence.pdf')):
            self.assertRaises(ValueError, validate_pdf, data, name)

    def test_encryption_rejected(self):
        self.assertRaises(ValueError, validate_pdf, pdf(lambda w: w.encrypt('secret')), 'evidence.pdf')

    def test_indirect_javascript_rejected(self):
        def active(w):
            action = w._add_object(DictionaryObject({NameObject('/S'): NameObject('/JavaScript'), NameObject('/JS'): TextStringObject('alert(1)')}))
            w._root_object[NameObject('/A')] = action
        self.assertRaises(ValueError, validate_pdf, pdf(active), 'evidence.pdf')

    def test_attachments_and_automatic_actions_rejected(self):
        for change in (lambda w: w.add_attachment('payload.txt', b'payload'), lambda w: w.add_js('alert(1)')):
            self.assertRaises(ValueError, validate_pdf, pdf(change), 'evidence.pdf')

    def test_active_uri_is_not_a_passive_document_link(self):
        def active(w):
            w._root_object[NameObject('/A')] = DictionaryObject({NameObject('/S'): NameObject('/URI'), NameObject('/URI'): TextStringObject('javascript:alert(1)')})
        self.assertRaises(ValueError, validate_pdf, pdf(active), 'evidence.pdf')


if __name__ == '__main__':
    unittest.main()
