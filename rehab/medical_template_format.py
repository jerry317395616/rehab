"""Safe rich text and placeholder rendering for medical templates."""

import re
from html import escape

import nh3
from bs4 import BeautifulSoup, NavigableString

PLACEHOLDERS = {
    "patient_name": "患者姓名", "patient": "患者编号", "encounter": "就诊编号",
    "episode": "疗程编号", "date": "文书生成日期",
}
TOKEN = re.compile(r"\{\{([a-z_]+)\}\}")
SAMPLE = {
    "patient_name": "示例患者", "patient": "P-DEMO-001", "encounter": "VISIT-DEMO-001",
    "episode": "EPISODE-DEMO-001", "date": "2026-01-15",
}
FIELD_GROUPS = {
    "患者资料": ("patient_name", "patient", "sex", "age"),
    "就诊信息": ("company", "department", "encounter", "visit_kind", "visit_date", "visit_time", "visit_phase", "doctor", "reason"),
    "文书与疗程": ("episode", "date"),
    "引用明细表": ("assessment_table", "order_table", "session_table"),
}
TABLE_FIELDS = {"assessment_table": "assessment", "order_table": "order", "session_table": "session"}
CHART_ONLY = {"sex", "age", "visit_kind", "visit_date", "visit_time", "visit_phase", "doctor", "reason", *TABLE_FIELDS}
PLACEHOLDERS.update(
    sex="性别", age="年龄", company="所属机构", department="就诊科室", doctor="接诊医生",
    visit_kind="就诊类型", visit_date="就诊日期", visit_time="就诊时间（时分）", visit_phase="初诊或复诊", reason="就诊原因",
    assessment_table="已选评估结果", order_table="已选康复医嘱", session_table="已选治疗记录",
)
SAMPLE.update(
    sex="女", age="42 岁", company="示例医院", department="康复医学科", doctor="示例医生",
    visit_kind="门诊", visit_date="2026-01-15", visit_time="09:30", visit_phase="初诊", reason="示例就诊原因",
    **{k: [("示例" + PLACEHOLDERS[k][2:], "仅展示排版，实际内容来自本次就诊已授权的所选资料。")] for k in TABLE_FIELDS},
)


def check_fields(body, kind):
    verify_tokens(body)
    keys = set(TOKEN.findall(body))
    if kind != "Chart" and keys & CHART_ONLY:
        raise ValueError("就诊详情与引用明细表仅可用于康复病历，请调整字段或文书用途。")
    for line in body.splitlines():
        if TABLE_FIELDS.keys() & set(TOKEN.findall(line)) and not TOKEN.fullmatch(line.strip()):
            raise ValueError("每个引用明细表字段需要单独占一行。")


def render_text(body, fields):
    def field(match):
        value = fields.get(match[1])
        if match[1] in TABLE_FIELDS:
            return "\n".join(f"{title}　{details}" for title, details in (value or []))
        return str(value) if value is not None else ""
    return TOKEN.sub(field, body)


def chart_values(row, refs, keys):
    clock = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d(?:\.\d+)?)?", str(row.get("time") or ""))
    phase = row.get("rehab_visit_type")
    fields = dict(
        sex=row.get("sex"), age=row.get("age"), doctor=row.get("practitioner_name"),
        visit_kind="门诊" if row.get("kind") == "outpatient" else "住院",
        visit_time=f"{int(clock[1]):02}:{clock[2]}" if clock else None,
        visit_phase=phase if phase in ("初诊", "复诊") else None,
        visit_date=str(row.get("date") or "")[:10], reason=row.get("rehab_visit_reason"),
    )
    for key in keys.intersection(TABLE_FIELDS):
        fields[key] = [(r["title"], r["body"]) for r in refs if r["kind"] == TABLE_FIELDS[key]]
        if not fields[key]:
            raise ValueError(f"此模板需要「{PLACEHOLDERS[key]}」，请先在引用资料中选择对应的本次就诊记录。")
    return {k: v if v is not None and v != "" else "{{" + k + "}}" for k, v in fields.items()}


def plain_html(body):
    return "".join("<p>" + escape(line) + "</p>" for line in body.splitlines())


TAGS = {
    "p", "br", "h1", "h2", "h3", "h4", "h5", "h6", "strong", "b", "em", "i", "u", "s", "sub", "sup",
    "ul", "ol", "li", "table", "tbody", "thead", "tfoot", "tr", "td", "th", "blockquote", "span", "div", "hr",
}
LINE_TAGS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "blockquote"}


def verify_tokens(body):
    if set(TOKEN.findall(body)) - PLACEHOLDERS.keys() or re.search(r"\{\{|\}\}", TOKEN.sub("", body)):
        raise ValueError("模板存在未知或不完整的占位符，请使用界面列出的字段。")


def clean_html(value):
    if not isinstance(value, str) or len(value) > 120000:
        raise ValueError("模板富文本超过长度限制或格式不正确。")
    cleaned = nh3.clean(
        value, tags=TAGS,
        attributes={"*": {"style"}, "td": {"rowspan", "colspan"}, "th": {"rowspan", "colspan"}, "ol": {"start"}},
        tag_attribute_values={"div": {"data-page-break": {"true"}}},
        filter_style_properties={"text-align", "font-size", "color", "background-color", "text-decoration"},
        clean_content_tags={"script", "style", "iframe", "object", "svg", "math", "template"},
    )
    if "data-page-break" not in cleaned:
        return cleaned
    # Only Writer's empty block is a break. Never discard text inside a marked wrapper.
    soup = BeautifulSoup(cleaned, "html.parser")
    for node in soup.find_all("div", attrs={"data-page-break": "true"}):
        if node.contents or node.find_parent(["table", "ul", "ol", "blockquote"]):
            del node["data-page-break"]
        else:
            node.attrs = {"data-page-break": "true"}
    return str(soup)


def plain_text(value):
    soup = BeautifulSoup(value, "html.parser")
    for tag in soup.find_all("br"):
        tag.replace_with("\n")
    for tag in soup.find_all(LINE_TAGS | {"td", "th"}):
        tag.append("\t" if tag.name in {"td", "th"} else "\n")
    return re.sub(r"\n{3,}", "\n\n", soup.get_text()).strip()


def validated_html(value):
    markup = clean_html(value)
    source = BeautifulSoup(value, "html.parser")
    if source.find(["img", "video", "audio", "object", "iframe", "embed"]):
        raise ValueError("模板支持文字、列表和表格。请先从 Writer 正文移除图片、视频或嵌入文件。")
    body = plain_text(markup)
    verify_tokens(body)
    # The variable must be in a single text node to preserve formatting on replacement.
    soup = BeautifulSoup(markup, "html.parser")
    for node in soup.find_all(string=True):
        if type(node) is NavigableString:
            verify_tokens(str(node))
            if set(TOKEN.findall(node)) & TABLE_FIELDS.keys():
                block = node.find_parent("p")
                if not block or block.get_text().strip() != str(node).strip() or block.find_parent(["table", "li"]):
                    raise ValueError("请将每个引用明细表放在独立的普通段落中。")
    return markup, body


def render_html(markup, values):
    soup = BeautifulSoup(markup, "html.parser")
    for node in soup.find_all(string=True):
        if type(node) is NavigableString and TOKEN.search(node):
            match = TOKEN.fullmatch(str(node).strip())
            if match and match[1] in TABLE_FIELDS:
                table = soup.new_tag("table")
                for i, cells in enumerate([("项目", "内容"), *values[match[1]]]):
                    row = soup.new_tag("tr")
                    for value in cells:
                        cell = soup.new_tag("th" if i == 0 else "td")
                        for n, line in enumerate(str(value).splitlines()):
                            if n:
                                cell.append(soup.new_tag("br"))
                            cell.append(NavigableString(line))
                        row.append(cell)
                    table.append(row)
                (node.find_parent("p") or node).replace_with(table)
            else:
                node.replace_with(render_text(str(node), values))
    return str(soup)
