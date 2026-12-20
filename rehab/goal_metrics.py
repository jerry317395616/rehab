"""Numeric distance from an explicit baseline. Outcome remains a clinician's decision."""

from decimal import Decimal, InvalidOperation, ROUND_DOWN


def number(value, label):
    if type(value) not in (int, float):
        raise ValueError(f"请填写{label}。")
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"{label}无效。") from None
    if not d.is_finite() or d.copy_abs() > 1_000_000_000 or d.as_tuple().exponent < -6:
        raise ValueError(f"{label}须为绝对值不超过十亿的数字，最多六位小数。")
    return d


def metric(data):
    if not isinstance(data, dict) or set(data) != {"label", "unit", "baseline", "target"}:
        raise ValueError("请完整填写量化指标、单位、基线值和目标值。")
    out = {}
    for key, size, hint in (("label", 60, "指标名称"), ("unit", 20, "单位")):
        text = data[key]
        if not isinstance(text, str) or not 0 < len(text.strip()) <= size:
            raise ValueError(f"请核对{hint}。")
        out[key] = text.strip()
    if number(data["baseline"], "基线值") == number(data["target"], "目标值"):
        raise ValueError("基线值与目标值相同，无法计算变化。维持类目标请用文字描述。")
    return dict(out, baseline=data["baseline"], target=data["target"])


def progress(indicator, actual):
    if not indicator:
        if actual is not None:
            raise ValueError("文字目标不能记录量化实测值。")
        return None
    start = number(indicator["baseline"], "基线值")
    finish = number(indicator["target"], "目标值")
    ratio = (number(actual, "本次实测值") - start) / (finish - start)
    return int(
        (max(Decimal(0), min(Decimal(1), ratio)) * 100).to_integral_value(rounding=ROUND_DOWN)
    )
