"""Compare frozen observations. No score conversions or inferred clinical thresholds."""

from collections import Counter, defaultdict
from decimal import Decimal

from rehab.assessment_rules import advanced_rules, digest

STAGES = {"Initial": "初评", "Interim": "中评", "Final": "终评"}


def signature(template, fingerprint, visit, course, result, answers):
    norm = result.get("norm") or {}
    return digest(
        [
            template,
            fingerprint,
            visit,
            course,
            result.get("direction", "Descriptive"),
            result.get("applicability"),
            norm.get("id"),
            norm.get("version"),
            answers,
        ]
    )


def axes(snapshot):
    rules = advanced_rules(snapshot) or {}
    raw = {r["parameter"]: r for r in snapshot["parameters"]}
    weights = {r["item"]: Decimal(r["weight"]) for r in rules.get("questions", [])}
    output = []
    for group in rules.get("dimensions", []):
        bounds = {}
        for label, key in (("low", "minimum_score"), ("high", "maximum_score")):
            bounds[label] = float(
                sum(
                    Decimal(raw[name][key]) * weights.get(name, Decimal(1))
                    for name in group["items"]
                )
            )
        output.append(dict(label=group["label"], **bounds))
    return output


def observation(row, snapshot, template, visit, course):
    result = row.get("rule_result") or {}
    direction = result.get("direction", "Descriptive")
    dims = {d["id"]: d["score"] for d in result.get("dimensions", [])}
    states = {}
    items = []
    for r in row["responses"]:
        state = r.get("answer_state") or ("Answered" if r["answered"] else "Unanswered")
        states[r["parameter"]] = state
        items.append(
            dict(
                value=r["score"] if state == "Answered" else None,
                state=state,
                label=r.get("selected_label"),
            )
        )
    dimension_scores = []
    for d in (advanced_rules(snapshot) or {}).get("dimensions", []):
        complete = all(states[i] == "Answered" for i in d["items"])
        dimension_scores.append(float(dims[d["id"]]) if complete else None)
    grade = (result.get("grades") or {}).get("total") or {}
    point = dict(
        name=row["name"],
        stage=row["stage"],
        at=row.get("assessed_at") or "",
        worker=row["submitted_by"],
        score=row["total_score"],
        grade=grade.get("label"),
        conclusion=row["conclusion"],
        advice=row["recommendations"],
        dimensions=dimension_scores,
        items=items,
    )
    return dict(
        point=point,
        token=signature(template, row["template_digest"], visit, course, result, states),
        record=row["record_digest"],
        version=(row.get("scoring_rule") or {}).get("version"),
        title=row["template"],
        axes=axes(snapshot),
        items=[
            r["parameter"]
            if not r.get("description") or r["description"] == r["parameter"]
            else r["parameter"] + " · " + r["description"]
            for r in row["responses"]
        ],
        fingerprint=row["template_digest"],
        direction=direction,
        visit=visit,
        course=course,
        template=template,
    )


def describe(group):
    points = group["points"]
    start, last = points[0], points[-1]
    baseline = "初评" if start["stage"] == "Initial" else "首次可见评分"
    delta = None
    change = "暂无可比分差"
    summary = f"{group['title']}（{group['fingerprint'][:10]}）"
    if len(points) > 1:
        delta = last["score"] - start["score"]
        if delta == 0:
            change = "持平"
        elif group["direction"] in ("HigherBetter", "HigherWorse"):
            change = "改善" if (delta > 0) == (group["direction"] == "HigherBetter") else "下降"
        else:
            change = "仅显示分差"
        summary += f"　{baseline} {start['at'][:10]} {start['score']} 分，最近{STAGES[last['stage']]} {last['at'][:10]} {last['score']} 分，分差 {delta:+d}。"
        summary += (
            "未指定改善方向。" if change == "仅显示分差" else f"按量表计分方向判断为{change}。"
        )
    else:
        summary += f"　{STAGES[start['stage']]} {start['at'][:10] or '时间未核实'} {start['score']} 分。暂无可比记录。"
    if len(points) > 1 and group["direction"] in ("HigherBetter", "HigherWorse"):
        prior = points[-2]["score"]
        step = last["score"] - prior
        if step and (step > 0) != (group["direction"] == "HigherBetter"):
            group["warning"] = (
                group.get("warning", "")
                + f" 最近一次较前次 {step:+d} 分，按该版计分方向提示下降，请核对。"
            ).strip()
            summary += f"最近一次较前次 {step:+d} 分，按该版计分方向提示下降，请核对。"
    group.update(baseline=0, delta=delta, change=change, summary=summary)


def series(observations):
    counts = Counter((r["token"], r["point"]["at"]) for r in observations)
    signatures = defaultdict(set)
    for row in observations:
        signatures[row["visit"], row["template"]].add(row["token"])
    groups = {}
    for row in sorted(observations, key=lambda r: (r["point"]["at"], r["point"]["name"])):
        p = row["point"]
        key = row["token"]
        warning = ""
        if not p["at"]:
            warning = "实际评估时间未核实，本次记录单独展示。"
            key = digest([key, p["name"]])
        elif counts[key, p["at"]] > 1:
            warning = "有多份同一时刻的评估，无法核对先后，本次记录单独展示。"
            key = digest([key, p["name"]])
        elif len(signatures[row["visit"], row["template"]]) > 1:
            warning = "量表版本、疗程、适用范围或有效作答项不同的记录已分组展示。"
        if key not in groups:
            groups[key] = dict(
                id=key,
                points=[],
                warning=warning,
                goals=[],
                _sources=[],
                _course=row["course"],
                **{
                    k: row[k]
                    for k in (
                        "title",
                        "visit",
                        "direction",
                        "fingerprint",
                        "axes",
                        "items",
                        "version",
                    )
                },
            )
        groups[key]["points"].append(p)
        groups[key]["_sources"].append(row["record"])
    for group in groups.values():
        describe(group)
    return sorted(groups.values(), key=lambda g: g["points"][-1]["at"], reverse=True)
