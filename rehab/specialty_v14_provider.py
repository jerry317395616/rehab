"""Vendor boundary. Only server-installed adapters can send or query requests.

An adapter implements submit(operation, request_key, binding) and query with
the same arguments. request_key is idempotent across retries. submit must
return the provider's actual receipt or Accepted with a provider reference.
Unknown transport outcomes are reconciled with query before any retry.
"""
import frappe

from rehab.assessment_rules import digest
from rehab.specialty_v14_inputs import choose, code, note, obj, when

OPERATIONS = {'capture_start', 'capture_stop', 'vr_start', 'vr_adjust', 'vr_stop', 'research_control'}


def adapter():
    path = frappe.conf.get('rehab_specialty_provider')
    if not path:
        return None
    if path not in frappe.get_hooks('rehab_specialty_provider_modules'):
        frappe.throw('配置的设备适配器尚未通过应用注册。')
    return frappe.get_module(path)


def status():
    return 'Configured' if adapter() else 'Not Configured'


def result(operation, request_key, binding, query=False):
    choose(operation, OPERATIONS, '设备操作')
    provider = adapter()
    if not provider:
        return dict(status='Not Configured', request_key=request_key)
    call = provider.query if query else provider.submit
    try:
        reply = call(operation, request_key, binding)
    except (TimeoutError, ConnectionError):
        return dict(status='Unknown', request_key=request_key)
    reply = obj(reply, {'operation', 'request_key', 'binding_digest', 'provider_ref', 'status',
                        'occurred_at', 'device_stopped', 'effective_round', 'error_code'},
                {'operation', 'request_key', 'binding_digest', 'provider_ref', 'status'})
    if (reply['operation'], reply['request_key'], reply['binding_digest']) != (operation, request_key, digest(binding)):
        frappe.throw('设备回执与原操作、会话或冻结参数不一致。')
    choose(reply['status'], {'Accepted', 'Succeeded', 'Rejected', 'Unknown'}, '设备回执状态')
    code(reply['provider_ref'], '设备回执编号')
    if reply['status'] == 'Succeeded':
        when(reply.get('occurred_at'), '设备回执时间', milliseconds=True)
    if 'error_code' in reply:
        note(reply['error_code'], '设备故障编号', limit=100)
    return reply
