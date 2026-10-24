"""An isolated local executable receives only the anonymous solver protocol."""
from pathlib import Path
import json,os,subprocess
import frappe


def run_solver(payload):
    configured=frappe.conf.get('rehab_optimizer_python')
    if not isinstance(configured,str) or not configured or not Path(configured).is_absolute() or not Path(configured).is_file():
        frappe.throw('尚未配置本机排程求解运行环境，请联系系统管理员。')
    encoded=json.dumps(payload,separators=(',',':')).encode('utf-8')
    if len(encoded)>4*1024*1024:frappe.throw('本次完整排程模型过大，请缩小日期或资源范围。')
    script=Path(__file__).with_name('solver_cli.py').resolve()
    try:
        process=subprocess.run([configured,str(script)],input=encoded,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            timeout=int(payload['seconds'])+15,check=False,env={key:value for key,value in os.environ.items() if key not in ('PYTHONPATH','PYTHONHOME')})
    except (OSError,subprocess.TimeoutExpired):frappe.throw('排程求解未能在时限内返回，未创建治疗任务，请调整范围后重试。')
    if process.returncode or len(process.stdout)>1024*1024:frappe.throw('排程求解服务未返回有效结果，未创建治疗任务。')
    try:result=json.loads(process.stdout)
    except (ValueError,TypeError):frappe.throw('排程求解结果格式无效，未创建治疗任务。')
    if result.get('schema')!='rehab-solver-result-v1' or result.get('version')!='9.15.6755' or result.get('status') not in ('OPTIMAL','FEASIBLE','INFEASIBLE','UNKNOWN'):
        frappe.throw('排程求解状态或版本无效，未创建治疗任务。')
    if result['status'] in ('OPTIMAL','FEASIBLE') and len(result.get('assignments',[]))!=len(payload['jobs']):
        frappe.throw('排程求解返回不完整方案，未创建治疗任务。')
    return result
