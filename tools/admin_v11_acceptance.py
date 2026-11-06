"""Build the user-reviewable V11 comparison from the frozen source catalog."""
import argparse
import html
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
SOURCE_SHA='2f6bebbe83b43be974453caf48061370d7c654a404c08dbb3d0c283590c21bd7'
OPEN={
 '12-02-04':'原生字段权限级已生效；同一权限级内任意隐藏、掩码和自由组合患者/疗程策略尚未实现，界面明确阻断不支持配置。',
 '12-02-05':'打印/导出动作独立授权已生效；同级字段任意脱敏和自定义输出字段策略尚未统一接入全部业务API，沿用原生字段守卫。',
 '12-02-06':'机构、科室、患者、门诊就诊及住院来源按实际原生Link与既有白名单核验；私有康复疗程授权策略仍待开发，不会生成无效User Permission冒充授权。',
 '12-02-08':'独立审批及当前会话撤销/到期校验已实现；审批与实际激活为两个步骤，尚未与文档的确认授权后应用权限完全一致。尚未支持的私有疗程与同级字段策略不能批准生效。',
 '12-02-10':'岗位角色、原生字段权限级和独立输出矩阵可真实发布；目前审批与实际激活分步进行，与文档发布动作即使角色可分配仍有差异。不支持的自定义范围不计入完成验收。',
}
EXTERNAL={
 '12-01-09':'继续使用Frappe院内登录。SSO及院方身份平台适配按实际接入核验，本页不伪造认证结果。',
 '12-05-02':'厂商适配未确定时保持NotConfigured；配置登记不表示外部连接成功。',
 '12-05-06':'可核对当前CA/归档原始请求及回执；外部厂商未接入时不生成签章成功或归档成功结论。',
 '12-05-07':'检查来源及授权沿用实际LIS/PACS来源；院方厂商接通和授权凭证仍须真实联调。',
 '12-05-08':'数据卡与患者服务交换按原请求和当前身份权限核验；未知结果不自动补传。外部通道未配置时明确阻断。',
 '12-05-09':'接口版本样例核对已实现；正式端到端兼容验证仍依赖实际厂商适配。',
 '12-05-10':'正式迁移执行器、源系统窗口和回退条件须在医院真实环境联调；本轮仅来源检查与证据登记。',
 '12-05-11':'可核对当前可读来源的实际标识、关系及附件；全量迁移验证依赖已接入的正式迁移执行器。',
 '12-05-12':'正式切换保持受控阻断，须先取得实际迁移、校验、备份与医院切换批准证据。',
 '12-06-04':'已实现本人的批准窗口、只读/修复范围、实际会话编号、PDF及录像关联登记；外部录像平台未接入，不声称已调阅或验证录像。',
 '12-07-06':'备份策略登记和来源核对已实现；实际备份须由服务器工具提供真实执行证据。',
 '12-07-07':'隔离恢复需医院批准的目标白名单与实际恢复工具；本轮未自动新增恢复目标或恢复生产数据。',
 '12-07-10':'计划审批与实际发布/回滚记录分离；网页不自动执行服务器部署命令。',
}

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--commit',required=True);p.add_argument('--verification',required=True);p.add_argument('--deployed',action='store_true');args=p.parse_args()
    catalog=json.loads((ROOT/'rehab/admin_catalog.json').read_text(encoding='utf-8'))
    checks=json.loads(Path(args.verification).read_text(encoding='utf-8'))
    states=[state for menu in catalog for state in menu['states']]
    assert len(states)==72 and sum(len(s['views']) for s in states)==114
    blocks=[]
    for menu in catalog:
        rows=[]
        for state in menu['states']:
            ident=state['id'];note=OPEN.get(ident) or EXTERNAL.get(ident) or '已按原文入口、当前对象、动作及结果建立页面；验证范围见本报告的实际测试证据。'
            status='仍有内部差距' if ident in OPEN else '含外部条件' if ident in EXTERNAL else '已核对'
            views='、'.join(view['title'] for view in state['views'])
            requirements='<br>'.join(html.escape(row) for row in state.get('requirements',[]))
            rows.append(f'<tr data-state="{status}"><td>{ident}</td><td><strong>{html.escape(state["title"])}</strong><p>{html.escape(views)}</p><details><summary>V11 原文要点</summary>{requirements}</details></td><td>{status}</td><td>{html.escape(note)}</td></tr>')
        blocks.append(f'<section><h2>{html.escape(menu["title"])}</h2><table><thead><tr><th>编号</th><th>页面与子视图</th><th>核对状态</th><th>边界与差异</th></tr></thead><tbody>{"".join(rows)}</tbody></table></section>')
    proof=''.join(f'<li>{html.escape(str(key))}：{html.escape(str(value))}</li>' for key,value in checks.items())
    output=Path(args.output);output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text('''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>V11 系统管理核对与验收对照</title><style>body{font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif;color:#18354d;margin:0;background:#f4f7fa}main{max-width:1240px;margin:auto;padding:30px}h1{font-size:28px}h2{font-size:21px}section,.card{background:white;padding:24px;margin:20px 0;border:1px solid #dce5ee;border-radius:10px}.notice{border-left:5px solid #d49b20;background:#fff9ec;padding:16px}table{border-collapse:collapse;width:100%;table-layout:fixed}th,td{text-align:left;vertical-align:top;border-bottom:1px solid #e2e9f0;padding:12px}th{background:#eef3f8}th:nth-child(1){width:90px}th:nth-child(3){width:100px}p{margin:6px 0;color:#536a7c}input,select{font:inherit;padding:8px;border:1px solid #b9cad8;border-radius:6px;max-width:100%}details{font-size:13px;margin-top:10px}code{overflow-wrap:anywhere}a{color:#1765ba}@media(max-width:700px){main{padding:12px}section{padding:12px;overflow:auto}table{min-width:850px}}</style><main><h1>V11 系统管理核对与验收对照</h1>'''+
        f'<p>范围：7 个菜单，72 个页面状态，114 个主/详情视图。部署状态：{"已部署" if args.deployed else "独立测试环境，待发布"}。</p><p>对应代码：<code>{html.escape(args.commit)}</code></p>'+
        '<div class="notice"><strong>尚不能认定与 V11 完全一致。</strong><br>已修复页面和多项真实业务差异。主要内部差异包括：同级敏感字段的任意脱敏策略，私有康复疗程范围在患者、临床、治疗、文书和输出接口中的统一授权，以及角色/临时授权审批与实际激活仍分步办理。未实现项明确阻断，未用范围说明或假回执替代实际权限。视图通过仅代表已执行的结构和交互检查，不代表全部业务条件通过。</div>'+
        '<div class="card"><h2>验证与部署证据</h2><ul>'+proof+'</ul><p>业务测试仅在独立测试站使用明确标记的演示数据；未将测试账号、患者或待办写入生产。</p><p>页面结构通过不代表每个外部平台已接通。HIS、CA、归档、正式迁移及录像平台继续按真实配置和回执显示。</p><p>一处有意调整：审计事件的“当时授权”在原事件的只读历史快照中打开，保留机构和事件上下文，不进入可编辑的授权目录。</p></div>'+
        '<div class="card"><label>搜索页面 <input id="query" placeholder="名称、编号、功能"></label> <label>状态 <select id="status"><option value="">全部</option><option>仍有内部差距</option><option>含外部条件</option><option>已核对</option></select></label></div>'+''.join(blocks)+
        f'<p>原文：康复系统完整功能说明V11.docx；SHA-256：<code>{SOURCE_SHA}</code>。原文演示人名、日期与业务编号仅作设计参照，运行界面读取当前授权的真实业务来源。</p></main><script>function filter(){{const q=document.querySelector("#query").value.toLowerCase(),s=document.querySelector("#status").value;document.querySelectorAll("tbody tr").forEach(r=>r.hidden=!(r.textContent.toLowerCase().includes(q)&&(!s||r.dataset.state===s)))}}document.querySelector("#query").oninput=filter;document.querySelector("#status").onchange=filter;</script></html>',encoding='utf-8')
    print(str(output))

if __name__=='__main__':main()
