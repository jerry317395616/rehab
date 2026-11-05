"""Keep failed savepoint rows from publishing rolled-back clinical events."""
def snapshot(database,local):
    callbacks=[]
    for key in ('before_commit','after_commit','before_rollback','after_rollback'):
        manager=getattr(database,key,None)
        if manager is not None:callbacks.append((manager,list(manager._functions)))
    return callbacks,list(local._realtime_log) if hasattr(local,'_realtime_log') else None


def restore(state,local):
    callbacks,events=state
    for manager,original in callbacks:
        manager.reset()
        for function in original:manager.add(function)
    if events is None:
        if hasattr(local,'_realtime_log'):delattr(local,'_realtime_log')
    else:local._realtime_log=events
