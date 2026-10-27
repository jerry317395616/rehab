"""Strict, bounded parsing of hospital-supplied dictionary data."""
import csv
import io
import re

from rehab.assessment_rules import digest

HEADERS = ("entry_kind", "standard_code", "entry_name", "meridian_code", "aliases", "pinyin")
KINDS = {"Meridian", "Body", "Ear"}
MAX_BYTES = 512 * 1024
MAX_ROWS = 1000


def parse_csv(content):
    if not isinstance(content, str):
        raise ValueError("CSV 内容无效或超过 512 KB。")
    try:
        size = len(content.encode("utf-8"))
    except UnicodeEncodeError as error:
        raise ValueError("CSV 包含无效字符。") from error
    if size > MAX_BYTES:
        raise ValueError("CSV 内容无效或超过 512 KB。")
    if "\x00" in content:
        raise ValueError("CSV 包含无效字符。")
    try:
        reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff"), newline=""), strict=True)
        if tuple(reader.fieldnames or ()) != HEADERS:
            raise ValueError("CSV 表头或列顺序不正确，请使用模板。")
        rows, keys = [], set()
        for line in reader:
            n = len(rows) + 2
            if len(rows) >= MAX_ROWS:
                raise ValueError("每次最多导入 1000 条词条。")
            if None in line or any(value is None for value in line.values()):
                raise ValueError(f"第 {n} 行的列数不正确。")
            row = {k: v.strip() for k, v in line.items()}
            row["standard_code"] = row["standard_code"].upper()
            row["meridian_code"] = row["meridian_code"].upper()
            if row["entry_kind"] not in KINDS:
                raise ValueError(f"第 {n} 行的词条类型无效。")
            if not re.fullmatch(r"[A-Z0-9_.:-]{1,40}", row["standard_code"]):
                raise ValueError(f"第 {n} 行的词条编码无效。")
            if row["meridian_code"] and not re.fullmatch(r"[A-Z0-9_.:-]{1,40}", row["meridian_code"]):
                raise ValueError(f"第 {n} 行的经络编码无效。")
            if row["entry_kind"] == "Meridian" and row["meridian_code"]:
                raise ValueError(f"第 {n} 行的经络不能指定所属经络。")
            if not row["entry_name"] or len(row["entry_name"]) > 140 or len(row["pinyin"]) > 140 or len(row["aliases"]) > 1000:
                raise ValueError(f"第 {n} 行的名称、拼音或别名无效。")
            if any(row[key].startswith(("=", "+", "-", "@")) for key in ("entry_name", "aliases", "pinyin")):
                raise ValueError(f"第 {n} 行包含可能被表格软件执行的公式。")
            if any(any(ord(c) < 32 and c not in "\n\r\t" for c in v) for v in row.values()):
                raise ValueError(f"第 {n} 行包含无效字符。")
            key = (row["entry_kind"], row["standard_code"])
            if key in keys:
                raise ValueError(f"第 {n} 行与本批次已有编码重复。")
            keys.add(key)
            rows.append(row)
    except csv.Error as error:
        raise ValueError("CSV 格式无效。") from error
    if not rows:
        raise ValueError("CSV 中没有词条。")
    return rows


def batch_digest(company, source_reference, source_version, rows):
    return digest([company, source_reference, source_version, rows])
