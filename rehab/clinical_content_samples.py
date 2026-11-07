"""Source-attributed reading drafts for the isolated demonstration institution.

These are short original Chinese reading notes, not full guideline translations,
licensed copies, approved local SOPs, individual prescriptions or patient sends.
"""
from datetime import date, timedelta
import json
from pathlib import Path
from urllib.parse import urlsplit

PACK = Path(__file__).with_name("demo_data") / "clinical_references_20261107.json"
TAG = "【演示】临床内容待审核"


def load_pack():
    pack = json.loads(PACK.read_text(encoding="utf-8"))
    if pack.get("schema") != "rehab-clinical-reference-pack-v1":
        raise ValueError("临床内容样本版本无效")
    date.fromisoformat(pack["checked_on"])
    identifiers = set()
    for source in pack["sources"]:
        url = urlsplit(source["url"])
        if url.scheme != "https" or url.hostname not in {"www.nice.org.uk", "www.nhs.uk"} or url.username or url.password:
            raise ValueError("样本来源必须为已核对的官方 HTTPS 页面")
        if source["id"] in identifiers or len(source["topics"]) != 3:
            raise ValueError("来源标识重复或缺少独立主题")
        identifiers.add(source["id"])
        topics = set()
        for topic in source["topics"]:
            if topic["id"] in topics or not all(isinstance(topic.get(key), str) and topic[key].strip() for key in ("id", "title", "impairment", "category", "clinical", "patient", "question")):
                raise ValueError("临床主题重复或缺少正文、分类与讨论问题")
            topics.add(topic["id"])
    if len(pack["sources"]) != 20:
        raise ValueError("须包含 20 个已核对来源及 60 个不同主题")
    return pack


def articles(as_of=None):
    """Yield deterministic identity + native article content; publication is separate."""
    pack = load_pack()
    checked = date.fromisoformat(pack["checked_on"])
    current = date.fromisoformat(str(as_of)) if as_of else date.today()
    for source in pack["sources"]:
        overdue = bool(source.get("source_review_due") and date.fromisoformat(source["source_review_due"]) < current)
        provenance = f'{source["publisher"]}；{source["edition"]}；来源核对日期 {checked}；样本包 {pack["version"]}。'
        if source.get("source_review_due"):
            provenance += f'原网页计划复核日期 {source["source_review_due"]}。'
        if overdue:
            provenance += "原网页计划复核日期已过；须重新核验来源后再决定是否适用。"
        for topic in source["topics"]:
            for audience in ("Professional", "Education"):
                professional = audience == "Professional"
                title = f'【演示】{topic["title"]}·{"医护参考" if professional else "患者宣教"}'
                content = dict(
                    schema="rehab-knowledge-v1", title=title, audience=audience,
                    category=source["disease"], impairment=topic["impairment"],
                    tags=[TAG, topic["category"], source["publisher"], "来源待复核" if overdue else "来源已核对"],
                    summary=f'【演示】{source["disease"]}：{topic["title"]}。供编辑与审核使用的短篇阅读草稿。',
                    blocks=[
                        dict(key="scope", kind="Paragraph", text="【演示】临床内容草稿，尚未完成医院适用性审核。下列文字是公开来源的简短中文转述；来源核对不等于医院审核。"),
                        dict(key="content_heading", kind="Heading", text="医护阅读要点" if professional else "了解与沟通"),
                        dict(key="source_note", kind="Paragraph", text=topic["clinical"] if professional else topic["patient"]),
                        dict(key="discussion_heading", kind="Heading", text="个体情况讨论问题"),
                        dict(key="discussion", kind="Paragraph", text=topic["question"]),
                        dict(key="use_heading", kind="Heading", text="使用范围与审核"),
                        dict(key="use", kind="Bullets", items=[
                            "本条不含个体治疗剂量、自动医嘱或治疗执行；医护须结合本院流程和个体评估判断。",
                            "发布前核对来源、适用人群和专业表述；患者材料另需核对可读性与宣教范围。",
                            "当前未公开、未发送给患者。编辑、提交独立审核、退回和删除均保留原生操作历史。",
                        ]),
                        dict(key="provenance", kind="Paragraph", text=provenance),
                    ],
                    references=[dict(title=f'{source["publisher"]}：{source["title"]}', url=source["url"], note=provenance)],
                    rights_basis="Reference",
                    rights_note="【演示】仅存原创短篇中文转述与原网页链接，不复制指南全文、图片或视频，不声称获得原机构授权或认可。独立医院审核与对患者发布仍须另行完成。",
                    public_access=False, review_due_on=str(checked + timedelta(days=30)),
                )
                yield dict(key=f'clinical-content-{pack["version"]}-{source["id"]}-{topic["id"]}-{audience.lower()}', content=content, source_overdue=overdue)
