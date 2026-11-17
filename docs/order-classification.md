# 医嘱类型与医嘱分类

医嘱项目继续使用 `Rehab Order Item`，新增 `order_type` 和 `order_category` 两个 Link 字段。
原有 `order_term` 保留为默认长期／临时期限。

在新前端“医嘱项目管理”页的“医嘱类型”“医嘱分类”标签页维护字典，菜单入口保持不变。

1. 新建 `Rehab Order Type`：编码、名称、业务性质（治疗／评估）、排序、停用。
2. 新建 `Rehab Order Category`：编码、名称、所属医嘱类型、排序、停用。
3. 新建医嘱项目时必须同时选择类型与分类，分类只显示所选类型下的启用项。

医院自行维护字典内容；安装、更新不创建示例分类，也不根据名称猜测历史项目归属。
历史空值继续显示“未设置”，可筛选并补齐；未归类项目可以继续维护其他资料。
项目一旦归类，不允许清空归类。停用字典可以保留原有引用和显示，但不能用于新的选择。
列表筛选允许选择停用字典，以便查找历史关联。

字典编码创建后不可修改。类型被分类或项目引用后，其业务性质不可改；分类被项目引用后，
所属类型不可改。名称、排序和状态仍可维护。被引用的字典不可删除，应停用。

业务性质使用稳定值 `Treatment` / `Assessment`，不以名称或编码判断临床流程。
评估类医嘱项目不会出现在医生工作站的治疗项目选择中，直接调用接口创建或提交治疗草稿同样会被拒绝。
评估医嘱仍从 `Patient Assessment Template` 开立，本次不建立项目与评估模板的自动对应。
已提交医嘱的签署、执行和收费快照不因字典归类改变。

## 安装与权限

两个字典均为原生非可提交 DocType，按 Frappe DocPerm / Custom DocPerm 与用户权限控制。
角色默认权限快照包含两者的增删改查和选择权限，不增加提交、取消、导出等权限。
已有站点由 `rehab.order_classification_install.install` 对这两个新 DocType 做一次限定授权，
保留已有现场权限；迁移标记 `rehab.order_classification.v1.permissions` 防止以后更新恢复已撤销的授权。
此安装逻辑不改写现有业务 DocType 的权限，不给用户分配角色。

正常安装／升级运行 `bench --site <site> migrate`，新增 schema 后由 after_install / after_migrate hook 初始化。
后端和迁移代码均位于 Rehab；React 源码在独立 Ant Design Pro 工程维护，构建资源随 Rehab 发布。
