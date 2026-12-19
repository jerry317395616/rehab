"""Data contract shared by assisted registration and the HIS inbox."""

from datetime import date
import re


def profile(values, today):
    if not isinstance(values, dict) or set(values) != {"first_name", "sex", "dob"}:
        raise ValueError("请填写姓名、性别、出生日期。")
    name, sex, dob = (values[k] for k in ("first_name", "sex", "dob"))
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[^<>\x00-\x1f]{1,80}", name)
        or not name.strip()
    ):
        raise ValueError("请核对姓名。")
    if sex not in ("Male", "Female", "Other"):
        raise ValueError("请核对性别。")
    try:
        if date.fromisoformat(dob).isoformat() != dob or dob > today:
            raise ValueError()
    except ValueError, TypeError:
        raise ValueError("请核对出生日期。") from None
    return dict(first_name=name.strip(), sex=sex, dob=dob)


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./:_-]{0,79}", value):
        raise ValueError("外部编号格式无效。")
    return value


def matches(values, name, sex, dob):
    return (values["first_name"], values["sex"], values["dob"]) == (name, sex, str(dob))


def valid_token(text):
    return isinstance(text, str) and bool(re.fullmatch("[A-Za-z0-9_-]{43}", text))
