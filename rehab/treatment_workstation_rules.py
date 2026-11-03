"""Task receipt is separate from clinical execution and financial outcomes."""
STATES = {
    'Scheduled': ('pending', '待领取'),
    'Accepted': ('accepted', '待执行'),
    'Completed': ('completed', '已完成'),
    'Not Completed': ('unfinished', '未完成'),
    'Cancelled': ('cancelled', '已取消'),
}
TABS = ('', 'pending', 'accepted', 'running', 'completed', 'unfinished')


def state(status,execution_status=None):
    if status=='Accepted' and execution_status in ('Running','Ended','Interrupted'):
        return {'Running':('running','执行中'),'Ended':('recorded','已结束 · 待临床提交'),'Interrupted':('unfinished','已中断 · 待交接')}[execution_status]
    if status not in STATES:
        raise ValueError('任务状态无法核对。')
    return STATES[status]


def tab_matches(status, tab,execution_status=None):
    if tab not in TABS:
        raise ValueError('治疗任务视图无效。')
    key, _ = state(status,execution_status)
    return not tab or key == tab or (tab == 'unfinished' and key == 'cancelled')


def task_context_matches(task, order, patient, encounter, episode_orders=None):
    from rehab.treatment_hold_rules import order_encounter
    return bool(order and task.get('patient') == patient == order.get('patient')
        and task.get('company') == order.get('company')
        and order.get('care_setting') == 'Bedside'
        and order_encounter(order) == encounter and encounter.startswith('ip:')
        and (episode_orders is None or order.get('name') in episode_orders))
