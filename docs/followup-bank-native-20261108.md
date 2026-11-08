# 科室题库、问卷组合与结构化随访（2026-11-08）

本批依据权威 HTML 第 17.01.01—17.01.04 项，在康复应用内补充独立“患者服务 / 随访题库”，并与既有随访管理的计划、任务和记录连通。只使用正式站独立演示机构的虚构身份和脚本回答，不代表真实随访、短信发送或医院 CA 验签。

## 官方组件对应关系

工程版本保持 React 19.3.1、Ant Design 6.7.0、ProComponents 3.1.14-2、Umi 4.7.31，不升级依赖。

| 业务区域 | 官方组件 | 官方参考 |
| --- | --- | --- |
| 题目、问卷及操作历史目录 | PageContainer、ProTable，服务端分页与内置搜索 | [ProTable](https://pro-components.antdigital.dev/components/table) |
| 题目和问卷新增、编辑、复制 | DrawerForm、ProFormSelect / Text / TextArea / Digit / Switch、ProFormList | [ProForm](https://pro-components.antdigital.dev/components/form) |
| 发布、停用和删除确认 | ModalForm、ProFormCheckbox、Alert | [ProForm](https://pro-components.antdigital.dev/components/form) |
| 详情与前后历史 | Drawer、ProDescriptions、ProTable、Tabs、Empty | [Ant Design](https://ant.design/components/overview-cn/) |
| 问卷来源选择与填写 | ModalForm、ProFormSelect、ProFormDigit、ProFormTextArea | [ProForm](https://pro-components.antdigital.dev/components/form) |
| 提交结果、错误及响应丢失 | message、Alert、Button；复用实际持久请求回执 | [Ant Design](https://ant.design/components/overview-cn/) |

没有新增第三方 UI 库、基础控件、主题或控件样式。QuestionFields、QuestionAnswer、BankPicker、BankSnapshot 等仅组合官方组件处理业务。页面复用康复工程已有导航和登录权限。

## 业务与记录保全

- 题目及问卷有机构、维护科室、原生 Diagnosis 病种关联、维护人、版本、依据、发布和停用信息。病种为原生 Link 子表，查询与字段读取均使用当前真实权限。
- 五种题型：单选、多选、填空、自定义数值评分、是 / 否。数值评分配置最小值、最大值、步长、单位和两端含义；这不是经临床验证的多条目标准量表，也不产生诊断解释。
- 草稿可编辑；发布版本冻结，只能复制新版本或停用。新版本不会悄悄替换已有计划。只有未引用草稿能物理删除，原生 Link 校验保留已引用草稿。
- 问卷只能引用同机构同科室的已发布题目；每次使用可设置必答，保留题目内容和版本摘要，关联病种包含所引用题目的病种。
- 组合多个问卷时相同题目版本只保留一次，保存全部来源；任一来源必答则最终必答。不同版本不会偷偷归并或替换。
- 计划仍通过既有临床确认生成任务；停用题库来源后阻止新引用及新启用，既有归档按原快照保留。
- 多选保持数组，数值评分保留 0、半分等合法值；未答、0 分、否、未评估各自保留。布尔值不得伪装成数值评分。
- 归档回答采用原生 ProTable 逐行显示问题、题型和回答，避免长问题在多列详情中将答案挤成竖排。
- 原始旧规则保持 v1；v2 来源不可静默降级丢弃。模板的通用读取也检查题库来源范围。
- 所有写操作经过已有持久回执和真实业务接口；响应丢失时保留输入、锁住重复操作并允许查询原回执。
- 删除有不可改写的事件证明；原创建回执、旧链接及本人操作目录仍能找到删除历史。病种变更的历史保留变更前后的全部读取范围。

## 演示数据与验收

种子工具是 `tools/demo_followup_bank_seed.py`，数据集为 `REHAB_DEMO_FOLLOWUP_BANK_20261108_V1`；只在精确允许的测试库或正式站 `--apply` 下执行。复用 60 名已出院虚拟患者，保持其他患者及其签名、计费、出院来源不变。没有真实联系或对外消息。

- 每种题型 60 个发布版本和 60 个草稿，合计 600 条题目。
- 60 份发布问卷和 60 份草稿问卷。
- 60 个待确认计划、60 个启用计划、120 个任务。
- 60 条已归档脚本回答和 60 条空白可编辑记录草稿。
- 60 个明确演示的病种字典项，仅用于软件分类，不冒充 ICD 或真实患者诊断。

`demo_followup_bank_verify.py` 逐个检查种子对象及当前状态、题型、0 和否、两个问卷来源、实际任务进度，而不是只看全站总数。浏览器操作会新增独立版本及计划，最终目录数量可能高于上述基础数量。

32 项新增原生业务回归、原有 27 项随访回归、20 项规则单元测试、9 项已有前端测试、类型检查、改动文件 Biome 及生产构建均有独立日志。浏览器验收只有对应 JSON 的 `passed=true` 才算通过。全项目既有 Biome 94 个错误 / 34 个警告没有在本批全量修复，不能描述为全项目 lint 通过。

## 尚未完成的清单范围

本批不表示第 17 组全部 20 项或全清单 380 项完成。仍需继续交付患者按病种群体安排计划、授权患者自填与真实短信通道、完整复查报告及随访率 / 病种 / 年龄分层统计、医院就诊号核对入口的原生组件改造。标准临床多条目量表集成也不能以本批自定义评分输入代替。全站逐按钮验收和每个子功能的数据覆盖仍应逐项维护，不能以主菜单数量作替代。
