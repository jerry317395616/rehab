"""Recovery decision rules independent of Frappe transport or UI."""

OUTCOME = {'apply': 'Applied', 'reject': 'Rejected', 'cancel': 'Cancelled'}


def decision(status, requested_by, actor, action):
    if status != 'Submitted' or action not in OUTCOME or not requested_by or not actor:
        raise ValueError('申请状态或处理动作无效。')
    if action == 'cancel' and actor != requested_by:
        raise ValueError('仅申请人可以撤销待处理申请。')
    if action != 'cancel' and actor == requested_by:
        raise ValueError('申请人不能复核自己的身份恢复申请。')
    return OUTCOME[action]
