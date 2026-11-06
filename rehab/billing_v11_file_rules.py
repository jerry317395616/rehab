"""Bounded passive PDF evidence validation, independent of document permissions."""
import hashlib
from io import BytesIO


def validate_pdf(data, filename):
    if not 5 <= len(data) <= 16 * 1024 * 1024 or not filename.lower().endswith('.pdf') or not data.startswith(b'%PDF-') or b'%%EOF' not in data[-4096:]:
        raise ValueError('请提交16MB以内完整的PDF证据。')
    try:
        from pypdf import PdfReader
        from pypdf.generic import IndirectObject, DictionaryObject, ArrayObject
        reader = PdfReader(BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise ValueError('证据PDF不得加密。')
        forbidden = {'/JavaScript', '/JS', '/Launch', '/EmbeddedFile', '/EmbeddedFiles', '/OpenAction',
                     '/AA', '/Encrypt', '/RichMedia', '/XFA', '/SubmitForm', '/ImportData', '/GoToR',
                     '/GoToE', '/Movie', '/Sound', '/3D', '/Rendition'}
        pending = [reader.trailer]
        seen = set()
        count = 0
        while pending:
            count += 1
            if count > 200000:
                raise ValueError('PDF结构过于复杂，请提供简化后的静态证据。')
            value = pending.pop()
            if isinstance(value, IndirectObject):
                key = (value.idnum, value.generation)
                if key in seen:
                    continue
                seen.add(key)
                value = value.get_object()
            if isinstance(value, DictionaryObject):
                # PdfReader decodes escaped names and indirect/object-stream values.
                if forbidden.intersection(str(k) for k in value) or str(value.get('/S')) in forbidden or str(value.get('/Type')) in forbidden:
                    raise ValueError('证据PDF不得包含脚本、自动动作、嵌入附件或活动内容。')
                if str(value.get('/URI', '')).lstrip().lower().startswith(('javascript:', 'data:', 'file:', 'vbscript:')):
                    raise ValueError('证据PDF不得包含活动脚本或本地文件链接。')
                pending.extend(value.values())
            elif isinstance(value, ArrayObject):
                pending.extend(value)
        if not 1 <= len(reader.pages) <= 2000:
            raise ValueError('请提交1至2000页的静态PDF证据。')
    except ValueError:
        raise
    except Exception as error:
        raise ValueError('PDF结构无效，无法作为完整证据保存。') from error
    return hashlib.sha256(data).hexdigest()
