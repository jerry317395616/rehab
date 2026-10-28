"""Literal CSV directory mapping; never imports payment policy or native masters."""
import csv
import io
import json
from rehab.insurance_rules import normalize_catalog

SCHEMAS=('rehab-insurance-policy-v1','rehab-insurance-policy-v2')
BASE=(('目录标识','key'),('治疗项目编号','therapy_type'),('收费物料编号','item_code'),
      ('编码系统编号','code_system'),('标准编码记录编号','code_value'),('医保计量单位','unit'),
      ('计量依据','unit_basis'),('换算数量','units_per_basis'),('适用场景','care_settings'))
BASIS={'每次服务':'Session','每分钟':'Minute','每单位原生计费数量':'InvoiceQuantity'}
SETTINGS={'门诊':'Outpatient','住院':'Inpatient','床旁':'Bedside'}
MAX_BYTES=512000


def columns(schema):
    if schema not in SCHEMAS:raise ValueError('目录导入结构无效，请刷新本版草稿。')
    return (*BASE,*((('原生计费单位','source_uom'),) if schema==SCHEMAS[1] else ()))


def template(schema):
    out=io.StringIO(newline='');csv.writer(out).writerow([title for title,_ in columns(schema)])
    return out.getvalue()


def parse_catalog_csv(content,schema):
    fields=columns(schema);expected={title for title,_ in fields}
    if not isinstance(content,str) or len(content)>MAX_BYTES or '\x00' in content:raise ValueError('请提供有效UTF-8目录CSV，文件不得超过512000字节。')
    try:size=len(content.encode('utf-8'))
    except UnicodeError:raise ValueError('目录文件不是有效UTF-8文本。') from None
    if size>MAX_BYTES:raise ValueError('目录文件不得超过512000字节，不能静默截断。')
    reader=csv.reader(io.StringIO(content.removeprefix('\ufeff'),newline=''),strict=True)
    try:
        header=next(reader,None)
        if not header or len(header)!=len(expected) or set(header)!=expected:raise ValueError('CSV表头须与本版下载模板完全一致，不接受价格、报销比例等额外列。')
        rows=[]
        for values in reader:
            line=reader.line_num
            if len(rows)>=1000:raise ValueError('每版本目录最多1000项，不能静默截断。')
            if len(values)!=len(header):raise ValueError('CSV第'+str(line)+'行列数不符；请删除空白行并核对逗号和引号。')
            raw=dict(zip(header,values));row={key:raw[title].strip() for title,key in fields}
            try:
                if row['unit_basis'] not in BASIS:raise ValueError('计量依据仅可填写每次服务、每分钟或每单位原生计费数量。')
                row['unit_basis']=BASIS[row['unit_basis']]
                settings=row['care_settings'].split(';')
                if any(x.strip() not in SETTINGS for x in settings):raise ValueError('适用场景填写门诊、住院或床旁，多项用英文分号分隔。')
                row['care_settings']=[SETTINGS[x.strip()] for x in settings]
                row=normalize_catalog([row],schema==SCHEMAS[1])[0]
            except ValueError as exc:raise ValueError('CSV第'+str(line)+'行：'+str(exc)) from None
            rows.append(row)
    except csv.Error:raise ValueError('CSV引号或字段格式无效，请按模板重新导出。') from None
    # Check ambiguity across the entire file, not only within each parsed row.
    return normalize_catalog(rows,schema==SCHEMAS[1])


def combine_catalog(existing,rows,schema):
    columns(schema)
    if isinstance(existing,str):
        if len(existing)>2000000:raise ValueError('当前草稿目录过大。')
        try:existing=json.loads(existing)
        except (TypeError,ValueError):raise ValueError('当前草稿目录格式无效。') from None
    if not isinstance(existing,list):raise ValueError('当前草稿目录须为目录列表。')
    return normalize_catalog(existing+rows,schema==SCHEMAS[1])
