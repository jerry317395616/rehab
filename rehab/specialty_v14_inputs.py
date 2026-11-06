"""Bounded input validation shared by clinical and research workflows."""
from datetime import datetime
import json
import math
import re

import frappe
from frappe.utils import now_datetime

from rehab.patient_v7_api import ident


def obj(data, allowed=None, required=()):
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            frappe.throw('提交内容格式无效。')
    if not isinstance(data, dict) or (allowed is not None and set(data).difference(allowed)):
        frappe.throw('提交包含无法办理的字段。')
    if set(required).difference(data):
        frappe.throw('请填写必填信息后继续。')
    return data


def note(value, label='说明', required=True, limit=2000):
    if value is None and not required:
        return ''
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        frappe.throw(f'请填写有效的{label}。')
    return value.strip()


def choose(value, options, label):
    if not isinstance(value, str) or value not in options:
        frappe.throw(f'请选择有效的{label}。')
    return value


def confirm(data, key='confirmed'):
    if data.get(key) is not True:
        frappe.throw('请先完成本人核对。')


def when(value, label, future=False, milliseconds=False):
    if not isinstance(value, str) or len(value) > 26:
        frappe.throw(f'请填写有效的{label}。')
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo or len(value) < 10 or (milliseconds and (len(value) < 23 or stamp.microsecond % 1000)):
            raise ValueError
    except ValueError:
        frappe.throw(f'请填写有效的{label}。')
    if future and stamp <= now_datetime():
        frappe.throw(f'{label}必须晚于当前时间。')
    return stamp.isoformat(sep=' ', timespec='milliseconds' if milliseconds else 'seconds')


def codes(data, label, maximum=30):
    if not isinstance(data, list) or len(data) > maximum or any(not isinstance(item, str) for item in data):
        frappe.throw(f'{label}格式无效。')
    values = list(dict.fromkeys(ident(item, label) for item in data))
    if len(values) != len(data):
        frappe.throw(f'{label}不能重复。')
    return values


def code(value, label='研究编码'):
    value = note(value, label, limit=50)
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{1,49}', value):
        frappe.throw(f'{label}只允许字母、数字、下划线和短横线。')
    return value


def number(value, label, low=None, high=None, integer=False):
    if type(value) not in (int, float) or not math.isfinite(value) or (
        integer and type(value) is not int
    ) or (low is not None and value < low) or (high is not None and value > high):
        frappe.throw(f'{label}超出有效范围。')
    return value
