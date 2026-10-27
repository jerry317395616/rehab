"""Bounded, local extraction of text from explicitly authorised PDF bytes."""
import re
import subprocess
import tempfile

MAX_PAGES = 10
MAX_CHARS = 30000
MAX_OUTPUT_BYTES = 500000
MAX_PDF_BYTES = 25 * 1024 * 1024


def page_range(first, last):
    values = []
    for value in (first, last):
        if isinstance(value, bool) or not str(value).isascii() or not str(value).isdigit() or len(str(value)) > 6:
            raise ValueError("页码须为正整数。")
        values.append(int(value))
    start, end = values
    if start < 1 or end < start or end - start + 1 > MAX_PAGES:
        raise ValueError("每次请选择连续 1 至 10 页。")
    return start, end


def _command(binary, args, data):
    # No shell, URL, filename or model is supplied by the requester. The input
    # is a verified immutable byte snapshot; disk output is size-limited.
    command = ['/usr/bin/prlimit', '--cpu=20', '--as=805306368', '--fsize=500000', '--nofile=64',
               '--', '/usr/bin/' + binary, *args, '-', *(['-'] if binary == 'pdftotext' else [])]
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        try:
            result = subprocess.run(command, input=data, stdout=output, stderr=errors, timeout=25,
                                    env={'PATH': '/usr/bin:/bin', 'LANG': 'C', 'LC_ALL': 'C'}, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError('本地 PDF 解析不可用或超时。') from exc
        if result.returncode != 0:
            raise ValueError('PDF 无法解析、受保护或超出处理限制。')
        output.seek(0); result_bytes = output.read(MAX_OUTPUT_BYTES + 1)
    if len(result_bytes) > MAX_OUTPUT_BYTES:
        raise ValueError('本次提取超过处理限制，请缩小页码范围。')
    try:
        return result_bytes.decode('utf-8', errors='strict')
    except UnicodeDecodeError as exc:
        raise ValueError('PDF 文本编码无法识别。') from exc


def pdf_info(data, first, last):
    start, end = page_range(first, last)
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_PDF_BYTES or not data.startswith(b'%PDF-'):
        raise ValueError('PDF 数据无效或超过大小限制。')
    info = _command('pdfinfo', [], data)
    counts = re.findall(r'^Pages:[ \t]*(\d+)[ \t]*$', info, re.MULTILINE)
    encrypted = re.findall(r'^Encrypted:[ \t]*(\S+)', info, re.MULTILINE)
    if len(counts) != 1 or len(encrypted) != 1 or encrypted[0].lower() != 'no':
        raise ValueError('受保护 PDF 或无法核验页数的 PDF 暂不支持提取。')
    total = int(counts[0])
    if total < 1 or end > total:
        raise ValueError('所选页码超出 PDF 页数。')
    return start, end, total


def extract(data, first, last):
    start, end, total = pdf_info(data, first, last)
    extracted = _command('pdftotext', ['-f', str(start), '-l', str(end), '-enc', 'UTF-8', '-layout'], data)
    pages = extracted.split('\f')
    if pages and not pages[-1].strip():
        pages.pop()
    if len(pages) != end - start + 1:
        raise ValueError('PDF 页边界无法准确识别，请缩小范围或人工录入。')
    pages = [value.strip() for value in pages]
    if any('\x00' in value for value in pages) or sum(map(len, pages)) > MAX_CHARS:
        raise ValueError('本次提取内容过长或包含无效字符，请缩小页码范围。')
    return {'total_pages': total, 'pages': [{'page': start + index, 'text': value} for index, value in enumerate(pages)]}
