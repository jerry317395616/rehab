"""Local, resource-limited OCR of authorised PDF pages; results require review."""
import os
from pathlib import Path
import subprocess
import tempfile
import time

from rehab.pdf_extract import MAX_CHARS, MAX_OUTPUT_BYTES, pdf_info

MAX_OCR_PAGES = 3
DEADLINE_SECONDS = 75


def available(root):
    if not root or not Path(root).is_absolute():return False
    root = Path(root)
    return ((root / 'bin/tesseract').is_file() and os.access(root / 'bin/tesseract', os.X_OK) and
            all((root / 'share/tessdata' / (language + '.traineddata')).is_file() for language in ('chi_sim', 'eng')) and
            os.access('/usr/bin/pdftoppm', os.X_OK) and os.access('/usr/bin/prlimit', os.X_OK))


def _run(command, *, data=None, env=None, deadline):
    timeout = min(25, deadline - time.monotonic())
    if timeout <= 0:raise ValueError('识别超时，请减少页数后重试。')
    limits=['/usr/bin/prlimit','--cpu=20','--as=1610612736','--fsize=20000000','--nofile=64','--']
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        try:
            result=subprocess.run(limits+command,input=data,stdout=output,stderr=errors,timeout=timeout,check=False,env=env)
        except (OSError,subprocess.TimeoutExpired) as exc:
            raise ValueError('本地识别服务不可用或超时。') from exc
        if result.returncode != 0:raise ValueError('页面无法识别或超出处理限制。')
        output.seek(0);raw=output.read(MAX_OUTPUT_BYTES+1)
    if len(raw)>MAX_OUTPUT_BYTES:raise ValueError('识别结果过长，请减少页数。')
    try:return raw.decode('utf-8',errors='strict')
    except UnicodeDecodeError as exc:raise ValueError('识别文字编码无效。') from exc


def extract_scan(data, first, last, root):
    start,end,total=pdf_info(data,first,last)
    if end-start+1>MAX_OCR_PAGES:raise ValueError('扫描页识别每次最多 3 页。')
    if not available(root):raise ValueError('本地中文 OCR 尚未配置，请先人工录入。')
    root=Path(root).resolve();deadline=time.monotonic()+DEADLINE_SECONDS
    env={'PATH':'/usr/bin:/bin','LANG':'C','LC_ALL':'C','OMP_THREAD_LIMIT':'1',
         'LD_LIBRARY_PATH':str(root/'lib'),'TESSDATA_PREFIX':str(root/'share/tessdata')}
    pages=[]
    with tempfile.TemporaryDirectory(prefix='rehab-pdf-ocr-') as tmp:
        for page in range(start,end+1):
            prefix=Path(tmp)/'page'
            image=Path(str(prefix)+'.png')
            _run(['/usr/bin/pdftoppm','-f',str(page),'-l',str(page),'-singlefile','-scale-to','3000','-gray','-png','-',str(prefix)],data=data,env=env,deadline=deadline)
            if not image.is_file() or image.stat().st_size>20000000:raise ValueError('页面图像无法生成或超出处理限制。')
            text=_run([str(root/'bin/tesseract'),str(image),'stdout','--tessdata-dir',str(root/'share/tessdata'),'-l','chi_sim+eng','--oem','1','--psm','3'],env=env,deadline=deadline).replace('\f','').strip()
            image.unlink()
            if '\x00' in text:raise ValueError('识别文字包含无效字符。')
            pages.append({'page':page,'text':text})
    if sum(len(page['text']) for page in pages)>MAX_CHARS:raise ValueError('识别结果过长，请减少页数。')
    return {'total_pages':total,'pages':pages}
