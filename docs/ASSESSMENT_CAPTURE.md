# 评估设备接入与隔离验收 · P2-3

本接口接受医院网关推送的单次结构化测量结果。采集会话只读，不能控制设备、提交评估、签发结论或计费。当前不提供厂商驱动、离线补传、连续波形、图片和原始 PDF 解析。

## 启用清单

| 院方提供或核对 | 对应位置 |
| --- | --- |
| 厂家、型号、设备唯一标识、固件和协议版本，原始记录编号是否稳定 | 在「设备台账」核对启用状态、所属机构和医疗科室、设备标识、巡检及维保。配置引用 Rehab Resource 的 name 和 equipment_identifier |
| 机构、科室、量表、批准版本、映射审批依据和验收人 | 量表须已发布，使用 Patient Assessment Template 的 name 和当前 Rehab Assessment Profile 的 content_digest。评估任务冻结版本必须与发布版本一致 |
| 一份正常报文及单位、精度、异常标记、采集时间规则 | 每项确认源字段、单位、接收上下界、缺失值和错误码。错误码须由适配器识别并拒绝，不能当作正常值。量表题目只接受明确批准的逐题整数原始分 |
| 网关身份、设备验签资料、现场身份核对方式和时钟同步方案 | 使用专用 Frappe System User 及有效的「设备网关」个人专项授权。不能使用 Administrator、System Manager 或康复六岗位账号。不给网关开放患者和评估任务查询权限 |
| 适配验证 | 安装唯一的 `rehab_v13_device_batch_verifier` 验签适配，完成下述隔离测试后再配置生产映射。网关通过 HTTPS 使用 Frappe 身份认证，凭据仅留在本院网关和密钥管理系统 |

院方尚未交付协议时，保持映射为空。设备接收入口将显示未配置原因，不影响手工评估。请勿填入虚构设备、真实患者样本或测试密钥。

## 站点配置

站点配置项 `rehab_assessment_devices` 是列表，由部署人员依据医院审批记录维护。下例均为隔离占位值。真实编号取自当前站点，不能使用显示别名。每个机构、科室、量表版本和设备组合只登记一次。修改后按部署流程刷新服务配置。

```json
{
  "rehab_assessment_devices": [{
    "company": "QA机构",
    "department": "QA科室",
    "template": "QA量表",
    "profile_digest": "替换为审核发布版本的内容摘要",
    "approval": "QA-仅供隔离",
    "device": "QA-DEVICE-01",
    "identifier": "QA-HW-01",
    "protocol": "demo-v1",
    "firmware": "test",
    "gateway": "gateway@example.invalid",
    "fields": [
      {"source":"raw","label":"合成测量","unit":"u","min":"-1","max":"5"},
      {"source":"item","label":"合成原始分","unit":"分","min":0,"max":2,"idx":1,"parameter":"题甲"}
    ]
  }]
}
```

每台设备配置 1 至 40 个字段。没有 `idx` 和 `parameter` 的字段只作参考。直接引用到草稿时两者必须同时指定，题号从 1 开始，题名、分值范围及选项必须符合该量表，单位必须是「分」。不支持用原始测量值推算评分、自动换算单位、覆盖已答项目、给跳过题补分或重复映射题目。若只需留存测量结果，全部字段均按参考配置。

## 设备网关

1. 评估执行人在工作站核对患者和设备，选择「开始接收」。一个会话仅接收一条结果，窗口为 15 分钟。二维码中只有 32 位会话编号。医院网关应在设备端独立核对患者、就诊和任务身份，不得通过本接口反查身份。
2. 网关向 `POST /api/method/rehab.assessment_capture.receive` 发送 `application/json`。仅接受下列结构。时间使用医院站点时区，精确到秒，不能早于会话开始或晚于服务器当前时间。时间、编号和字段必须替换为实际值。就诊键按门诊 `pe:<Patient Encounter 编号>` 或住院 `ip:<Inpatient Record 编号>` 提供。
3. 服务端调用唯一已安装的 `rehab_v13_device_batch_verifier(device, session, [packet])`。适配器必须独立核验实际请求的厂商签名、设备物理身份、会话绑定、完整报文、时间及重放约束，核验成功才可返回等值的单元素列表。验签失败须拒绝。原有治疗会话适配器须明确支持评估会话，不能原样放行输入。隔离测试的模拟验签仅存在于测试代码中。

```json
{
  "data": {
    "device":"QA-DEVICE-01",
    "identifier":"QA-HW-01",
    "protocol":"demo-v1",
    "firmware":"test",
    "session":"0123456789abcdef0123456789abcdef",
    "task":"QA-TASK-01",
    "patient":"QA-PATIENT-01",
    "encounter":"pe:QA-VISIT-01",
    "record_id":"QA-001",
    "captured_at":"2026-12-20 09:01:00",
    "measurements":{
      "raw":{"value":"0.25","unit":"u"},
      "item":{"value":2,"unit":"分"}
    }
  }
}
```

单次 data 对象上限 32 KiB。记录号允许 1 至 96 位 ASCII 字母、数字和 `._:-`，首位必须为字母或数字。十进制数据用字符串或整数，整数部分最多 12 位，小数部分最多 8 位，禁用科学计数法。源字段必须齐全，不能添加未知字段。

| 返回 | 网关处理 |
| --- | --- |
| `message.status = received` | 已接收，保留 `message.receipt`。等待医护核对 |
| `message.status = isolated` | 已隔离，记录编号已占用。停止重发，由医护核对后结束接收，新的测量须使用新的编号及会话 |
| `message.reused = true` | 同一设备、原始编号、内容及会话重试，返回原回执。相同编号改写内容被拒绝 |
| 认证、验签、绑定、过期或版本错误 | 不采纳。核对账号、设备与映射配置，必要时结束旧会话。不要将患者资料写入错误日志 |

## 工作站与追溯

执行人通过 `GET /api/method/rehab.assessment_capture.status?name=<任务号>` 获取设备、当前会话及最近 20 次已办理记录。通过 `POST /api/method/rehab.assessment_capture.handle` 提交 `data`，包含 name、version、request_id、confirmed 和 action。open 还需 device 与 stamp，cancel 还需 reason。adopt 只提交核对决定，不接受前端传入分值。每个操作使用独立请求号，重试保持相同内容。

已验签且通过完整性检查的结果保留原值、单位、采集时间、设备、协议、固件、配置摘要、批准依据及报文摘要。隔离记录只留原因、来源关联与摘要，不把错误身份或测量值写到患者名下。医护核对采纳后，仅评分字段写入草稿；参考项可在「设备记录」查看。最终评估继续由执行人正式提交。

## 隔离验收

- 纯规则用例位于 `tests/test_assessment_capture.py`。覆盖身份、时限、单位、原始小数精度、零分、非法选项及防覆盖。
- Frappe 集成路径为 `tests/integration/test_console_workstations.py` 中的 `test_intake_handoff`。仅限关闭发信和调度的隔离测试站。使用合成设备档案、专用账号和模拟验签回执，事务结束回滚。
- 真机上线前仍需做厂商签名正反例、设备时区和漂移、断线重试、身份错配、异常编码、计量单位和原设备报告对照。由院方确认实测结果及批准范围后再启用生产配置。
