"""Cross-row checks for one order draft, independent of the visible patient list."""

from datetime import date


def check_batch(items):
    """Return earlier overlapping treatment line numbers, using the original 1-based ordinals."""
    prior = {}
    sources = {}
    assessments = {}
    overlaps = {}
    for index, item in enumerate(items, 1):
        if item["kind"] == "Assessment":
            key = item["template"], item["stage"]
            if key in assessments:
                raise ValueError(
                    f"第 {assessments[key]}、{index} 项是同阶段的相同量表，请保留一项。"
                )
            assessments[key] = index
            continue
        ref = item.get("plan_ref")
        if ref:
            key = ref["plan"], ref["line"]
            if key in sources:
                raise ValueError(f"第 {sources[key]}、{index} 项来自同一方案项目，请保留一项。")
            sources[key] = index
        try:
            start = date.fromisoformat(item["start_date"])
            end = date.fromisoformat(item["end_date"])
            if start > end:
                raise ValueError
        except ValueError, TypeError, KeyError:
            raise ValueError(f"第 {index} 项的医嘱有效期无效，请核对起止日期。") from None
        group = prior.setdefault(item["therapy_type"], [])
        related = []
        for other_index, other, first, last in group:
            if start > last or end < first:
                continue
            if (start, end, item.get("order_item"), item["sessions"]) == (
                first,
                last,
                other.get("order_item"),
                other["sessions"],
            ):
                raise ValueError(
                    f"第 {other_index}、{index} 项的治疗项目、医嘱项目、日期和次数相同，请核对并保留一项。"
                )
            related.append(other_index)
        if related:
            reason = item.get("overlap_reason")
            if not item.get("reuse_order") and (
                not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 2000
            ):
                numbers = "、".join(map(str, related))
                raise ValueError(
                    f"第 {index} 项与第 {numbers} 项的同一治疗项目有效期重叠，请在第 {index} 项填写仍需新开的临床依据（最多 2000 字）。"
                )
            overlaps[index] = related
        group.append((index, item, start, end))
    return overlaps
