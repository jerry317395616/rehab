"""Vendor boundary. Only server-installed adapters can send or query requests.

An adapter implements submit(operation, request_key, binding) and query with
the same arguments. request_key is idempotent across retries. submit must
return the provider's actual receipt or Accepted with a provider reference.
Unknown transport outcomes are reconciled with query before any retry.
The read-only pull(binding, after_sequence, limit) interface returns the
adapter's actual device events and raw fragments with the binding digest.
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


def pull(binding, after_sequence):
    service = adapter()
    if service is None or not callable(getattr(service, 'pull', None)):
        frappe.throw('尚未配置此设备的只读数据适配接口。')
    try:
        packet = service.pull(binding, after_sequence, 20)
    except (TimeoutError, ConnectionError):
        return dict(link='Disconnected', segments=[], events=[])
    packet = obj(packet, {'binding_digest', 'link', 'segments', 'events'},
                 {'binding_digest', 'link', 'segments', 'events'})
    if packet['binding_digest'] != digest(binding):
        frappe.throw('设备数据绑定摘要不一致。')
    choose(packet['link'], {'Connected', 'Disconnected'}, '设备连接状态')
    if not isinstance(packet['segments'], list) or len(packet['segments']) > 20:
        frappe.throw('设备单次返回片段数超限。')
    if not isinstance(packet['events'], list) or len(packet['events']) > 50:
        frappe.throw('设备单次返回事件数超限。')
    return packet
