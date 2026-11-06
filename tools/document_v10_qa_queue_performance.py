"""Read-only doctor-scope queue timings and list-cache isolation checks."""
import json,time,sys,cProfile,pstats
from pathlib import Path
import frappe,rehab
O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(O/'candidate')
frappe.init('test_rehab_v10_20261106');frappe.connect()
try:
    assert frappe.conf.db_name=='test_rehab_v10_20261106' and frappe.conf.pause_scheduler
    from rehab import document_v10_api as A,document_v10_store as S
    f=json.loads(Path('/home/zyd/frappe/operations/rehab-discharge-20261102/v9-treatment-fixture.json').read_text())
    doctor=f['users']['doctor']['user'];frappe.set_user(doctor);timings=[]
    profile=cProfile.Profile() if '--profile' in sys.argv else None
    scenarios=[('01','')] if profile else [('01',''),('01',f['episode']),('02',f['episode'])]
    if profile:profile.enable()
    for menu,episode in scenarios:
        assert S.read_cache() is None
        started=time.perf_counter();result=A.queue(menu,dict(patient=f['patient'],encounter=f['encounter'],patient_episode=episode),1)
        elapsed=round(time.perf_counter()-started,3)
        assert S.read_cache() is None
        timings.append(dict(menu=menu,episode=bool(episode),seconds=elapsed,total=result['total'],page_rows=len(result['rows'])))
        print(json.dumps(timings[-1]),flush=True)
    if profile:profile.disable();pstats.Stats(profile).sort_stats('cumulative').print_stats(30)
    with S.queue_cache():
        assert S.read_cache()['actor']==doctor
        frappe.set_user('Administrator');assert S.read_cache() is None
        frappe.set_user(doctor);assert S.read_cache()['actor']==doctor
    assert S.read_cache() is None
    (O/'v10-queue-performance.json').write_text(json.dumps(dict(timings=timings,cache_scope='same actor; one synchronous read; finally restored')))
    print('V10_QUEUE_PERFORMANCE_OK')
finally:frappe.db.rollback();frappe.destroy()
