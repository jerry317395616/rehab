import {
  ApartmentOutlined,
  ApiOutlined,
  AppstoreOutlined,
  ArrowLeftOutlined,
  AuditOutlined,
  BookOutlined,
  BranchesOutlined,
  CheckCircleOutlined,
  HomeOutlined,
  LogoutOutlined,
  MenuOutlined,
  PlusOutlined,
  ReloadOutlined,
  SafetyCertificateOutlined,
  SearchOutlined,
  ToolOutlined,
} from '@ant-design/icons';
import type { ActionType, ProColumns } from '@ant-design/pro-components';
import { PageContainer, ProLayout, ProTable } from '@ant-design/pro-components';
import { history, useLocation, useModel, useParams } from '@umijs/max';
import {
  Alert,
  App,
  Avatar,
  Badge,
  Breadcrumb,
  Button,
  Card,
  Col,
  Descriptions,
  Divider,
  Drawer,
  Dropdown,
  Empty,
  Form,
  Row as GridRow,
  Input,
  Modal,
  Result,
  Select,
  Space,
  Tabs,
  Tag,
  Tree,
  Typography,
  Upload,
} from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';
import MobileRecords from '../components/MobileRecords';
import { navigation, navigationHref, patientMenus } from '../components/navigation';
import RecordForm, { formValues, serializeForm } from '../components/RecordForm';
import StructuredField from '../components/StructuredField';
import { ApiError, api, command, newRequestID, uploadEvidence } from '../services/api';
import { forgetRequest, recoveredRequest, rememberRequest } from '../services/recovery';
import type { PageResult, Receipt, Row, Section } from '../services/types';
import catalog from '../spec/catalog.json';
import { forms, kindNames, statusNames } from '../spec/forms';
import './admin.css';

const icons = [
  <ApartmentOutlined key="Apartment" />,
  <SafetyCertificateOutlined key="SafetyCertificate" />,
  <BookOutlined key="Book" />,
  <BranchesOutlined key="Branches" />,
  <ApiOutlined key="Api" />,
  <AuditOutlined key="Audit" />,
  <ToolOutlined key="Tool" />,
];
const sourceOptions: Record<string, { value: string; label: string }[]> = {
  '01': [
    { value: 'staff', label: '医务人员' },
    { value: 'employees', label: '人事档案' },
    { value: 'departments', label: '医疗科室' },
    { value: 'teams', label: '治疗组' },
    { value: 'shifts', label: '项目资质时段' },
  ],
  '02': [{ value: 'roles', label: '岗位角色' }],
  '03': [
    { value: 'therapy_types', label: '治疗项目' },
    { value: 'acupoints', label: '经络与穴位' },
    { value: 'resources', label: '设备与场地' },
    { value: 'departments', label: '医疗科室' },
  ],
  '04': [
    { value: 'scheduling_rules', label: '跨医嘱排程规则' },
    { value: 'screening_rules', label: '早期筛查规则' },
    { value: 'shifts', label: '人员资质' },
    { value: 'resources', label: '资源约束' },
  ],
  '05': [{ value: 'integration_logs', label: '集成请求' }],
  '06': [{ value: 'activity_logs', label: '登录与访问事件' }],
  '07': [
    { value: 'error_logs', label: '错误日志' },
    { value: 'job_logs', label: '定时任务日志' },
  ],
};
const readOnlyKinds = new Set([
  'history',
  'authentication',
  'interface_log',
  'interface_retry',
  'archive',
  'reference',
  'audit_log',
  'audit_evidence',
  'remote_session',
]);
const colors: Record<string, string> = {
  Draft: 'default',
  'Pending Review': 'processing',
  Approved: 'cyan',
  Returned: 'warning',
  Active: 'success',
  'In Progress': 'processing',
  'Pending Verification': 'warning',
  Completed: 'success',
  Revoked: 'default',
  Published: 'success',
};
const actionLabels: Record<string, string> = {
  assign: '分配岗位',
  save: '保存草稿',
  submit: '提交审核',
  approve: '同意',
  return: '退回',
  activate: '执行生效',
  start: '开始处理',
  feedback: '提交实施反馈',
  verify: '复核关闭',
  revoke: '撤销',
  preview: '校验导入条目',
  simulate: '运行模拟',
};
function Label({ value }: { value: any }) {
  return <>{statusNames[String(value)] || kindNames[String(value)] || String(value ?? '—')}</>;
}

function AdminContent() {
  const { message, modal } = App.useApp();
  const { initialState, setInitialState } = useModel('@@initialState');
  const params = useParams();
  const location = useLocation();
  const module = (params.menu || '01') as Section;
  const menu = catalog.find((x) => x.module === module);
  const canOpenModule = !!initialState?.capabilities.modules.includes(module);
  const limitedSecurity =
    module === '06' &&
    !!initialState?.roles.some((r) =>
      ['Rehab Security Responsible', 'Rehab Operations Engineer'].includes(r),
    ) &&
    !initialState?.roles.some((r) =>
      ['System Manager', 'Rehab System Administrator', 'Rehab Security Reviewer'].includes(r),
    );
  const firstModule = initialState?.roles.includes('Rehab Operations Engineer')
    ? '07'
    : initialState?.capabilities.modules[0];
  useEffect(() => {
    if (module === '01' && !canOpenModule && firstModule) history.replace(`/12/${firstModule}`);
  }, [module, canOpenModule, firstModule]);

  const [collapsed, setCollapsed] = useState(false);
  const [isMobile, setIsMobile] = useState(() => window.matchMedia('(max-width:767px)').matches);
  const [mobileMenu, setMobileMenu] = useState(false);
  useEffect(() => {
    const media = window.matchMedia('(max-width:767px)');
    const update = (event: MediaQueryListEvent) => setIsMobile(event.matches);
    media.addEventListener('change', update);
    return () => media.removeEventListener('change', update);
  }, []);
  const [mode, setMode] = useState('native');
  const [recordKinds, setRecordKinds] = useState<string[]>([]);
  const [source, setSource] = useState(sourceOptions[module]?.[0]?.value || 'staff');
  const sourceForModule = sourceOptions[module]?.some((x) => x.value === source)
    ? source
    : sourceOptions[module]?.[0]?.value;
  const [accessDenied, setAccessDenied] = useState(false);
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const [company, setCompany] = useState<string>();
  const [department, setDepartment] = useState<string>();
  const [status, setStatus] = useState<string>();
  const [options, setOptions] = useState<Row>({});
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [schema, setSchema] = useState<PageResult['columns']>([]);
  const [total, setTotal] = useState(0);
  const [drawer, setDrawer] = useState(false);
  const [selected, setSelected] = useState<Row>();
  const [native, setNative] = useState<Row>();
  const [kind, setKind] = useState('');
  const [view, setView] = useState('');
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [form] = Form.useForm();
  const [decisionForm] = Form.useForm();
  const [decision, setDecision] = useState<string>();
  const [pending, setPending] = useState<Row>();
  const [receipt, setReceipt] = useState<Receipt>();
  const [impact, setImpact] = useState<Row>();
  const [audit, setAudit] = useState<Row>();
  const [matrix, setMatrix] = useState<Row>();
  const actionRef = useRef<ActionType>(undefined);
  const seq = useRef(0);
  const detailSeq = useRef(0);
  const listSeq = useRef(0);
  function remember(request: Row) {
    rememberRequest(initialState?.user || '', request);
    setPending(request);
  }
  function forget() {
    forgetRequest(initialState?.user || '');
    setPending(undefined);
  }
  useEffect(() => {
    const saved = recoveredRequest(initialState?.user || '');
    if (saved) setPending(saved);
  }, [initialState?.user]);
  useEffect(() => {
    const update = (event: Event) => {
      const next = (event as CustomEvent).detail;
      if (next?.user) setInitialState(next);
      setDrawer(false);
      setSelected(undefined);
      setNative(undefined);
      setAudit(undefined);
      setImpact(undefined);
      setMatrix(undefined);
      setDirty(false);
      form.resetFields();
      setAccessDenied(true);
    };
    window.addEventListener('rehab-authority-changed', update);
    return () => window.removeEventListener('rehab-authority-changed', update);
  }, [form, setInitialState]);
  const currentState = menu?.states.find((s) => s.id === view);
  const canEdit = !!initialState?.capabilities?.write || !!initialState?.capabilities?.approve;
  const canCreate = !!initialState?.capabilities?.create_kinds?.length;
  const editable = !!forms[kind] && !native && (!selected || selected.can_edit === true);

  const loadRows = useCallback(
    async (p: Row) => {
      const current = ++listSeq.current;
      try {
        const result = await api<PageResult>('list_records', {
          module,
          mode,
          source: sourceForModule,
          kinds: mode === 'records' ? recordKinds : undefined,
          search: p.query ?? query,
          page: p.current || 1,
          page_size: p.pageSize || 20,
          company,
          department,
          status,
        });
        if (current === listSeq.current) {
          setSchema(result.columns);
          setTotal(result.total);
          setNotice(result.notice || '');
          setError('');
        }
        return { data: result.rows, total: result.total, success: true };
      } catch (e) {
        if (current === listSeq.current) setError((e as Error).message);
        return { data: [], total: 0, success: false };
      }
    },
    [module, mode, sourceForModule, query, company, department, status, recordKinds],
  );

  useEffect(() => {
    setSource(sourceOptions[module]?.[0]?.value || 'staff');
    setMode(limitedSecurity ? 'records' : 'native');
    setRecordKinds([]);
    listSeq.current++;
    setSearch('');
    setQuery('');
    setSchema([]);
    setError('');
    setDepartment(undefined);
    setStatus(undefined);
    setDrawer(false);
    setSelected(undefined);
    setNative(undefined);
    setView('');
    setImpact(undefined);
    setAudit(undefined);
    setMatrix(undefined);
    detailSeq.current++;
    const n = ++seq.current;
    if (!canOpenModule) return;
    api<Row>('options', { module })
      .then((o) => {
        if (n === seq.current) setOptions(o);
      })
      .catch((e) => {
        if (n === seq.current) setError(e.message);
      });
  }, [module, canOpenModule, limitedSecurity]);
  useEffect(() => {
    const listener = (event: BeforeUnloadEvent) => {
      if (dirty || pending) {
        event.preventDefault();
      }
    };
    window.addEventListener('beforeunload', listener);
    return () => window.removeEventListener('beforeunload', listener);
  }, [dirty, pending]);
  useEffect(() => {
    const viewId = new URLSearchParams(location.search).get('view');
    if (viewId?.startsWith(`12-${module}-`)) setView(viewId);
  }, [location.search, module]);

  function closeDrawer() {
    if (busy || pending) {
      message.warning('请先确认当前请求回执。');
      return;
    }
    const close = () => {
      setDrawer(false);
      setDirty(false);
      detailSeq.current++;
    };
    if (dirty)
      modal.confirm({
        title: '离开未保存内容？',
        content: '当前表单尚未保存。',
        okText: '放弃修改',
        cancelText: '继续编辑',
        onOk: close,
      });
    else close();
  }
  function route(target: string) {
    if (busy) {
      message.warning('当前操作尚未完成，请稍候。');
      return;
    }
    if (dirty || pending) {
      modal.confirm({
        title: '当前操作尚未结束',
        content: '请先保存或核对回执，再切换功能。',
        okText: '知道了',
        cancelButtonProps: { style: { display: 'none' } },
      });
      return;
    }
    if (target.startsWith('/desk')) window.location.assign(target);
    else history.push(target);
  }
  function newRecord(k: string, stateId?: string) {
    if (!initialState?.capabilities.create_kinds.includes(k)) {
      message.info('当前岗位不能发起此类变更，可在变更与审核中查看本岗位待办。');
      setMode('records');
      setRecordKinds([k]);
      return;
    }
    if (busy) {
      message.warning('当前操作尚未完成，请稍候。');
      return;
    }
    if (pending) {
      message.warning('请先查询上一操作回执。');
      return;
    }
    setKind(k);
    setSelected(undefined);
    setNative(undefined);
    setImpact(undefined);
    setAudit(undefined);
    setMatrix(undefined);
    setReceipt(undefined);
    setView(stateId || '');
    form.resetFields();
    form.setFieldsValue({ company, department });
    setDirty(false);
    setDrawer(true);
  }
  async function openRecord(row: Row) {
    const n = ++detailSeq.current;
    setBusy(true);
    try {
      if (mode === 'events') {
        const value = await api<Row>('evidence', { module, name: row.name });
        if (n !== detailSeq.current) return;
        setAudit(value);
        setNative(undefined);
        setSelected(undefined);
        setDrawer(true);
        return;
      }
      const value = await api<Row>('detail', {
        module,
        name: row.name,
        ...(mode === 'native' ? { source: sourceForModule } : {}),
      });
      if (n !== detailSeq.current) return;
      setSelected(value.native ? undefined : value);
      setNative(value.native);
      setAudit(undefined);
      setMatrix(undefined);
      setKind(value.kind || '');
      setImpact(undefined);
      setReceipt(undefined);
      setDirty(false);
      form.resetFields();
      if (!value.native) form.setFieldsValue(formValues(value.kind, value.data));
      setDrawer(true);
      if (source === 'roles' && mode === 'native') {
        const m = await api<Row>('role_matrix', { role: row.name });
        if (n === detailSeq.current) setMatrix(m);
      }
    } catch (e) {
      message.error((e as Error).message);
    } finally {
      if (n === detailSeq.current) setBusy(false);
    }
  }
  function stateClick(id: string) {
    const state = menu?.states.find((s) => s.id === id);
    if (!state) return;
    setView(id);
    history.replace({ pathname: location.pathname, search: `?view=${id}` });
    const queues: Record<string, { status?: string; kinds?: string[] }> = {
      '12-01-06': { kinds: ['qualification'] },
      '12-02-08': { status: 'Pending Review', kinds: ['temporary_access'] },
      '12-02-09': { status: 'Active', kinds: ['temporary_access', 'cover_access'] },
      '12-02-10': { status: 'Pending Review', kinds: ['role_profile'] },
      '12-02-11': { status: 'Pending Review', kinds: ['cover_access'] },
      '12-03-07': { status: 'Pending Review', kinds: ['dictionary', 'dictionary_import', 'code_mapping'] },
      '12-04-08': { kinds: ['rule'] },
      '12-04-09': { status: 'Pending Review', kinds: ['rule'] },
      '12-06-07': { status: 'Pending Verification', kinds: ['security_issue'] },
      '12-06-09': { status: 'In Progress', kinds: ['security_issue'] },
      '12-07-03': { kinds: ['incident'] },
      '12-07-04': { status: 'In Progress', kinds: ['incident'] },
      '12-07-09': { status: 'Approved', kinds: ['release'] },
      '12-07-10': { kinds: ['release'] },
      '12-07-12': { status: 'Pending Verification', kinds: ['release'] },
      '12-07-13': { status: 'Pending Review', kinds: ['release'] },
    };
    if (queues[id]) {
      setMode('records');
      setStatus(queues[id]?.status);
      setRecordKinds(queues[id]?.kinds || []);
      return;
    }
    if (readOnlyKinds.has(state.kind)) {
      if (state.kind === 'history' || state.kind === 'audit_evidence') setMode('events');
      else if (state.kind !== 'authentication') setMode('native');
      return;
    }
    if (forms[state.kind]) newRecord(state.kind, id);
  }
  async function perform(action: string, extra: Row = {}) {
    if (pending) return;
    let data = selected?.data || {};
    if (action === 'save') {
      try {
        data = serializeForm(kind, await form.validateFields());
      } catch {
        return;
      }
    }
    const request = {
      module,
      kind,
      action,
      name: selected?.name,
      expected_version: selected?.version,
      data: action === 'save' ? data : {},
      extra,
      request_id: newRequestID(),
    };
    remember(request);
    setBusy(true);
    try {
      const result = await command(request);
      receive(result);
    } catch (e) {
      if (e instanceof ApiError && (e.status === 0 || e.status >= 500)) {
        message.warning(e.message);
      } else {
        forget();
        message.error((e as Error).message);
      }
    } finally {
      setBusy(false);
    }
  }
  function receive(result: Receipt) {
    setReceipt(result);
    forget();
    setDirty(false);
    if (result.result) {
      setSelected(result.result);
      form.setFieldsValue(formValues(kind, result.result.data));
    }
    message.success(actionLabels[result.result?.action] || '操作已保存');
    actionRef.current?.reload();
  }
  async function queryReceipt() {
    if (!pending) return;
    setBusy(true);
    try {
      const result = await api<Row>('receipt', { request_id: pending.request_id });
      if (result.found) {
        receive(result.receipt);
        if (result.receipt.name) {
          const latest = await api<Row>('detail', { module: pending.module, name: result.receipt.name });
          setSelected(latest);
          form.setFieldsValue(formValues(latest.kind, latest.data));
        }
      } else if (pending.recovery_only) {
        message.info('暂未找到回执，请稍后继续查询原请求；不要发起新的同类操作。');
      } else
        modal.confirm({
          title: '服务器尚未找到本次操作',
          content: '可继续查询，或使用同一请求号重新提交原始内容。',
          okText: '重发原请求',
          cancelText: '继续等待',
          onOk: async () => {
            setBusy(true);
            try {
              receive(
                pending.evidence_upload
                  ? await uploadEvidence(pending.file, {
                      module: pending.module,
                      name: pending.name,
                      expected_version: pending.expected_version,
                      request_id: pending.request_id,
                    })
                  : await command(pending),
              );
            } catch (e) {
              message.error((e as Error).message);
            } finally {
              setBusy(false);
            }
          },
        });
    } catch (e) {
      message.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function requestDecision(action: string) {
    decisionForm.resetFields();
    setDecision(action);
  }
  async function queryImpact() {
    const staff = form.getFieldValue('staff') || selected?.data?.staff || native?.name;
    if (!staff) {
      message.warning('请先选择工作人员。');
      return;
    }
    try {
      setImpact(await api<Row>('impact', { staff, company: form.getFieldValue('company') || company }));
    } catch (e) {
      message.error((e as Error).message);
    }
  }
  const columns: ProColumns<Row>[] = [
    ...schema.map((c) => ({
      title: c.title,
      dataIndex: c.key,
      key: c.key,
      ellipsis: true,
      search: false,
      render: (_v: any, row: Row) =>
        c.key === 'status' ? (
          <Tag color={colors[row[c.key]]}>
            <Label value={row.status_display || row[`${c.key}_name`] || row[c.key]} />
          </Tag>
        ) : c.key === 'user_id' ? (
          row.account_name || '未绑定'
        ) : c.key === 'enabled' || c.key === 'desk_access' ? (
          <Tag color={row[c.key] ? 'success' : 'default'}>{row[c.key] ? '启用' : '停用'}</Tag>
        ) : (
          <Label value={row[`${c.key}_name`] || row[c.key]} />
        ),
    })),
    {
      title: '操作',
      key: 'operation',
      valueType: 'option',
      fixed: 'right',
      width: 80,
      render: (_v, row) => (
        <Button type="link" size="small" onClick={() => openRecord(row)}>
          查看
        </Button>
      ),
    },
  ];
  const states = menu?.states || [];
  const createItems = [...new Set(states.map((s) => s.kind))]
    .filter((k) => forms[k] && initialState?.capabilities?.create_kinds?.includes(k))
    .map((k) => ({ key: k, label: kindNames[k], onClick: () => newRecord(k) }));
  if (!menu)
    return (
      <Result status="404" title="功能不存在" extra={<Button href="/rehab/12/01">返回系统管理</Button>} />
    );
  if (accessDenied)
    return (
      <Result
        status="403"
        title="当前操作权限已变化"
        subTitle="已停止显示原记录。请按当前岗位和机构范围重新查询。"
        extra={
          <Space>
            <Button
              type="primary"
              onClick={() => {
                setCompany(undefined);
                setDepartment(undefined);
                setAccessDenied(false);
              }}
            >
              重新查询
            </Button>
            <Button href="/desk">返回桌面</Button>
          </Space>
        }
      />
    );
  if (!initialState?.capabilities?.read || !initialState.capabilities.modules?.includes(module))
    return (
      <Result
        status="403"
        title="当前岗位未获系统管理授权"
        subTitle="请联系医院系统管理员核对工作岗位。"
        extra={
          <Space>
            <Button type="primary" href="/desk/rehab-home">
              打开康复业务工作台
            </Button>
            <Button href="/desk">返回桌面</Button>
          </Space>
        }
      />
    );

  return (
    <div className="rehab-admin">
      <header className="app-header">
        <Button
          className="mobile-menu-button"
          type="text"
          icon={<MenuOutlined />}
          aria-label="打开功能菜单"
          onClick={() => setMobileMenu(true)}
        />
        <div className="app-brand">
          <span className="brand-cross">✚</span>
          <strong>康复诊疗平台</strong>
        </div>
        <Divider orientation="vertical" />
        <Button type="text" icon={<AppstoreOutlined />} href="/desk">
          应用导航
        </Button>
        <div className="header-spacer" />
        <Tag color={initialState.environment === '测试环境' ? 'orange' : 'default'}>
          {initialState.environment}
        </Tag>
        <Dropdown
          menu={{
            items: [
              {
                key: 'desk',
                label: '返回 Frappe 桌面',
                icon: <HomeOutlined />,
                onClick: () => route('/desk'),
              },
              {
                key: 'account',
                label: '医院账号设置',
                icon: <SafetyCertificateOutlined />,
                onClick: () => window.location.assign('/desk/user-profile'),
              },
              {
                key: 'login',
                label: '重新认证',
                icon: <LogoutOutlined />,
                onClick: () => window.location.assign('/login?redirect-to=%2Frehab%2F12%2F01'),
              },
            ],
          }}
        >
          <Button type="text">
            <Avatar size="small">{initialState.full_name?.slice(0, 1)}</Avatar>
            <span>{initialState.full_name}</span>
          </Button>
        </Dropdown>
      </header>
      <ProLayout
        title={false}
        logo={false}
        layout="side"
        headerRender={false}
        siderWidth={216}
        collapsed={collapsed}
        onCollapse={setCollapsed}
        breakpoint="lg"
        location={{ pathname: `/12/${module}` }}
        menu={{ locale: false }}
        route={{
          routes: navigation(initialState),
        }}
        menuItemRender={(item, _dom) => (
          <a
            href={navigationHref(item.path || '/12/01')}
            onClick={(e) => {
              e.preventDefault();
              route(item.path || '/12/01');
            }}
          >
            <Space>
              {item.icon}
              {!collapsed && item.name}
            </Space>
          </a>
        )}
        menuFooterRender={() => (
          <div className="connection-status">
            <Badge status="success" />
            院内服务已连接
          </div>
        )}
        token={{
          sider: {
            colorMenuBackground: '#112c43',
            colorTextMenu: '#bdd0df',
            colorTextMenuSelected: '#fff',
            colorBgMenuItemSelected: '#1668dc',
            colorTextMenuTitle: '#fff',
            colorTextMenuItemHover: '#fff',
          },
        }}
      >
        {pending && !drawer && (
          <Alert
            type="warning"
            showIcon
            title="有操作回执待确认"
            description={`请求号 ${pending.request_id}`}
            action={
              <Button
                onClick={() => {
                  setKind(pending.kind);
                  setDrawer(true);
                }}
              >
                查询原请求
              </Button>
            }
          />
        )}
        <PageContainer
          title={menu.title}
          breadcrumbRender={() => (
            <Breadcrumb items={[{ title: <HomeOutlined /> }, { title: '系统管理' }, { title: menu.title }]} />
          )}
          content={
            <Space>
              <Badge color="#2785e6" />
              {company || '当前岗位授权范围'}
              {department ? ` · ${department}` : ''}
            </Space>
          }
          extra={
            <Button icon={<ArrowLeftOutlined />} href="/desk/rehab-home">
              原康复工作台
            </Button>
          }
        >
          {error && (
            <Alert
              showIcon
              type="error"
              title={error}
              action={
                <Button
                  onClick={() => {
                    setError('');
                    actionRef.current?.reload();
                  }}
                >
                  重试
                </Button>
              }
              style={{ marginBottom: 16 }}
            />
          )}
          {module === '05' && (
            <div className="integration-overview">
              {['HIS', 'CA', '档案', 'LIS / PACS'].map((title) => (
                <Card key={title} size="small">
                  <Space direction="vertical">
                    <Typography.Text strong>{title}</Typography.Text>
                    <Tag>正式适配器待接入</Tag>
                    <Typography.Text type="secondary">技术回执与业务确认分别核验</Typography.Text>
                  </Space>
                </Card>
              ))}
            </div>
          )}
          <Card className="filter-card" size="small">
            <Form layout="vertical" onFinish={() => setQuery(search)}>
              <GridRow gutter={20} align="bottom">
                <Col xs={24} md={7}>
                  <Form.Item label={module === '01' ? '人员' : '名称 / 编号'}>
                    <Input
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                      placeholder={module === '01' ? '姓名或人员号' : '名称、编号或请求号'}
                      suffix={<SearchOutlined />}
                    />
                  </Form.Item>
                </Col>
                <Col xs={12} md={5}>
                  <Form.Item label="所属机构">
                    <Select
                      allowClear
                      showSearch
                      optionFilterProp="label"
                      value={company}
                      options={options.companies || []}
                      placeholder="当前授权机构"
                      onChange={(v) => {
                        setCompany(v);
                        setDepartment(undefined);
                      }}
                    />
                  </Form.Item>
                </Col>
                <Col xs={12} md={5}>
                  <Form.Item label="状态">
                    <Select
                      allowClear
                      value={status}
                      placeholder="全部"
                      options={Object.entries(statusNames).map(([value, label]) => ({ value, label }))}
                      onChange={setStatus}
                    />
                  </Form.Item>
                </Col>
                <Col xs={24} md={7}>
                  <Form.Item label=" ">
                    <Space>
                      <Button type="primary" htmlType="submit">
                        查询
                      </Button>
                      <Button
                        onClick={() => {
                          setSearch('');
                          setQuery('');
                          setCompany(undefined);
                          setDepartment(undefined);
                          setStatus(undefined);
                        }}
                      >
                        重置
                      </Button>
                    </Space>
                  </Form.Item>
                </Col>
              </GridRow>
            </Form>
          </Card>
          <div className={`admin-workspace ${module === '01' || module === '03' ? 'has-tree' : ''}`}>
            {(module === '01' || module === '03') && (
              <Card className="tree-card" title={module === '01' ? '组织架构' : '字典分类'} size="small">
                {module === '01' ? (
                  <Tree
                    blockNode
                    defaultExpandAll
                    selectedKeys={
                      department ? [`department:${department}`] : company ? [`company:${company}`] : []
                    }
                    treeData={[
                      {
                        title: '医院组织',
                        key: 'all',
                        children: (options.companies || []).map((c: Row) => ({
                          title: c.label,
                          key: `company:${c.value}`,
                          children:
                            company === c.value
                              ? (options.departments || []).map((d: Row) => ({
                                  title: d.label,
                                  key: `department:${d.value}`,
                                }))
                              : [],
                        })),
                      },
                    ]}
                    onSelect={(keys) => {
                      const val = String(keys[0] || '');
                      if (val.startsWith('company:')) {
                        setCompany(val.slice(8));
                        setDepartment(undefined);
                      } else if (val.startsWith('department:')) setDepartment(val.slice(11));
                      else {
                        setCompany(undefined);
                        setDepartment(undefined);
                      }
                    }}
                  />
                ) : (
                  <Tree
                    blockNode
                    defaultExpandAll
                    selectedKeys={[source]}
                    treeData={[
                      {
                        title: '业务主数据',
                        key: 'root',
                        children: (sourceOptions[module] || []).map((s) => ({
                          title: s.label,
                          key: s.value,
                        })),
                      },
                    ]}
                    onSelect={(keys) => {
                      if (keys[0] && keys[0] !== 'root') {
                        setSource(String(keys[0]));
                        setMode('native');
                      }
                    }}
                  />
                )}
                <Divider />
                <Typography.Text type="secondary">
                  {module === '01'
                    ? '选择机构或科室后，在当前授权范围内查询。'
                    : '按权威来源维护，保留旧编码与历史引用。'}
                </Typography.Text>
              </Card>
            )}
            <Card className="list-card" size="small">
              {currentState && (
                <Alert
                  type="info"
                  showIcon
                  title={currentState.title}
                  description={
                    readOnlyKinds.has(currentState.kind) && module === '05'
                      ? '请先选择原请求核对。正式对接尚未配置时，补传、归档与迁移执行保持阻止。'
                      : undefined
                  }
                  style={{ marginBottom: 12 }}
                />
              )}
              <Tabs
                activeKey={mode}
                onChange={setMode}
                items={[
                  {
                    key: 'native',
                    label:
                      module === '01'
                        ? '人员与组织'
                        : module === '02'
                          ? '当前角色'
                          : module === '03'
                            ? '字典条目'
                            : module === '04'
                              ? '运行中规则'
                              : module === '05'
                                ? '接口请求'
                                : module === '06'
                                  ? '访问审计'
                                  : '运行日志',
                  },
                  { key: 'records', label: module === '07' ? '工单与运维计划' : '变更与审核' },
                  { key: 'events', label: '操作历史' },
                ]}
              />
              {notice && <Alert type="info" showIcon title={notice} style={{ marginBottom: 12 }} />}
              {currentState?.kind === 'authentication' ? (
                <Result
                  status="info"
                  title="医院统一账号认证"
                  subTitle="使用 Frappe 现有登录、账号策略和会话。身份绑定冲突须先核实原人员关联，不覆盖旧身份。"
                  extra={<Button href="/login?redirect-to=%2Frehab%2F12%2F01">前往医院登录</Button>}
                />
              ) : isMobile ? (
                <>
                  <Space wrap style={{ marginBottom: 14 }}>
                    <Select
                      style={{ minWidth: 150 }}
                      value={source}
                      options={sourceOptions[module]}
                      onChange={setSource}
                    />
                    {canCreate && (
                      <Dropdown menu={{ items: createItems }}>
                        <Button type="primary" icon={<PlusOutlined />}>
                          新增
                        </Button>
                      </Dropdown>
                    )}
                  </Space>
                  <MobileRecords
                    key={JSON.stringify([
                      module,
                      mode,
                      source,
                      query,
                      company,
                      department,
                      status,
                      recordKinds,
                    ])}
                    load={loadRows}
                    columns={schema}
                    onOpen={openRecord}
                  />
                </>
              ) : (
                <ProTable<Row>
                  actionRef={actionRef}
                  rowKey="name"
                  columns={columns}
                  search={false}
                  options={{ density: true, reload: true, setting: true }}
                  params={{
                    module,
                    mode,
                    source: sourceForModule,
                    query,
                    company,
                    department,
                    status,
                    recordKinds,
                  }}
                  request={loadRows}
                  headerTitle={
                    <Space>
                      {mode === 'native'
                        ? (sourceOptions[module] || []).find((s) => s.value === source)?.label
                        : mode === 'events'
                          ? '不可改写的操作记录'
                          : '管理记录'}
                      <Typography.Text type="secondary">{total} 条</Typography.Text>
                    </Space>
                  }
                  toolBarRender={() => [
                    mode === 'native' && (
                      <Select
                        key="source"
                        style={{ minWidth: 150 }}
                        value={source}
                        options={sourceOptions[module]}
                        onChange={setSource}
                      />
                    ),
                    canCreate && (
                      <Dropdown key="create" menu={{ items: createItems }}>
                        <Button type="primary" icon={<PlusOutlined />}>
                          新增管理记录
                        </Button>
                      </Dropdown>
                    ),
                  ]}
                  scroll={{
                    x: 900,
                    y: isMobile
                      ? undefined
                      : window.innerHeight <= 850
                        ? 'calc(100vh - 580px)'
                        : 'calc(100vh - 640px)',
                  }}
                  pagination={{
                    defaultPageSize: 20,
                    showSizeChanger: true,
                    pageSizeOptions: [20, 50, 100],
                    showTotal: (n) => `共 ${n} 条`,
                  }}
                  locale={{ emptyText: <Empty description="当前筛选范围内暂无记录" /> }}
                />
              )}
            </Card>
          </div>
          <Card className="workflow-card" title="业务操作" size="small">
            <Space wrap>
              {states.slice(1).map((s) => (
                <Button key={s.id} onClick={() => stateClick(s.id)}>
                  {s.title}
                </Button>
              ))}
            </Space>
            <Typography.Paragraph type="secondary" className="page-purpose">
              {menu.purpose}
            </Typography.Paragraph>
          </Card>
        </PageContainer>
        <footer className="page-footer" style={{ left: collapsed ? 64 : 216 }}>
          <Space>
            <SafetyCertificateOutlined />
            当前岗位授权范围 <span className="footer-version">V6 · 系统管理</span>
          </Space>
          <Space>
            <Button onClick={() => actionRef.current?.reload()} icon={<ReloadOutlined />}>
              刷新
            </Button>
            {canCreate && (
              <Dropdown menu={{ items: createItems }}>
                <Button type="primary" icon={<PlusOutlined />}>
                  新增 / 变更
                </Button>
              </Dropdown>
            )}
          </Space>
        </footer>
      </ProLayout>
      <Drawer
        title="康复系统"
        open={mobileMenu}
        onClose={() => setMobileMenu(false)}
        placement="left"
        width={280}
        footer={<Typography.Text>当前工作人员：{initialState.full_name}</Typography.Text>}
      >
        {initialState.capabilities.patient_modules?.length ? (
          <>
            <Typography.Paragraph type="secondary">患者中心</Typography.Paragraph>
            <Space direction="vertical" style={{ width: '100%' }}>
              {patientMenus
                .filter((m) => initialState.capabilities.patient_modules?.includes(m.code))
                .map((m) => (
                  <Button
                    key={m.code}
                    block
                    icon={m.icon}
                    onClick={() => {
                      setMobileMenu(false);
                      route(`/02/${m.code}`);
                    }}
                  >
                    {m.name}
                  </Button>
                ))}
            </Space>
          </>
        ) : null}
        <Typography.Paragraph type="secondary">系统管理</Typography.Paragraph>
        <Space direction="vertical" style={{ width: '100%' }}>
          {catalog
            .filter((m) => initialState.capabilities.modules.includes(m.module))
            .map((m) => (
              <Button
                block
                type={module === m.module ? 'primary' : 'text'}
                style={{ textAlign: 'left', height: 44 }}
                icon={icons[catalog.findIndex((x) => x.module === m.module)]}
                key={m.module}
                onClick={() => {
                  setMobileMenu(false);
                  route(`/12/${m.module}`);
                }}
              >
                {m.title}
              </Button>
            ))}
        </Space>
      </Drawer>
      <Drawer
        title={
          <Space>
            {native ? '来源详情' : audit ? '审计证据' : kindNames[kind] || '管理记录'}
            {selected && (
              <Tag color={colors[selected.status]}>
                <Label value={selected.status} />
              </Tag>
            )}
          </Space>
        }
        open={drawer}
        width={Math.min(1000, window.innerWidth - 24)}
        onClose={closeDrawer}
        maskClosable={!dirty && !pending}
        destroyOnHidden
        footer={
          <div className="drawer-footer">
            <Space>
              <Button onClick={closeDrawer}>关闭</Button>
              {['qualification', 'staff_change', 'identity'].includes(kind) && (
                <Button onClick={queryImpact}>查看未来任务影响</Button>
              )}
            </Space>
            <Space wrap>
              {editable && (
                <Button
                  type="primary"
                  disabled={!canEdit || !!pending}
                  loading={busy}
                  onClick={() => perform('save')}
                >
                  保存草稿
                </Button>
              )}
              {selected && (
                <>
                  {['Draft', 'Returned'].includes(selected.status) && (
                    <>
                      <Button disabled={dirty || !!pending} loading={busy} onClick={() => perform('submit')}>
                        提交审核
                      </Button>
                      {kind === 'rule' && (
                        <Button disabled={dirty || !!pending} onClick={() => perform('simulate')}>
                          运行模拟
                        </Button>
                      )}
                      {kind === 'dictionary_import' && (
                        <Button disabled={dirty || !!pending} onClick={() => perform('preview')}>
                          校验导入条目
                        </Button>
                      )}
                    </>
                  )}
                  {selected.status === 'Pending Review' &&
                    (selected.reviewer === initialState.user ||
                      (kind === 'release' &&
                        [selected.data?.business_approver, selected.data?.it_approver].includes(
                          initialState.user,
                        ))) && (
                      <>
                        <Button
                          type="primary"
                          disabled={!!pending}
                          onClick={() => requestDecision('approve')}
                        >
                          同意
                        </Button>
                        <Button danger disabled={!!pending} onClick={() => requestDecision('return')}>
                          退回
                        </Button>
                      </>
                    )}
                  {selected.status === 'Approved' && !selected.activation_blocker && (
                    <Button type="primary" disabled={!!pending} onClick={() => requestDecision('activate')}>
                      执行生效
                    </Button>
                  )}
                  {selected.status === 'Active' && kind === 'role_profile' && (
                    <Button type="primary" disabled={!!pending} onClick={() => requestDecision('assign')}>
                      分配岗位
                    </Button>
                  )}
                  {selected.status === 'Active' &&
                    [
                      'incident',
                      'inspection',
                      'security_check',
                      'security_issue',
                      'restore_drill',
                      'handover',
                      'release',
                    ].includes(kind) && (
                      <Button onClick={() => perform('start')} disabled={!!pending}>
                        开始处理
                      </Button>
                    )}
                  {selected.status === 'In Progress' && selected.assigned_to === initialState.user && (
                    <Button type="primary" onClick={() => requestDecision('feedback')} disabled={!!pending}>
                      提交实施反馈
                    </Button>
                  )}
                  {selected.status === 'Pending Verification' && (
                    <>
                      <Button type="primary" onClick={() => requestDecision('verify')} disabled={!!pending}>
                        复核关闭
                      </Button>
                      <Button danger onClick={() => requestDecision('return')} disabled={!!pending}>
                        退回
                      </Button>
                    </>
                  )}
                  {['Approved', 'Active', 'In Progress'].includes(selected.status) &&
                    ![
                      'organization',
                      'onboarding',
                      'identity',
                      'staff_change',
                      'dictionary',
                      'dictionary_import',
                    ].includes(kind) && (
                      <Button danger onClick={() => requestDecision('revoke')} disabled={!!pending}>
                        撤销
                      </Button>
                    )}
                </>
              )}
            </Space>
          </div>
        }
      >
        {pending && (
          <Alert
            showIcon
            type="warning"
            title="本次操作回执待确认"
            description={`请求号：${pending.request_id}。请先查询回执，避免重复办理。`}
            action={
              <Button loading={busy} onClick={queryReceipt}>
                查询回执
              </Button>
            }
            style={{ marginBottom: 16 }}
          />
        )}
        {selected?.activation_blocker && (
          <Alert
            showIcon
            type="info"
            title="正式执行条件尚未具备"
            description={selected.activation_blocker}
            style={{ marginBottom: 16 }}
          />
        )}
        {selected && (
          <div className="record-context">
            <Descriptions
              size="small"
              column={2}
              items={[
                { key: 'id', label: '业务编号', children: selected.name },
                { key: 'rev', label: '版本', children: `V${selected.revision}` },
                {
                  key: 'owner',
                  label: '登记人',
                  children: selected.created_by_name || '未登记姓名',
                },
                {
                  key: 'reviewer',
                  label: '审核人',
                  children: selected.reviewer_name || '未指定',
                },
              ]}
            />
          </div>
        )}
        {audit ? (
          <>
            <Descriptions
              bordered
              column={1}
              items={Object.entries(audit)
                .filter(([key]) => !key.endsWith('_json'))
                .map(([key, value]) => ({
                  key,
                  label:
                    (
                      {
                        actor: '实际操作者',
                        request_id: '请求号',
                        action: '操作',
                        creation: '发生时间',
                        note: '依据',
                        record: '管理对象',
                      } as Row
                    )[key] || key,
                  children: String(value ?? '—'),
                }))}
            />
            <GridRow gutter={16}>
              <Col span={12}>
                <Card size="small" title="变更前">
                  <pre className="evidence-json">
                    {JSON.stringify(JSON.parse(audit.before_json || '{}'), null, 2)}
                  </pre>
                </Card>
              </Col>
              <Col span={12}>
                <Card size="small" title="变更后">
                  <pre className="evidence-json">
                    {JSON.stringify(JSON.parse(audit.after_json || '{}'), null, 2)}
                  </pre>
                </Card>
              </Col>
            </GridRow>
          </>
        ) : native ? (
          <>
            <Descriptions
              bordered
              column={2}
              items={Object.entries(native).map(([key, value]) => ({
                key,
                label:
                  schema.find((c) => c.key === key)?.title ||
                  ({ modified: '更新时间', creation: '登记时间', owner: '登记账号' } as Row)[key] ||
                  key,
                children: <Label value={value} />,
              }))}
            />
            {matrix && (
              <>
                <Divider>当前角色权限矩阵</Divider>
                <Alert type="info" title={matrix.notice} />
                <ProTable<Row>
                  search={false}
                  options={false}
                  rowKey={(r) => `${r.parent}-${r.permlevel}`}
                  pagination={false}
                  scroll={{ x: 800 }}
                  dataSource={matrix.permissions}
                  columns={['parent', 'read', 'write', 'create', 'submit', 'print', 'export'].map((key) => ({
                    title: (
                      {
                        parent: '业务对象',
                        read: '查看',
                        write: '修改',
                        create: '新增',
                        submit: '提交',
                        print: '打印',
                        export: '导出',
                      } as Row
                    )[key],
                    dataIndex: key,
                    render: (_v, r) =>
                      key === 'parent' ? (
                        r[key]
                      ) : r[key] ? (
                        <CheckCircleOutlined style={{ color: '#20a37c' }} />
                      ) : (
                        '—'
                      ),
                  }))}
                />
              </>
            )}
          </>
        ) : (
          <div onChangeCapture={() => setDirty(true)}>
            <RecordForm
              module={module}
              key={`${module}-${kind}`}
              kind={kind}
              form={form}
              disabled={!editable || busy || !!pending}
              options={options}
              labels={selected?.lookup_labels}
              onChange={() => setDirty(true)}
            />
          </div>
        )}
        {selected && (
          <Card title="私有证据材料" size="small" style={{ marginTop: 20 }}>
            <Space direction="vertical" style={{ width: '100%' }}>
              {['Draft', 'Returned', 'In Progress', 'Pending Verification'].includes(selected.status) && (
                <Upload
                  accept="application/pdf"
                  showUploadList={false}
                  customRequest={async (request) => {
                    const uploadRequest = {
                      module,
                      kind,
                      name: selected.name,
                      expected_version: selected.version,
                      request_id: newRequestID(),
                      file: request.file,
                      evidence_upload: true,
                    };
                    remember(uploadRequest);
                    setBusy(true);
                    try {
                      receive(
                        await uploadEvidence(request.file as File, {
                          module,
                          name: selected.name,
                          expected_version: selected.version,
                          request_id: uploadRequest.request_id,
                        }),
                      );
                      request.onSuccess?.({});
                    } catch (e) {
                      if (e instanceof ApiError && e.status > 0 && e.status < 500) forget();
                      message.error((e as Error).message);
                      request.onError?.(e as Error);
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  <Button disabled={dirty || busy || !!pending}>上传实际PDF证据（16MB以内）</Button>
                </Upload>
              )}
              {(selected.result?.attachments || []).map((file: Row) => (
                <Button
                  key={file.name}
                  type="link"
                  href={`/api/method/rehab.admin_evidence.download?name=${encodeURIComponent(selected.name)}&file=${encodeURIComponent(file.name)}`}
                >
                  {file.file_name}
                </Button>
              ))}
              <Typography.Text type="secondary">
                附件受当前对象权限保护。变更表单内容后须重新核对并提交对应版本材料。
              </Typography.Text>
            </Space>
          </Card>
        )}
        {impact && (
          <Card title="未来任务与交接影响" size="small" style={{ marginTop: 20 }}>
            <Alert type="info" title="仅显示排程元数据，历史执行和责任人保留不变。" />
            <ProTable<Row>
              search={false}
              options={false}
              rowKey="name"
              pagination={false}
              dataSource={impact.tasks}
              columns={['name', 'department', 'therapy_type', 'starts_at', 'status'].map((key) => ({
                title: (
                  {
                    name: '任务号',
                    department: '科室',
                    therapy_type: '项目',
                    starts_at: '计划时间',
                    status: '状态',
                  } as Row
                )[key],
                dataIndex: key,
              }))}
            />
            {impact.truncated && <Alert type="warning" title="结果超过100条，请缩小范围后核对。" />}
          </Card>
        )}
        {selected?.result && Object.keys(selected.result).length > 0 && (
          <Card title="实际校验与操作结果" size="small" style={{ marginTop: 20 }}>
            {selected.result.rows && (
              <ProTable<Row>
                rowKey="row"
                search={false}
                options={false}
                pagination={false}
                dataSource={selected.result.rows}
                columns={[
                  { title: '序号', dataIndex: 'row' },
                  { title: '预期', dataIndex: 'expected' },
                  { title: '实际', dataIndex: 'actual' },
                  {
                    title: '结论',
                    dataIndex: 'passed',
                    render: (_v, r) => (
                      <Tag color={r.passed ? 'success' : 'error'}>{r.passed ? '通过' : '失败'}</Tag>
                    ),
                  },
                ]}
              />
            )}{' '}
            {selected.result.preview && (
              <ProTable<Row>
                rowKey="row"
                search={false}
                options={false}
                pagination={false}
                dataSource={selected.result.preview}
                columns={[
                  { title: '行号', dataIndex: 'row' },
                  { title: '编码', dataIndex: 'code' },
                  { title: '名称', dataIndex: 'label' },
                  {
                    title: '结论',
                    dataIndex: 'valid',
                    render: (_v, r) => (
                      <Tag color={r.valid ? 'success' : 'error'}>
                        {r.valid ? '可送审' : (r.errors || []).join('；')}
                      </Tag>
                    ),
                  },
                ]}
              />
            )}
            <Descriptions
              column={1}
              items={Object.entries(selected.result)
                .filter(
                  ([k]) =>
                    ![
                      'rows',
                      'preview',
                      'runs',
                      'attachments',
                      'simulation_digest',
                      'source_digest',
                    ].includes(k),
                )
                .map(([key, value]) => ({
                  key,
                  label:
                    (
                      {
                        simulation_passed: '模拟结论',
                        activation: '生效回执',
                        feedback: '实施反馈',
                        verification: '独立复核',
                        plan_approvals: '发布计划审批',
                        assignments: '岗位分配',
                      } as Row
                    )[key] || '核对结果',
                  children:
                    typeof value === 'object'
                      ? (value as Row)?.notice ||
                        JSON.stringify(value, (field, entry) =>
                          ['runtime', 'permissions_digest'].includes(field) ? undefined : entry,
                        )
                      : value === true
                        ? '通过'
                        : value === false
                          ? '未通过'
                          : String(value),
                }))}
            />
          </Card>
        )}
        {receipt && (
          <Alert
            type="success"
            showIcon
            title="服务器回执已确认"
            description={`请求号 ${receipt.request_id} · ${statusNames[receipt.status] || receipt.status}`}
            style={{ marginTop: 16 }}
          />
        )}
      </Drawer>
      <Modal
        open={!!decision}
        title={actionLabels[decision || ''] || '确认操作'}
        confirmLoading={busy}
        onCancel={() => {
          if (!busy) {
            setDecision(undefined);
            decisionForm.resetFields();
          }
        }}
        okText="确认提交"
        cancelText="取消"
        onOk={async () => {
          try {
            const extra = await decisionForm.validateFields();
            await perform(decision || '', extra);
            setDecision(undefined);
            decisionForm.resetFields();
          } catch {
            /* validation keeps the current conclusion open */
          }
        }}
      >
        <Alert
          showIcon
          type={decision === 'return' || decision === 'revoke' ? 'warning' : 'info'}
          title={`${selected?.title || ''} · V${selected?.revision || 1}`}
          description="核对当前对象、版本、实际操作者和生效范围后提交。"
          style={{ marginBottom: 16 }}
        />
        <Form form={decisionForm} layout="vertical">
          {decision === 'assign' && (
            <Form.Item
              name="user"
              label="工作人员"
              rules={[{ required: true, message: '请选择实际工作人员' }]}
            >
              <Select
                showSearch
                filterOption={false}
                options={options.users || []}
                onSearch={async (search) => {
                  const users = await api<Row[]>('lookup', { module, field: 'users', search });
                  setOptions((old) => ({ ...old, users }));
                }}
              />
            </Form.Item>
          )}
          <Form.Item
            name="reason"
            label={decision === 'return' ? '退回原因' : '本次依据 / 说明'}
            rules={[{ required: true, message: '请填写本次操作依据' }]}
          >
            <Input.TextArea rows={3} maxLength={2000} />
          </Form.Item>
          {decision === 'feedback' && kind === 'security_check' && (
            <Form.Item
              name="report_date"
              label="正式报告日期"
              rules={[{ required: true, message: '请填写实际正式报告日期' }]}
            >
              <Input type="date" />
            </Form.Item>
          )}
          {['feedback', 'verify'].includes(decision || '') && (
            <Form.Item
              name="evidence_reference"
              label="实际证据编号"
              rules={[{ required: true, message: '请填写可核对的实际证据编号' }]}
            >
              <Input />
            </Form.Item>
          )}
          {decision === 'verify' && kind === 'security_issue' && (
            <Form.Item
              name="checks"
              label="四项独立复测"
              rules={[{ required: true, message: '请完整登记复测' }]}
            >
              <StructuredField fieldKey="checks" />
            </Form.Item>
          )}
        </Form>
      </Modal>
    </div>
  );
}

export default function Admin() {
  return (
    <App>
      <AdminContent />
    </App>
  );
}
