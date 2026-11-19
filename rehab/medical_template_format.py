"""Safe rich text and placeholder rendering for medical templates."""

import re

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
    return nh3.clean(
        value, tags=TAGS,
        attributes={"*": {"style"}, "td": {"rowspan", "colspan"}, "th": {"rowspan", "colspan"}, "ol": {"start"}},
        filter_style_properties={"text-align", "font-size", "color", "background-color", "text-decoration"},
        clean_content_tags={"script", "style", "iframe", "object", "svg", "math", "template"},
    )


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
    return markup, body


def render_html(markup, values):
    soup = BeautifulSoup(markup, "html.parser")
    for node in soup.find_all(string=True):
        if type(node) is NavigableString and TOKEN.search(node):
            node.replace_with(TOKEN.sub(lambda match: str(values.get(match[1]) or ""), node))
    return str(soup)
