"""Map patient choices to the immutable task definition, never to client-provided scores."""

from rehab.assessment_rules import score_evaluation


def answer_sheet(snapshot, choices, context, *, submit=False):
    questions = snapshot["parameters"]
    if not isinstance(choices, list) or len(choices) != len(questions):
        raise ValueError("请核对题目版本后重新填写。")
    answers = []
    values = list(choices)
    for question, choice in zip(questions, values):
        options = question.get("allowed_scores") or []
        if choice is not None and (type(choice) is not int or not 0 <= choice < len(options)):
            raise ValueError("选项无效，请按题目提供的选项作答。")
        answers.append(
            dict(
                idx=question["idx"],
                answered=int(choice is not None),
                score=options[choice]["score"] if choice is not None else None,
            )
        )
    _, _, result = score_evaluation(snapshot, answers, context=context, discard_hidden=True)
    items = []
    for i, (question, row) in enumerate(zip(questions, answers)):
        trace = result["trace"][i] if result else None
        if trace and trace["state"] == "Skipped":
            if submit and values[i] is not None:
                raise ValueError("题目已变化，请先保存并核对本次答案。")
            values[i] = None
            row.update(answered=0, score=None)
            continue
        items.append(
            dict(
                index=i,
                title=question["parameter"],
                labels=[v["label"] for v in question["allowed_scores"]],
                required=trace["required"] if trace else True,
            )
        )
    ready = bool(result["ready"]) if result else all(v is not None for v in values)
    if submit:
        score_evaluation(snapshot, answers, context=context, complete=True)
    return dict(choices=values, items=items, ready=ready), answers
