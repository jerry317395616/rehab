# V14 专科设备与科研接入

专科工作区入口为 `/rehab/05/01` 至 `/rehab/05/06`。设备协议绑定原康复资源，临床会话绑定原治疗或评估任务，科研会话绑定项目和受试者编码。科研身份映射经独立岗位核验，与采集、分析和导出分开保存。

院方在专科设置中维护并审核设备资源、协议版本、模式、单位及适用范围。治疗医嘱的专科处方范围使用 `rehab-prescription-v2` 冻结穴位与侧别、设备与模式、VR 场景与难度。既往 `rehab-prescription-v1` 处方仍按原签署版本核验。

接入程序由医院服务器安装。Frappe 应用通过 `rehab_specialty_provider_modules` 注册 Python 模块路径，站点配置 `rehab_specialty_provider` 指向其中一个已注册模块。当前无厂商接口资料，现场状态为未配置。

| 方法 | 约定 |
| --- | --- |
| `submit(operation, request_key, binding)` | 使用原请求键进行幂等提交。回执包括操作、请求键、绑定摘要、厂商回执号和真实状态。 |
| `query(operation, request_key, binding)` | 查同一个原请求。网络异常后的结果保持待核对。 |
| `pull(binding, after_sequence, limit)` | 只读获取设备真实片段与事件。返回冻结绑定摘要、连接状态、片段及事件数组。 |

采集操作使用 `capture_start` 和 `capture_stop`。VR 操作使用 `vr_start`、`vr_adjust` 和 `vr_stop`。科研联动使用 `research_control`，进入此操作前需完成本会话的专业批准、独立技术核验和现场确认。VR 启动回执与设备停止回执分别保存，设备必须自行实现适用的本地停止和单次时长约束。

结构化离线文件包含 `binding`、`segments` 和可选的原始 `ended_at`。绑定含 `session`、`resource`、`subject`、`task`、`patient`、`encounter`，其中无关的业务标识使用空字符串。每个片段含 `key`、`sequence`、毫秒精度的 `captured_at`、`unit`、`sample_rate` 及通道名到实际样本数组的 `channels`。文件与原会话不一致时形成隔离证据，正常片段按序号及内容摘要留存。

内置 `SignalStats-1` 使用原单位分组统计，`Spectrum-1` 使用实际完整窗生成频谱。分析版本保留输入摘要、排除范围及配置版本。项目批准文件、科研同意有效期及用途在采集、分析、控制和导出时按对应范围重新核验。
