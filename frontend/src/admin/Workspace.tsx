import { AppstoreOutlined, ArrowLeftOutlined, HomeOutlined, ReloadOutlined } from '@ant-design/icons';
import { PageContainer, ProLayout } from '@ant-design/pro-components';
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
  Empty,
  Form,
  Row as GridRow,
  Input,
  Modal,
  Result,
  Select,
  Space,
  Spin,
  Steps,
  Tabs,
  Tag,
  Tree,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import { useCallback, useEffect, useRef, useState } from 'react';
import { navigation } from '../components/navigation';
import { ApiError, api, command, newRequestID, uploadEvidence } from '../services/api';
import { forgetRequest, recoveredRequest, rememberRequest } from '../services/recovery';
import type { Field, Receipt, Row } from '../services/types';
import catalog from '../spec/catalog.json';
import { common, forms, statusNames } from '../spec/forms';
import { AdminActionFields, serializeActionExtra } from './ActionForm';
import { AdminPanelView } from './Panels';
import { screensA } from './peopleAccessDictionary';
import { screensB } from './rulesInterfacesOperations';
import type { AdminAction, AdminScreen } from './types';
import '../pages/admin.css';
import './workspace.css';

const screens = [...screensA, ...screensB];
const details: Record<string, string> = {
  organization: '12-01-02',
  onboarding: '12-01-03',
  identity: '12-01-04',
  qualification: '12-01-05',
  staff_change: '12-01-07',
  role_profile: '12-02-02',
  temporary_access: '12-02-06',
  cover_access: '12-02-07',
  export_permission: '12-02-05',
  dictionary: '12-03-02',
  code_mapping: '12-03-05',
  dictionary_import: '12-03-06',
  rule: '12-04-02',
  connection: '12-05-02',
  interface_mapping: '12-05-03',
  protocol_test: '12-05-09',
  migration: '12-05-10',
  security_check: '12-06-05',
  security_issue: '12-06-07',
  export_request: '12-06-03',
  incident: '12-07-02',
  inspection: '12-07-05',
  backup_policy: '12-07-06',
  restore_drill: '12-07-07',
  release: '12-07-08',
  handover: '12-07-11',
};
const reviewTargets: Record<string, string> = {
  role_profile: '12-02-10',
  temporary_access: '12-02-08',
  cover_access: '12-02-11',
  dictionary: '12-03-07',
  dictionary_import: '12-03-07',
  code_mapping: '12-03-07',
  rule: '12-04-09',
  release: '12-07-13',
};
const fieldDefs = (screen: AdminScreen, kind: string): Field[] => {
  const map = new Map([...common, ...(forms[kind] || [])].map((f) => [f.key, f]));
  for (const view of screen.views)
    for (const panel of [view.main, view.side])
      for (const f of panel?.fields || [])
        if (typeof f !== 'string') map.set(f.key, { ...map.get(f.key), ...f });
  return [...map.values()];
};
function serialize(screen: AdminScreen, kind: string, value: Row) {
  const out = { ...value };
  for (const f of fieldDefs(screen, kind))
    if (out[f.key] && ['date', 'datetime'].includes(f.type || ''))
      out[f.key] = dayjs(out[f.key]).format(f.type === 'date' ? 'YYYY-MM-DD' : 'YYYY-MM-DD HH:mm:ss');
  delete out.review_decision;
  delete out.review_comment;
  return out;
}
function values(screen: AdminScreen, kind: string, data: Row) {
  const out = { ...data };
  for (const f of fieldDefs(screen, kind))
    if (out[f.key] && ['date', 'datetime'].includes(f.type || '')) out[f.key] = dayjs(out[f.key]);
  return out;
}

export default function AdminWorkspace() {
  const { menu = '01' } = useParams<{ menu: string }>();
  const location = useLocation();
  const query = new URLSearchParams(location.search);
  const screen =
    screens.find((s) => s.id === (query.get('view') || `12-${menu}-01`)) ||
    screens.find((s) => s.id === `12-${menu}-01`)!;
  const { initialState: boot, setInitialState } = useModel('@@initialState');
  const { message, modal } = App.useApp();
  const [form] = Form.useForm(),
    [decisionForm] = Form.useForm();
  const [context, setContext] = useState<Row>({ datasets: {} });
  const [options, setOptions] = useState<Row>({});
  const [loading, setLoading] = useState(false),
    [writing, setWriting] = useState(false),
    [error, setError] = useState(''),
    [denied, setDenied] = useState(false),
    [dirty, setDirty] = useState(false),
    [collapsed, setCollapsed] = useState(false);
  const [filters, setFilters] = useState<Row>({}),
    [search, setSearch] = useState(''),
    [page, setPage] = useState(1),
    [refresh, setRefresh] = useState(0),
    [pending, setPending] = useState<Row>(),
    [receipt, setReceipt] = useState<Receipt>();
  const [actionDialog, setActionDialog] = useState<AdminAction>();
  const [selected, setSelected] = useState<Row>();
  const requestSequence = useRef(0),
    loadedContext = useRef(''),
    leaving = useRef(false),
    live = useRef({ dirty: false, writing: false, pending: undefined as Row | undefined });
  live.current = { dirty, writing, pending };
  const view = screen.views.find((v) => v.key === query.get('tab')) || screen.views[0];
  const listTab = screen.listTabs?.find((t) => t.key === query.get('list')) || screen.listTabs?.[0];
  const record = context.record;
  const kind = record?.kind || screen.kind;
  const native = context.native;
  const capabilities = context.capabilities || {};
  const review = screen.layout === 'review';
  const editing = review
    ? !!(capabilities.approve || capabilities.return_ || capabilities.verify)
    : (!record || !!record.can_edit) && !['detail', 'timeline', 'login'].includes(screen.layout);
  const decision = Form.useWatch('review_decision', form),
    reviewComment = Form.useWatch('review_comment', form);
  const allowed = boot?.capabilities.modules.includes(menu);
  const hasContext = !!(query.get('record') || query.get('native'));
  const chooseObject =
    !hasContext &&
    (['review', 'detail', 'timeline', 'steps'].includes(screen.layout) ||
      (screen.actions.some((a) => a.requires === 'record') && !forms[screen.kind]));
  const stateName = catalog.find((m) => m.module === menu)?.title || '系统管理';

  useEffect(() => {
    if (boot?.user) setPending(recoveredRequest(boot.user));
  }, [boot?.user]);
  useEffect(() => {
    let active = true;
    api<Row>('options', { module: menu })
      .then((v) => {
        if (active) setOptions(v);
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, [menu]);
  useEffect(() => {
    if (!allowed || denied) return;
    const seq = ++requestSequence.current;
    setLoading(true);
    setError('');
    const payload = {
      module: menu,
      view: screen.id,
      record: query.get('record') || undefined,
      native: query.get('native') || undefined,
      source: query.get('source') || listTab?.source || screen.source,
      dataset: listTab?.dataset || view.main.dataset || 'rows',
      mode: chooseObject ? 'records' : listTab?.mode || screen.mode || 'records',
      kinds: listTab?.kinds || screen.kinds || (forms[screen.kind] ? [screen.kind] : []),
      status: filters.status || listTab?.status || screen.status,
      ...filters,
      page,
    };
    api<Row>('admin_v11_api.workspace', payload)
      .then((value) => {
        if (seq !== requestSequence.current) return;
        setContext(value);
        setSelected(undefined);
        const identity = [
          menu,
          query.get('record'),
          query.get('native'),
          value.record?.version,
          hasContext ? '' : screen.id,
        ].join(':');
        if (identity !== loadedContext.current) {
          loadedContext.current = identity;
          form.resetFields();
          const data = value.record?.data || {
            ...screen.defaults,
            ...(location.state as Row)?.defaults,
            company: filters.company,
            department: filters.department,
          };
          if (value.native && !value.record) {
            const n = value.native;
            Object.assign(data, {
              target_name: n.name,
              expected_source_version: n.modified,
              source_reference: n.name,
            });
            if ((query.get('source') || screen.source) === 'staff') data.staff = n.name;
            if ((query.get('source') || screen.source) === 'roles') {
              data.copy_from = n.name;
              data.role_name = '';
              data.matrix = (value.datasets.matrix || []).map((r: Row) => ({
                doctype: r.parent,
                ...Object.fromEntries(
                  ['read', 'write', 'create', 'print', 'export', 'if_owner'].map((k) => [k, !!r[k]]),
                ),
              }));
            }
          }
          form.setFieldsValue(values(screen, value.record?.kind || screen.kind, data));
          setDirty(false);
          setReceipt(undefined);
        }
      })
      .catch((e) => {
        if (seq === requestSequence.current) {
          setError(e.message);
          setContext({ datasets: {} });
        }
      })
      .finally(() => {
        if (seq === requestSequence.current) setLoading(false);
      });
  }, [menu, screen.id, location.search, filters, page, refresh, allowed, denied]);
  useEffect(() => {
    const before = (e: BeforeUnloadEvent) => {
      if (live.current.dirty || live.current.writing || live.current.pending) e.preventDefault();
    };
    const auth = (e: Event) => {
      requestSequence.current++;
      setDenied(true);
      setContext({ datasets: {} });
      form.resetFields();
      setDirty(false);
      const b = (e as CustomEvent).detail;
      if (b?.user) setInitialState(b);
    };
    window.addEventListener('beforeunload', before);
    window.addEventListener('rehab-authority-changed', auth);
    return () => {
      window.removeEventListener('beforeunload', before);
      window.removeEventListener('rehab-authority-changed', auth);
    };
  }, [form, setInitialState]);
  useEffect(() => {
    const unblock = history.block(({ retry }) => {
      if (leaving.current || (!live.current.dirty && !live.current.writing && !live.current.pending)) {
        leaving.current = false;
        unblock();
        retry();
        return;
      }
      if (live.current.writing || live.current.pending) {
        message.warning('请先核对当前操作的原始回执。');
        return;
      }
      confirmLeave(() => {
        unblock();
        retry();
      });
    });
    return unblock;
  }, [dirty, writing, pending]);
  function confirmLeave(proceed: () => void) {
    modal.confirm({
      title: '当前有未保存内容',
      content: '保存本阶段草稿后继续，或明确放弃当前修改。',
      cancelText: '继续填写',
      footer: (_, { CancelBtn }) => (
        <Space>
          <CancelBtn />
          <Button
            onClick={async () => {
              const saved = await save();
              if (saved) {
                Modal.destroyAll();
                setDirty(false);
                live.current.dirty = false;
                proceed();
              }
            }}
          >
            保存草稿并继续
          </Button>
          <Button
            danger
            onClick={() => {
              Modal.destroyAll();
              setDirty(false);
              live.current.dirty = false;
              proceed();
            }}
          >
            放弃修改
          </Button>
        </Space>
      ),
    });
  }
  function path(target: string, params: Row = {}) {
    if (!target.startsWith('12-')) return target.replace(/^\/rehab\//, '/');
    const q = new URLSearchParams({ view: target });
    for (const [k, v] of Object.entries(params))
      if (v !== undefined && v !== null && v !== '') q.set(k, String(v));
    return `/12/${target.slice(3, 5)}?${q}`;
  }
  function navigate(target: string, params: Row = {}, defaults?: Row) {
    const perform = () => {
      if (target.startsWith('/desk') || target.startsWith('/login')) window.location.assign(target);
      else history.push(path(target, params), { defaults });
    };
    if (live.current.writing || live.current.pending) {
      message.warning('请先查询本次操作回执。');
      return;
    }
    if (live.current.dirty) confirmLeave(perform);
    else perform();
  }
  function remember(request: Row) {
    rememberRequest(boot?.user || '', request);
    setPending(request);
    live.current.pending = request;
  }
  function forget() {
    forgetRequest(boot?.user || '');
    setPending(undefined);
    live.current.pending = undefined;
  }
  function received(result: Receipt) {
    forget();
    setReceipt(result);
    setDirty(false);
    live.current.dirty = false;
    setContext((old: Row) => ({ ...old, record: result.result, native: undefined }));
    if (result.result) form.setFieldsValue(values(screen, result.result.kind, result.result.data));
    setRefresh((v) => v + 1);
    return result.result;
  }
  async function run(action: string, doc: Row | undefined, data: Row = {}, extra: Row = {}) {
    if (live.current.pending) return;
    const request = {
      module: menu,
      kind: doc?.kind || kind,
      action,
      name: doc?.name,
      expected_version: doc?.version,
      data,
      extra,
      request_id: newRequestID(),
    };
    remember(request);
    setWriting(true);
    try {
      const result = await command(request);
      return received(result);
    } catch (e) {
      if (!(e instanceof ApiError) || (e.status !== 0 && e.status < 500)) forget();
      setError((e as Error).message);
    } finally {
      setWriting(false);
      live.current.writing = false;
    }
  }
  async function save() {
    if (review || !forms[kind]) return record;
    const raw = serialize(screen, kind, form.getFieldsValue(true));
    const data = {
      ...(record?.data || {}),
      ...screen.defaults,
      ...raw,
      title: raw.title || record?.title || screen.title,
      company: raw.company || record?.company || filters.company || '',
      department: raw.department || record?.department || filters.department || '',
    };
    const saved = await run('save', record, data);
    if (saved && !query.get('record')) {
      loadedContext.current = '';
      const q = new URLSearchParams(location.search);
      q.set('view', screen.id);
      q.set('record', saved.name);
      q.delete('native');
      q.delete('source');
      leaving.current = true;
      history.replace({ pathname: location.pathname, search: `?${q}` });
    }
    return saved;
  }
  async function recover() {
    if (!pending) return;
    setWriting(true);
    try {
      const result = await api<Row>('receipt', { request_id: pending.request_id });
      if (result.found) {
        received(result.receipt);
        message.success('已找到原请求回执。');
      } else if (!pending.recovery_only)
        modal.confirm({
          title: '服务器尚未找到原请求',
          content: '可以使用同一请求号重发原内容，不创建新的同类请求。',
          okText: '重发原请求',
          cancelText: '继续等待',
          onOk: async () => received(await command(pending)),
        });
      else message.info('暂未找到原回执，请保留请求号继续查询。');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setWriting(false);
    }
  }
  async function upload(file: File) {
    let doc = record;
    if (!doc) {
      doc = await save();
      if (!doc) return;
    }
    const request = {
      module: menu,
      name: doc.name,
      expected_version: doc.version,
      request_id: newRequestID(),
      kind: doc.kind,
      evidence_upload: true,
      file,
    };
    remember(request);
    setWriting(true);
    try {
      received(await uploadEvidence(file, request));
    } catch (e) {
      if (!(e instanceof ApiError) || (e.status !== 0 && e.status < 500)) forget();
      setError((e as Error).message);
    } finally {
      setWriting(false);
    }
  }
  async function download(file: Row) {
    if (!record) return;
    const target = new URL('/api/method/rehab.admin_evidence.download', locationOrigin());
    target.searchParams.set('name', record.name);
    target.searchParams.set('file', file.name);
    const response = await fetch(target, { credentials: 'same-origin' });
    if (!response.ok) {
      setError('当前版本或文件权限已变化，未下载附件。');
      return;
    }
    const url = URL.createObjectURL(await response.blob());
    const a = document.createElement('a');
    a.href = url;
    a.download = file.file_name || '管理证据.pdf';
    a.click();
    URL.revokeObjectURL(url);
  }
  function locationOrigin() {
    return window.location.origin;
  }
  function selectRow(row: Row, dataset: string) {
    setSelected({ ...row, _dataset: dataset });
  }
  function openRow(row: Row) {
    const isRecord = !!row.kind;
    let target = screen.id;
    if (screen.layout === 'list')
      target = isRecord
        ? (row.status === 'Pending Review' ? reviewTargets[row.kind] : undefined) ||
          details[row.kind] ||
          screen.id
        : menu === '01'
          ? '12-01-05'
          : menu === '02'
            ? '12-02-03'
            : menu === '03'
              ? row._source === 'Rehab Acupoint'
                ? '12-03-03'
                : row._source === 'Rehab Resource'
                  ? '12-03-04'
                  : '12-03-02'
              : screen.id;
    const source = listTab?.source || screen.source;
    navigate(target, isRecord ? { record: row.name } : { native: row.name, source });
  }
  function actionDisabled(action: AdminAction) {
    if (writing || pending || loading) return true;
    if (action.action === 'navigate' || action.action === 'cancel') return false;
    if (action.action === 'save' || action.action === 'apply_master') return !editing;
    if (action.requires && !record && !native && !selected && !forms[kind]) return true;
    if (action.action === 'approve')
      return (
        !record || !capabilities.approve || decision !== 'approve' || !String(reviewComment || '').trim()
      );
    if (action.action === 'return')
      return !record || !capabilities.return_ || decision !== 'return' || !String(reviewComment || '').trim();
    if (action.action === 'activate') return !capabilities.activate;
    if (action.action === 'verify') return !capabilities.verify;
    return false;
  }
  async function act(action: AdminAction) {
    if (action.action === 'cancel') {
      navigate(`12-${menu}-01`);
      return;
    }
    if (action.action === 'navigate') {
      const target = screens.find((s) => s.id === action.to);
      const same = target && target.kind === kind;
      const params: Row =
        same && record
          ? { record: record.name }
          : same && native
            ? { native: native.name, source: query.get('source') || screen.source }
            : {};
      if (selected && target && !record && !native) {
        if (selected.kind && selected.kind === target.kind) params.record = selected.name;
        else if (!selected.kind) {
          params.native = selected.name;
          params.source = listTab?.source || screen.source;
        }
      }
      navigate(action.to || `12-${menu}-01`, params, action.defaults);
      return;
    }
    if (action.action === 'query_receipt' && pending) {
      await recover();
      return;
    }
    if (action.action === 'save') {
      const doc = await save();
      if (doc && action.to) navigate(action.to, action.to.endsWith('-01') ? {} : { record: doc.name });
      return;
    }
    if (action.action === 'copy') {
      if (!record) return;
      setWriting(true);
      try {
        const result = await api<Receipt>(
          'admin_v11_api.copy_version',
          { module: menu, name: record.name, expected_version: record.version, request_id: newRequestID() },
          true,
        );
        const doc = received(result);
        if (doc) navigate(details[doc.kind] || screen.id, { record: doc.name });
      } catch (e) {
        setError((e as Error).message);
      } finally {
        setWriting(false);
      }
      return;
    }
    if (['approve', 'return'].includes(action.action)) {
      const data = await form.validateFields(['review_decision', 'review_comment']);
      if (data.review_decision !== action.action) return;
      const doc = await run(
        action.action,
        record,
        {},
        { reason: data.review_comment, review_decision: action.action },
      );
      if (doc && action.to) navigate(action.to, { record: doc.name });
      return;
    }
    if (['preview', 'simulate', 'test_mapping', 'resource_impact'].includes(action.action)) {
      const doc = dirty || !record ? await save() : record;
      if (!doc) return;
      const result = await run(action.action, doc);
      if (result && action.to) navigate(action.to, { record: result.name });
      return;
    }
    decisionForm.resetFields();
    decisionForm.setFieldsValue({ reviewer: record?.reviewer || form.getFieldValue('reviewer') });
    setActionDialog(action);
  }
  async function completeAction() {
    if (!actionDialog) return;
    const extra = serializeActionExtra(actionDialog.action, await decisionForm.validateFields());
    let doc = record;
    if (actionDialog.action === 'submit') {
      form.setFieldsValue({ reviewer: extra.reviewer });
      setDirty(true);
      doc = await save();
    } else if (dirty || !doc) doc = await save();
    if (!doc) return;
    const action =
      actionDialog.action === 'execute'
        ? 'record_execution'
        : actionDialog.action === 'rollback'
          ? 'record_rollback'
          : actionDialog.action;
    const result = await run(action, doc, {}, extra);
    if (result) {
      setActionDialog(undefined);
      if (actionDialog.to)
        navigate(actionDialog.to, actionDialog.to.endsWith('-01') ? {} : { record: result.name });
    }
  }
  const onValuesChange = (changed: Row) => {
    if ('review_decision' in changed) form.setFieldValue('review_comment', undefined);
    setDirty(true);
  };
  const route = (target: string) => navigate(target);
  if (!boot) return <Spin />;
  if (denied || !allowed)
    return (
      <Result
        status="403"
        title="当前岗位未获此管理功能授权"
        extra={<Button href="/desk">返回医院桌面</Button>}
      />
    );
  return (
    <div className="rehab-admin admin-v11" data-testid="admin-v11-workspace">
      <header className="app-header">
        <div className="app-brand">
          <span className="brand-cross">✚</span>
          <strong>康复诊疗平台</strong>
        </div>
        <Button type="text" icon={<AppstoreOutlined />} onClick={() => route('/desk')}>
          应用导航
        </Button>
        <div className="header-spacer" />
        <Tag>{boot.environment}</Tag>
        <Avatar size="small">{boot.full_name?.slice(0, 1)}</Avatar>
        <span>{boot.full_name}</span>
      </header>
      <ProLayout
        title={false}
        logo={false}
        headerRender={false}
        layout="side"
        siderWidth={216}
        collapsed={collapsed}
        onCollapse={setCollapsed}
        location={{ pathname: `/12/${menu}` }}
        menu={{ locale: false }}
        route={{ routes: navigation(boot) }}
        menuItemRender={(item) => (
          <a
            href={`/rehab${item.path}`}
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
            <Badge status={error ? 'warning' : 'success'} />
            {error ? '服务连接待核对' : '院内服务已连接'}
          </div>
        )}
        token={{
          sider: {
            colorMenuBackground: '#112c43',
            colorTextMenu: '#bdd0df',
            colorTextMenuSelected: '#fff',
            colorBgMenuItemSelected: '#1668dc',
            colorTextMenuTitle: '#fff',
          },
        }}
      >
        <PageContainer
          title={screen.title}
          breadcrumbRender={() => (
            <Breadcrumb
              items={[
                { title: <HomeOutlined /> },
                { title: '系统管理' },
                { title: <a onClick={() => navigate(`12-${menu}-01`)}>{stateName}</a> },
                ...(screen.id.endsWith('-01') ? [] : [{ title: screen.title }]),
              ]}
            />
          )}
          content={
            <Space>
              <Badge color="#2785e6" />
              {record?.title ||
                native?.practitioner_name ||
                native?.name ||
                filters.company ||
                '当前岗位授权范围'}
              {record && <Tag>{statusNames[record.status] || record.status}</Tag>}
            </Space>
          }
          extra={
            <Button
              icon={<ReloadOutlined />}
              disabled={dirty || writing || !!pending}
              onClick={() => setRefresh((v) => v + 1)}
            >
              刷新
            </Button>
          }
        >
          {error && (
            <Alert
              type="error"
              showIcon
              title="本次操作未完成"
              description={error}
              closable
              onClose={() => setError('')}
            />
          )}
          {pending && (
            <Alert
              type="warning"
              showIcon
              title="当前请求回执待确认"
              description={`请求号 ${pending.request_id}`}
              action={
                <Button onClick={recover} loading={writing}>
                  查询原请求
                </Button>
              }
            />
          )}
          {receipt && (
            <Alert
              type="success"
              showIcon
              title={`已保存 · ${statusNames[receipt.status] || receipt.status}`}
              description={receipt.message}
            />
          )}
          {screen.layout === 'list' || chooseObject ? (
            <>
              <Card className="filter-card">
                <GridRow gutter={16}>
                  <Col flex="auto">
                    <Form.Item label={screen.filterLabels?.[0] || '名称 / 编号'}>
                      <Input
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                        onPressEnter={() => {
                          setFilters((f) => ({ ...f, search }));
                          setPage(1);
                        }}
                        placeholder="输入名称或编号"
                        allowClear
                      />
                    </Form.Item>
                  </Col>
                  <Col flex="220px">
                    <Form.Item label="院区 / 机构">
                      <Select
                        allowClear
                        value={filters.company}
                        options={options.companies || []}
                        onChange={(company) => {
                          setFilters((f) => ({ ...f, company, department: undefined }));
                          setPage(1);
                        }}
                      />
                    </Form.Item>
                  </Col>
                  <Col flex="180px">
                    <Form.Item label={screen.filterLabels?.[1] || '状态'}>
                      <Select
                        allowClear
                        value={filters.status}
                        options={Object.entries(statusNames).map(([value, label]) => ({ value, label }))}
                        onChange={(status) => {
                          setFilters((f) => ({ ...f, status }));
                          setPage(1);
                        }}
                      />
                    </Form.Item>
                  </Col>
                  <Col>
                    <Space>
                      <Button
                        type="primary"
                        onClick={() => {
                          setFilters((f) => ({ ...f, search }));
                          setPage(1);
                        }}
                      >
                        查询
                      </Button>
                      <Button
                        onClick={() => {
                          setSearch('');
                          setFilters({});
                          setPage(1);
                        }}
                      >
                        重置
                      </Button>
                    </Space>
                  </Col>
                </GridRow>
              </Card>
              <div className={screen.tree ? 'admin11-tree-layout' : ''}>
                {screen.tree && (
                  <Card
                    title={screen.tree === 'organization' ? '组织架构' : '字典分类'}
                    className="admin11-tree"
                  >
                    <Tree
                      blockNode
                      defaultExpandAll
                      treeData={
                        screen.tree === 'organization'
                          ? [
                              {
                                title: '医院组织',
                                key: 'all',
                                children: (options.companies || []).map((c: Row) => ({
                                  title: c.label,
                                  key: `company:${c.value}`,
                                  children: (filters.company === c.value
                                    ? options.departments || []
                                    : []
                                  ).map((d: Row) => ({ title: d.label, key: `department:${d.value}` })),
                                })),
                              },
                            ]
                          : [
                              {
                                title: '业务主数据',
                                key: 'all',
                                children: [
                                  { title: '治疗项目', key: 'therapy_types' },
                                  { title: '经络与穴位', key: 'acupoints' },
                                  { title: '设备与场地', key: 'resources' },
                                  { title: '医疗科室', key: 'departments' },
                                ],
                              },
                            ]
                      }
                      onSelect={(keys) => {
                        const key = String(keys[0] || '');
                        if (screen.tree === 'organization') {
                          setFilters((f) =>
                            key.startsWith('company:')
                              ? { ...f, company: key.slice(8), department: undefined }
                              : key.startsWith('department:')
                                ? { ...f, department: key.slice(11) }
                                : {},
                          );
                          setPage(1);
                        } else {
                          const q = new URLSearchParams(location.search);
                          q.set('source', key === 'all' ? 'therapy_types' : key);
                          history.replace({ pathname: location.pathname, search: `?${q}` });
                        }
                      }}
                    />
                  </Card>
                )}
                <Card title={chooseObject ? '选择本次办理对象' : view.main.title} className="admin11-list">
                  {screen.listTabs && (
                    <Tabs
                      activeKey={listTab?.key}
                      items={screen.listTabs.map((t) => ({ key: t.key, label: t.title }))}
                      onChange={(key) => {
                        const q = new URLSearchParams(location.search);
                        q.set('list', key);
                        setPage(1);
                        history.replace({ pathname: location.pathname, search: `?${q}` });
                      }}
                    />
                  )}
                  {context.notice && <Alert type="info" title={context.notice} />}
                  <AdminPanelView
                    panel={{ ...view.main, title: '', type: 'table', dataset: 'rows' }}
                    data={{}}
                    datasets={context.datasets || {}}
                    form={form}
                    disabled
                    options={options}
                    kind={kind}
                    module={menu}
                    record={record}
                    loading={loading}
                    onSelectRow={selectRow}
                  />
                  <div className="admin11-list-controls">
                    <span>
                      {context.listing?.total || 0} 条 · 第 {page} 页
                    </span>
                    <Space>
                      <Button disabled={page <= 1 || loading} onClick={() => setPage((p) => p - 1)}>
                        上一页
                      </Button>
                      <Button
                        disabled={page * 20 >= (context.listing?.total || 0) || loading}
                        onClick={() => setPage((p) => p + 1)}
                      >
                        下一页
                      </Button>
                      <Button
                        type="primary"
                        disabled={!selected}
                        onClick={() => selected && openRow(selected)}
                      >
                        打开所选记录
                      </Button>
                    </Space>
                  </div>
                </Card>
              </div>
            </>
          ) : (
            <>
              {screen.steps && (
                <Steps
                  size="small"
                  current={
                    record?.status === 'Completed'
                      ? screen.steps.length - 1
                      : record?.status === 'Pending Review'
                        ? 1
                        : 0
                  }
                  items={screen.steps.map((title) => ({ title }))}
                />
              )}
              {screen.views.length > 1 && (
                <Tabs
                  activeKey={view.key}
                  items={screen.views.map((v) => ({ key: v.key, label: v.title }))}
                  onChange={(key) => {
                    const q = new URLSearchParams(location.search);
                    q.set('tab', key);
                    history.replace({ pathname: location.pathname, search: `?${q}` });
                  }}
                />
              )}
              <Spin spinning={loading}>
                <Form form={form} layout="vertical" onValuesChange={onValuesChange} preserve>
                  <div className={view.side ? 'admin11-panels' : 'admin11-panels single'}>
                    <AdminPanelView
                      panel={view.main}
                      data={{ ...record?.data, ...native, ...form.getFieldsValue(true) }}
                      datasets={context.datasets || {}}
                      form={form}
                      disabled={!editing}
                      options={options}
                      kind={kind}
                      module={menu}
                      record={record}
                      reviewChoices={screen.reviewChoices}
                      onSelectRow={selectRow}
                      onUpload={upload}
                      onDownload={download}
                    />
                    {view.side && (
                      <AdminPanelView
                        panel={view.side}
                        data={{ ...record?.data, ...native, ...form.getFieldsValue(true) }}
                        datasets={context.datasets || {}}
                        form={form}
                        disabled={!editing}
                        options={options}
                        kind={kind}
                        module={menu}
                        record={record}
                        reviewChoices={screen.reviewChoices}
                        onSelectRow={selectRow}
                        onUpload={upload}
                        onDownload={download}
                      />
                    )}
                  </div>
                </Form>
              </Spin>
              {record?.activation_blocker && (
                <Alert type="warning" showIcon title={record.activation_blocker} />
              )}
              {record && (
                <div className="admin11-record-tools">
                  <Space wrap>
                    <Tag>版本 {record.revision}</Tag>
                    <Typography.Text type="secondary">{record.name}</Typography.Text>
                    {editing && !review && (
                      <Button disabled={writing || !!pending} onClick={save}>
                        保存本阶段草稿
                      </Button>
                    )}
                    {capabilities.submit && !screen.actions.some((a) => a.action === 'submit') && (
                      <Button onClick={() => act({ label: '提交审核', action: 'submit' })}>提交审核</Button>
                    )}
                    {capabilities.activate && !screen.actions.some((a) => a.action === 'activate') && (
                      <Button onClick={() => act({ label: '核对并执行生效', action: 'activate' })}>
                        核对并执行生效
                      </Button>
                    )}
                    <Button
                      onClick={() => navigate(screen.id, { record: record.name, tab: view.key })}
                      disabled={dirty}
                    >
                      重新核对来源
                    </Button>
                  </Space>
                </div>
              )}
            </>
          )}
          <div className="admin11-footer" style={{ left: collapsed ? 80 : 216 }}>
            <Typography.Text type="secondary">
              {record ? `当前版本 ${record.revision}` : '请选择当前业务对象'}
              {dirty ? ' · 有未保存内容' : ''}
            </Typography.Text>
            <Space wrap>
              {screen.actions.map((action, i) => (
                <Button
                  key={`${action.action}-${i}`}
                  type={action.primary ? 'primary' : 'default'}
                  danger={action.danger}
                  disabled={actionDisabled(action)}
                  loading={writing}
                  onClick={() => act(action).catch((e) => setError(e.message || '请核对必填内容。'))}
                >
                  {action.label}
                </Button>
              ))}
            </Space>
          </div>
        </PageContainer>
      </ProLayout>
      <Modal
        open={!!actionDialog}
        title={actionDialog?.label}
        onCancel={() => !writing && setActionDialog(undefined)}
        onOk={() => completeAction().catch((e) => setError(e.message || '请核对必填内容。'))}
        okText={actionDialog?.label || '确认'}
        cancelText="取消"
        confirmLoading={writing}
        destroyOnHidden
      >
        <Form form={decisionForm} layout="vertical">
          {actionDialog && (
            <AdminActionFields
              action={actionDialog.action}
              kind={kind}
              record={record}
              form={decisionForm}
              options={{ ...options, current_user: boot.user }}
            />
          )}
        </Form>
      </Modal>
    </div>
  );
}
