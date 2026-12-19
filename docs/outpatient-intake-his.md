# 康复门诊挂号与主索引接入

本接口接收医院适配程序推送的当日挂号。部署代码本身不启用任何院方连接。站点没有配置授权来源时，所有交换请求均被拒绝。康复应用不会主动连接院方系统。

## 接入前核对

1. 医院在隔离站确认机构、科室、医生、接诊类型的本地名称或记录编号。适配程序负责转换院方的原始字段和代码。
2. 准备独立启用的 Frappe System User，仅用于该集成。使用 Frappe 认证和 HTTPS，密钥存放于院内凭据管理系统。无需授予该账号管理员角色或完整病历访问权。不要使用 Guest、Administrator、护士或医生的个人账号。
3. 仅在明确授权的站点设置 `rehab_intake_his`。下列内容为配置格式示例，虚拟来源默认关闭。管理员完成核对后方可将相应的 `enabled` 改为 1。禁用时改回 0，并按院内流程撤销凭据。

```json
{
  "rehab_intake_his": {
    "adapter@example.invalid": {
      "enabled": 0,
      "source": "HOSPITAL-A",
      "company": "示例医院",
      "departments": ["康复科"]
    }
  }
}
```

来源标识和机构共同确定编号的命名空间。更换系统账号时保持来源标识稳定。不要在两个独立主索引系统之间复用来源标识。

## 挂号推送

发送 `POST /api/method/rehab.intake_hub.exchange`，请求头使用 `Content-Type: application/json` 及站点已授权的 Frappe 认证。以下数据全部虚构，日期须换成医院站点当天。调用方无需传入本地患者号。

```json
{
  "data": {
    "action": "register",
    "registration_id": "OP-000078",
    "mpi_id": "MPI-000123",
    "department": "康复科",
    "date": "2026-12-19",
    "practitioner": "HLC-PRAC-2026-00001",
    "appointment_type": "普通门诊",
    "visit_type": "初诊",
    "profile": {
      "first_name": "示例患者",
      "sex": "Female",
      "dob": "1980-02-09"
    }
  }
}
```

| 字段 | 约定 |
| --- | --- |
| registration_id、mpi_id | 字符串，1 至 80 位，以字母或数字开头，允许 ASCII 字母数字及 `./:_-`。保留前导零 |
| department、practitioner、appointment_type | 本地医疗科室、医务人员和接诊类型的 name。机构由配置确定 |
| date、visit_type | 站点当天 YYYY-MM-DD，初诊或复诊 |
| profile | 完整姓名 first_name、性别 Male / Female / Other、出生日期 dob。仅接收这三个字段 |

首次成功返回 `{"message":{"status":"pending"}}`。同一编号、同一内容可重试。重复编号内容不同会被拒绝。未知字段、越权科室、机构或医生不符、日期不符等错误须先纠正。不要将鉴权头或患者载荷记录到应用日志。

## 查状态与撤销

使用同一路径，查询请求为 `{"data":{"action":"status","registration_id":"OP-000078"}}`。将 action 改为 `cancel` 可撤销待核对挂号。结果只返回状态，不含本地患者号、就诊号或诊疗资料。

| 状态 | 含义 |
| --- | --- |
| unknown | 所属来源未找到该编号 |
| pending | 已收到，等待登记员核对 |
| accepted | 已建门诊。撤销请求不会改变已完成的登记 |
| rejected | 登记员退回。更正后请使用新的挂号编号 |
| cancelled | 已由来源系统撤销 |

## 登记、关联和异常

- 在「患者登记与接诊 → 候诊管理 → 接待服务」按机构与科室核对。同一医院和来源的外部主索引首次接收时，由登记员根据现场凭证选定或新建 Patient。候选按姓名、性别和出生日期比对，同名不自动关联。创建档案使用原始登记查重与授权规则。
- 后续挂号使用已确认的绑定。外部主索引与本地身份不一致、主索引合并状态变化或同一来源尝试为本地患者再绑其他主索引时停止办理。请先经院内身份管理流程核实。接口不自动合并、拆分或更改主索引。
- 同一科室已有进行中门诊时阻止创建。已跨日的申请只能退回。正式接收后如需退诊，由登记员按原门诊流程办理。收费、入出院、治疗预约与临床接诊仍各自办理。
- 康复侧使用已有 Rehab Patient Operation 留存交换与办理依据。HIS 载荷使用站点加密密钥封装，备份与保留按医院数据管理要求执行。自助预登记的待核对资料单独在站点缓存中加密保存，最长两小时，缓存被清空后须重新填表。
- 隔离验证见 `tests/integration/test_console_workstations.py` 的 `test_intake_services`。使用合成数据和临时配置，回滚临床记录。真实院方字段转换、网络、凭据、终端和双方联合验收须由院方另行安排。
