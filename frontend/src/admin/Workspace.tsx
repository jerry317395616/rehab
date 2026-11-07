import { AppstoreOutlined, HomeOutlined, ReloadOutlined } from '@ant-design/icons';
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
  Collapse,
  DatePicker,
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
import { useEffect, useMemo, useRef, useState } from 'react';
import { navigation, navigationHref } from '../components/navigation';
import { ApiError, api, command, newRequestID, uploadEvidence } from '../services/api';
import { forgetRequest, recoveredRequest, rememberRequest } from '../services/recovery';
import type { Field, Receipt, Row } from '../services/types';
import catalog from '../spec/catalog.json';
import { common, forms, statusNames } from '../spec/forms';
import { AdminActionFields, serializeActionExtra } from './ActionForm';
import { nativeDefaults, objectRoute, outputScreen } from './context';
import { AdminLookupControl, AdminPanelView } from './Panels';
import { screensA } from './peopleAccessDictionary';
import ProjectManagement, { type Catalog } from './ProjectManagement';
import ClinicalTemplates from './ClinicalTemplates';
import { MedicalTemplates } from './MedicalTemplates';
import OptimizationRules from './OptimizationRules';
import AcupointDictionary from './AcupointDictionary';
import StaffProjectScope from './StaffProjectScope';
import { screensB } from './rulesInterfacesOperations';
import RoleManagement from './RoleManagement';
import RosterDetails from './RosterDetails';
import RosterPlans from './RosterPlans';
import StaffDirectoryTable from './StaffDirectoryTable';
import TeamManagement, { DepartmentTree } from './TeamManagement';
import type { AdminAction, AdminScreen, AdminView } from './types';
import '../pages/admin.css';
import './workspace.css';

const screens = [...screensA, ...screensB];
const fallbackView: AdminView = {
  key: 'unavailable',
  title: '页面未配置',
  main: { title: '页面未配置', type: 'table', dataset: 'rows' },
};
const fallbackScreen: AdminScreen = {
  id: '12-01-01',
  title: '组织与人员',
  kind: 'organization',
  layout: 'list',
  views: [fallbackView],
  actions: [],
};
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
  remote_session: '12-06-04',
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
const isManagedKind = (kind: string) => !!forms[kind] || kind === 'remote_session';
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

function AdminWorkspaceContent() {
  const { menu: routeMenu = '01' } = useParams<{ menu: string }>();
  const teamsPage = routeMenu === '08';
  const templatesPage = routeMenu === '11';
  const dictionaryPage = routeMenu === '12';
  const staffProjectPage = routeMenu === '13';
  const medicalTemplatePage = routeMenu === '14';
  const rosterPlanPage = routeMenu === '15';
  const rosterDetailPage = routeMenu === '16';
  const optimizationRulesPage = routeMenu === '17';
  const rosterPage = rosterPlanPage || rosterDetailPage;
  const projectCatalog: Catalog | undefined =
    routeMenu === '09' ? 'order' : routeMenu === '10' ? 'therapy' : undefined;
  const standalonePage = teamsPage || templatesPage || dictionaryPage || staffProjectPage || medicalTemplatePage || rosterPage || optimizationRulesPage || !!projectCatalog;
  const menu = teamsPage || staffProjectPage ? '01' : rosterPage || optimizationRulesPage ? '04' : projectCatalog || templatesPage || dictionaryPage || medicalTemplatePage ? '03' : routeMenu;
  const location = useLocation();
  const query = useMemo(() => new URLSearchParams(location.search), [location.search]);
  const baseScreen =
    screens.find((s) => s.id.startsWith(`12-${menu}-`) && s.id === query.get('view')) ||
    screens.find((s) => s.id === `12-${menu}-01`) ||
    fallbackScreen;
  const { initialState: boot, setInitialState } = useModel('@@initialState');
  const { message, modal } = App.useApp();
  const [form] = Form.useForm(),
    [decisionForm] = Form.useForm();
  const [context, setContext] = useState<Row>({ datasets: {} });
  const screen = useMemo(
    () =>
      baseScreen.id === '12-02-05' &&
      (query.get('workflow') === 'output-permission' ||
        (query.get('record') === context.record?.name && context.record?.kind === 'export_permission'))
        ? outputScreen(baseScreen, context.record)
        : baseScreen,
    [baseScreen, query, context.record],
  );
  const [options, setOptions] = useState<Row>({});
  const [loading, setLoading] = useState(false),
    [writing, setWriting] = useState(false),
    [error, setError] = useState(''),
    [denied, setDenied] = useState(false),
    [dirty, setDirty] = useState(false),
    [collapsed, setCollapsed] = useState(false);
  const [filterModule, setFilterModule] = useState(menu);
  const [rawFilters, setFilters] = useState<Row>({}),
    [search, setSearch] = useState(''),
    [page, setPage] = useState(1),
    [refresh, setRefresh] = useState(0),
    [pending, setPending] = useState<Row>(),
    [receipt, setReceipt] = useState<Receipt>();
  const filters = useMemo(() => (filterModule === menu ? rawFilters : {}), [filterModule, menu, rawFilters]);
  const [actionDialog, setActionDialog] = useState<AdminAction>();
  const [selected, setSelected] = useState<Row>();
  const [auditOutput, setAuditOutput] = useState<Row>();
  const initialCompany = query.get('company') || undefined;
  const leaveDialogOpen = useRef(false);
  const requestSequence = useRef(0),
    loadedContext = useRef(''),
    loadedObject = useRef(''),
    navigationGuard = useRef<(retry: () => void, next: { pathname: string; search: string }) => void>(
      () => {},
    ),
    live = useRef({ dirty: false, writing: false, pending: undefined as Row | undefined });
  live.current = { dirty, writing, pending };
  const view: AdminView =
    screen.views.find((v) => v.key === query.get('tab')) || screen.views[0] || fallbackView;
  const listTab = screen.listTabs?.find((t) => t.key === query.get('list')) || screen.listTabs?.[0];
  const showRoleTab = !!boot?.capabilities.role_management && screen.id === '12-02-01';
  const roleMaintenance =
    showRoleTab &&
    (query.get('list') === 'maintenance' ||
      !['list', 'view', 'record', 'native', 'source'].some((key) => query.has(key)));
  const objectKey = `${menu}:${query.get('record') || ''}:${query.get('native') || ''}:${query.get('source') || listTab?.source || screen.source || ''}:${query.get('workflow') || ''}:${listTab?.key || ''}:${!query.get('record') && !query.get('native') ? screen.id : ''}`;
  const currentContext = context.objectKey === objectKey ? context : { datasets: {} };
  const record = currentContext.record;
  const kind = record?.kind || screen.kind;
  const native = currentContext.native;
  const capabilities = currentContext.capabilities || {};
  const review =
    record?.status === 'Pending Review' || (screen.layout === 'review' && (!record || !record.can_edit));
  const editing = review
    ? !!(capabilities.approve || capabilities.return_ || capabilities.verify)
    : (record ? !!record.can_edit : !!boot?.capabilities.create_kinds.includes(kind)) &&
      !['timeline', 'login'].includes(screen.layout) &&
      (screen.layout !== 'detail' ||
        view.main.type === 'form' ||
        view.side?.type === 'form' ||
        ['12-04-08', '12-03-06'].includes(screen.id));
  const decision = Form.useWatch('review_decision', form),
    reviewComment = Form.useWatch('review_comment', form);
  const allowed = optimizationRulesPage ? boot?.capabilities.optimization_rule_management : rosterDetailPage ? boot?.capabilities.roster_detail_management : rosterPlanPage ? boot?.capabilities.roster_plan_management : medicalTemplatePage ? boot?.capabilities.medical_template_management : staffProjectPage ? boot?.capabilities.staff_project_management : dictionaryPage ? boot?.capabilities.acupoint_dictionary_management : templatesPage ? boot?.capabilities.clinical_template_management : teamsPage
    ? (boot?.capabilities.team_management ?? boot?.capabilities.modules.includes('01'))
    : projectCatalog === 'order'
      ? boot?.capabilities.order_item_management
      : projectCatalog === 'therapy'
        ? boot?.capabilities.therapy_item_management
        : boot?.capabilities.modules.includes(menu);
  const canReadAudit =
    boot?.user === 'Administrator' ||
    boot?.roles.some((role) =>
      ['System Manager', 'Rehab System Administrator', 'Rehab Security Reviewer'].includes(role),
    );
  const hasContext = !!(query.get('record') || query.get('native'));
  const chooseObject =
    !hasContext &&
    ((['review', 'detail', 'timeline', 'steps'].includes(screen.layout) && screen.id !== '12-03-06') ||
      (screen.actions.some((a) => a.requires === 'record') && !isManagedKind(screen.kind)));
  const source =
    query.get('source') ||
    listTab?.source ||
    (listTab?.mode === 'records' || listTab?.mode === 'events' ? undefined : screen.source);
  const staffDirectory = screen.id === '12-01-01' && source === 'staff';
  const draftValues = Form.useWatch((value: Row) => value, { form, preserve: true }) || {};
  const panelData = {
    ...native,
    ...record?.data,
    ...(record ? { name: record.name, status: record.status, revision: record.revision } : {}),
    ...draftValues,
  };
  const visibleFields = [view.main, view.side].flatMap((panel) =>
    (panel?.type === 'form' ? panel.fields || [] : []).map((field) =>
      typeof field === 'string' ? field : field.key,
    ),
  );
  const stateName = optimizationRulesPage ? '智能排程规则' : rosterDetailPage ? '排班明细管理' : rosterPlanPage ? '排班计划管理' : medicalTemplatePage ? '病历模板管理' : staffProjectPage ? '人员项目对照' : dictionaryPage ? '穴位字典' : templatesPage ? '专项字段模板' : teamsPage
    ? '治疗组管理'
    : projectCatalog === 'order'
      ? '医嘱项目管理'
      : projectCatalog === 'therapy'
        ? '治疗项目管理'
        : catalog.find((m) => m.module === menu)?.title || '系统管理';

  useEffect(() => {
    if (boot?.user) setPending(recoveredRequest(boot.user));
  }, [boot?.user]);
  useEffect(() => {
    let active = true;
    setOptions({});
    if (medicalTemplatePage || rosterPage || optimizationRulesPage) return;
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
  }, [menu, medicalTemplatePage, rosterPage, optimizationRulesPage]);
  useEffect(() => {
    setFilterModule(menu);
    setFilters(initialCompany ? { company: initialCompany } : {});
    setSearch('');
    setPage(1);
  }, [menu, initialCompany]);
  const requestedRecord = query.get('record') || undefined;
  const requestedNative = query.get('native') || undefined;
  const requestPayload = useMemo(
    () => ({
      module: menu,
      view: screen.id,
      record: requestedRecord,
      native: requestedNative,
      source,
      dataset: listTab?.dataset || (source ? source : 'rows'),
      mode:
        chooseObject && source
          ? 'native'
          : chooseObject
            ? 'records'
            : listTab?.mode || screen.mode || 'records',
      kinds: listTab?.kinds || screen.kinds || (isManagedKind(screen.kind) ? [screen.kind] : []),
      status: filters.status || listTab?.status || screen.status,
      ...filters,
      page,
    }),
    [
      menu,
      screen.id,
      screen.kind,
      screen.kinds,
      screen.mode,
      screen.status,
      requestedRecord,
      requestedNative,
      source,
      listTab,
      chooseObject,
      filters,
      page,
    ],
  );
  const defaultValues = useRef<Row>({});
  defaultValues.current = {
    ...screen.defaults,
    ...(location.state as Row)?.defaults,
    company: filters.company,
    department: filters.department,
  };
  const formContext = useRef({ screen, kind: screen.kind });
  formContext.current = { screen, kind: screen.kind };
  useEffect(() => {
    if (standalonePage || roleMaintenance) {
      requestSequence.current++;
      loadedContext.current = '';
      loadedObject.current = '';
      setError('');
      setDenied(false);
      setReceipt(undefined);
      setLoading(false);
      return;
    }
    if (!allowed || denied) return;
    const seq = ++requestSequence.current;
    const refreshVersion = refresh;
    const changedObject = loadedObject.current !== objectKey;
    if (changedObject) {
      loadedObject.current = objectKey;
      loadedContext.current = '';
      form.resetFields();
      setContext({ objectKey, datasets: {} });
      setSelected(undefined);
      setReceipt(undefined);
      setAuditOutput(undefined);
      setDirty(false);
      live.current.dirty = false;
      setActionDialog(undefined);
      decisionForm.resetFields();
    }
    setLoading(true);
    setSelected(undefined);
    setError('');
    api<Row>('admin_v11_api.workspace', requestPayload)
      .then((value) => {
        if (seq !== requestSequence.current) return;
        setContext({ ...value, objectKey });
        setSelected(undefined);
        const identity = `${objectKey}:${value.record?.version || ''}:${refreshVersion}`;
        if (identity !== loadedContext.current && !live.current.dirty) {
          loadedContext.current = identity;
          const config = formContext.current;
          const data = value.record?.data || {
            ...defaultValues.current,
            ...(value.native
              ? nativeDefaults(requestPayload.source || '', value.native, value.datasets || {})
              : {}),
          };
          form.resetFields();
          form.setFieldsValue(values(config.screen, value.record?.kind || config.kind, data));
        }
      })
      .catch((e) => {
        if (seq === requestSequence.current) {
          setError(e.message);
          setContext({ objectKey, datasets: {} });
        }
      })
      .finally(() => {
        if (seq === requestSequence.current) setLoading(false);
      });
    return () => {
      if (seq === requestSequence.current) requestSequence.current++;
    };
  }, [
    requestPayload,
    objectKey,
    refresh,
    allowed,
    denied,
    form,
    decisionForm,
    standalonePage,
    roleMaintenance,
  ]);
  useEffect(() => {
    const before = (e: BeforeUnloadEvent) => {
      if (live.current.dirty || live.current.writing || live.current.pending) e.preventDefault();
    };
    const auth = (e: Event) => {
      requestSequence.current++;
      setDenied(true);
      setContext({ datasets: {} });
      setActionDialog(undefined);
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
    let active = true;
    let unblock = () => {};
    let stopRestore = () => {};
    const install = () => {
      unblock = history.block(({ retry, location: next }) => {
        navigationGuard.current(() => {
          unblock();
          stopRestore();
          stopRestore = history.listen(() => {
            stopRestore();
            if (active) install();
          });
          retry();
        }, next);
      });
    };
    install();
    return () => {
      active = false;
      stopRestore();
      unblock();
    };
  }, []);
  function confirmLeave(proceed: () => void) {
    if (leaveDialogOpen.current) return;
    leaveDialogOpen.current = true;
    const dialog = modal.confirm({
      title: '当前有未保存内容',
      content: '保存本阶段草稿后继续，或明确放弃当前修改。',
      cancelText: '继续填写',
      afterClose: () => {
        leaveDialogOpen.current = false;
      },
      footer: (_, { CancelBtn }) => (
        <Space>
          <CancelBtn />
          {!review && (
            <Button
              onClick={async () => {
                if (await save(false)) {
                  dialog.destroy();
                  proceed();
                }
              }}
            >
              保存草稿并继续
            </Button>
          )}
          <Button
            danger
            onClick={() => {
              dialog.destroy();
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
  navigationGuard.current = (retry, next) => {
    if (live.current.writing || live.current.pending) {
      message.warning('请先核对当前操作的原始回执。');
      return;
    }
    if (objectRoute(location.pathname, location.search) === objectRoute(next.pathname, next.search)) {
      retry();
      return;
    }
    if (live.current.dirty) confirmLeave(retry);
    else retry();
  };
  function path(target: string, params: Row = {}) {
    if (!target.startsWith('12-')) return target.replace(/^\/rehab\//, '/');
    const q = new URLSearchParams({ view: target });
    for (const [k, v] of Object.entries(params))
      if (v !== undefined && v !== null && v !== '') q.set(k, String(v));
    return `/12/${target.slice(3, 5)}?${q}`;
  }
  function navigate(target: string, params: Row = {}, defaults?: Row) {
    if (live.current.writing || live.current.pending) {
      message.warning('请先查询本次操作回执。');
      return;
    }
    if (target.startsWith('/desk') || target.startsWith('/login')) {
      const leave = () => window.location.assign(target);
      if (live.current.dirty) confirmLeave(leave);
      else leave();
    } else history.push(path(target, params), { defaults });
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
    if ((result as any).download_ready) {
      setAuditOutput(result);
      return undefined;
    }
    setReceipt(result);
    setDirty(false);
    live.current.dirty = false;
    if ((result as any).original_context) {
      setRefresh((value) => value + 1);
      return undefined;
    }
    setContext((old: Row) => ({ ...old, objectKey, record: result.result, native: undefined }));
    if (result.result) form.setFieldsValue(values(screen, result.result.kind, result.result.data));
    if (query.get('record') === result.result?.name) setRefresh((v) => v + 1);
    return result.result;
  }
  async function run(action: string, doc: Row | undefined, data: Row = {}, extra: Row = {}) {
    if (live.current.pending || live.current.writing) return;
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
    live.current.writing = true;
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
  async function save(updateRoute = true) {
    if (review || !isManagedKind(kind)) return record;
    if (!form.getFieldValue('company') && !record?.company && !filters.company) {
      message.warning('请先选择本次办理的实际院区 / 机构。');
      return undefined;
    }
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
    if (saved && updateRoute && !query.get('record')) {
      loadedContext.current = '';
      const q = new URLSearchParams(location.search);
      q.set('view', screen.id);
      q.set('record', saved.name);
      q.delete('native');
      q.delete('source');
      history.replace({ pathname: location.pathname, search: `?${q}` });
    }
    return saved;
  }
  async function recover() {
    if (!pending) return;
    setWriting(true);
    live.current.writing = true;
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
          onOk: async () => {
            setWriting(true);
            live.current.writing = true;
            try {
              const { method, module: _module, kind: _kind, ...args } = pending;
              const response = method
                ? await api<Receipt>(
                    method,
                    method === 'admin_v11_audit.export_evidence'
                      ? {
                          source: pending.source,
                          name: pending.name,
                          expected_version: pending.expected_version,
                          purpose: pending.purpose,
                          request_id: pending.request_id,
                        }
                      : method === 'admin_v11_audit.export_record'
                        ? {
                            module: pending.module,
                            name: pending.name,
                            expected_version: pending.expected_version,
                            purpose: pending.purpose,
                            request_id: pending.request_id,
                          }
                        : method === 'admin_v11_api.original_request'
                          ? args
                          : {
                              module: pending.module,
                              name: pending.name,
                              expected_version: pending.expected_version,
                              request_id: pending.request_id,
                            },
                    true,
                  )
                : pending.evidence_upload
                  ? await uploadEvidence(pending.file, pending)
                  : await command(pending);
              received(response);
            } finally {
              setWriting(false);
              live.current.writing = false;
            }
          },
        });
      else message.info('暂未找到原回执，请保留请求号继续查询。');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setWriting(false);
      live.current.writing = false;
    }
  }
  async function upload(file: File) {
    let doc = record;
    if (dirty || !doc) {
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
    live.current.writing = true;
    try {
      received(await uploadEvidence(file, request));
    } catch (e) {
      if (!(e instanceof ApiError) || (e.status !== 0 && e.status < 500)) forget();
      setError((e as Error).message);
    } finally {
      setWriting(false);
      live.current.writing = false;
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
    const isRecord = (!row._source || row._source === 'Rehab Admin Record') && isManagedKind(row.kind);
    let target = screen.id;
    if (screen.layout === 'list')
      target = isRecord
        ? (row.status === 'Pending Review' ? reviewTargets[row.kind] : undefined) ||
          details[row.kind] ||
          screen.id
        : menu === '01'
          ? ['Medical Department', 'Rehab Therapy Team'].includes(row._source)
            ? '12-01-02'
            : '12-01-05'
          : menu === '02'
            ? '12-02-03'
            : menu === '03'
              ? row._source === 'Rehab Acupoint'
                ? '12-03-03'
                : row._source === 'Rehab Resource'
                  ? '12-03-04'
                  : '12-03-02'
              : menu === '06'
                ? '12-06-02'
                : screen.id;
    navigate(
      target,
      isRecord
        ? { record: row.name, ...(row.kind === 'export_permission' ? { workflow: 'output-permission' } : {}) }
        : { native: row.name, source },
    );
  }
  function actionDisabled(action: AdminAction) {
    if (writing || pending || loading) return true;
    if (
      record?.kind === 'remote_session' &&
      action.action === 'navigate' &&
      action.to === '12-06-02' &&
      !canReadAudit
    )
      return true;
    if (action.action === 'navigate' || action.action === 'cancel')
      return action.requires === 'selection' && !record && !native && !selected;
    if (action.action === 'save' || action.action === 'apply_master')
      return !editing || review || capabilities.save === false;
    if (action.action === 'copy') return !record || !capabilities.copy;
    if (action.action === 'assign') return capabilities.assign === false;
    if (action.action === 'revoke') return !capabilities.revoke;
    if (action.action === 'submit') return !editing || (!!record && !capabilities.submit);
    if (action.action === 'retry') return !native || !!pending;
    if (action.action === 'query_receipt') return !native && !pending;
    if (action.action === 'acupoint_preview') return record?.status !== 'Pending Verification';
    if (action.action === 'acupoint_approve')
      return record?.status !== 'Pending Verification' || !record?.result?.acupoint_review?.digest;
    if (action.requires && !record && !native && !selected && !isManagedKind(kind)) return true;
    if (action.action === 'approve')
      return (
        !record || !capabilities.approve || decision !== 'approve' || !String(reviewComment || '').trim()
      );
    if (action.action === 'return')
      return !record || !capabilities.return_ || decision !== 'return' || !String(reviewComment || '').trim();
    if (action.action === 'activate') return !capabilities.activate;
    if (action.action === 'verify')
      return (
        !capabilities.verify ||
        (!!screen.reviewChoices?.length && (decision !== 'approve' || !String(reviewComment || '').trim()))
      );
    if (action.action === 'start') return !capabilities.start;
    if (['feedback', 'save_feedback', 'record_remote_session'].includes(action.action))
      return !capabilities.feedback;
    if (action.action === 'verify_remote_session')
      return !capabilities.verify || record?.reviewer !== boot?.user;
    return false;
  }
  async function act(action: AdminAction) {
    if (action.action === 'cancel') {
      navigate(`12-${menu}-01`);
      return;
    }
    if (
      action.action === 'download' &&
      native &&
      ['admin_events', 'audit_outputs', 'activity_logs'].includes(source || '')
    ) {
      decisionForm.resetFields();
      setActionDialog(action);
      return;
    }
    if (action.action === 'download') {
      if (record && ['dictionary_import', 'rule'].includes(record.kind)) {
        if (dirty) {
          setError('当前仍有未保存改动。请保存并重新运行本版本预览或模拟后再导出结果。');
          return;
        }
        decisionForm.resetFields();
        setActionDialog(action);
      } else setError('当前来源尚未接入受控结果导出。仅支持审计事件、字典导入异常行和规则模拟结果。');
      return;
    }
    if (action.action === 'navigate') {
      if (record?.kind === 'remote_session' && ['12-06-02', '12-07-04'].includes(action.to || '')) {
        const session = currentContext.datasets?.remote_sessions?.[0];
        const reference =
          action.to === '12-06-02'
            ? session?.audit_event || currentContext.datasets?.events?.[0]?.name
            : record.data?.related_incident || session?.related_incident;
        if (!reference) {
          setError(
            action.to === '12-06-02'
              ? '当前会话尚未产生可核对的实际审计事件。'
              : '当前会话尚未关联真实故障工单。',
          );
          return;
        }
        navigate(
          action.to || '12-06-04',
          action.to === '12-06-02' ? { native: reference, source: 'admin_events' } : { record: reference },
        );
        return;
      }
      if (menu === '06' && action.to === '12-02-09') {
        const event = native || selected;
        if (!event || !source) {
          setError('请先选择需要核对的原审计事件。');
          return;
        }
        navigate('12-06-08', { native: event.name, source, tab: 'snapshot' });
        return;
      }
      const target = screens.find((s) => s.id === action.to);
      const same = target && target.layout !== 'list' && target.kind === kind;
      const preserveNative =
        !!native &&
        !!target?.source &&
        target.layout !== 'list' &&
        ['05', '06'].includes(menu) &&
        target.id.startsWith(`12-${menu}-`) &&
        target.kind !== 'export_request';
      const params: Row =
        same && record
          ? { record: record.name }
          : (same || preserveNative) && native
            ? { native: native.name, source }
            : {};
      if (selected && target && target.layout !== 'list' && !record && !native) {
        if (
          (!selected._source || selected._source === 'Rehab Admin Record') &&
          selected.kind &&
          selected.kind === target.kind
        )
          params.record = selected.name;
        else if (
          ((selected._source && selected._source !== 'Rehab Admin Record') || !selected.kind) &&
          !(target.kind === 'organization' && !['departments', 'teams'].includes(source || ''))
        ) {
          params.native = selected.name;
          params.source = source;
        }
      }
      if (same && !review && editing && (dirty || (!record && !native && screen.layout === 'form'))) {
        const saved = await save(false);
        if (!saved) return;
        params.record = saved.name;
        delete params.native;
        delete params.source;
      }
      navigate(action.to || `12-${menu}-01`, params, action.defaults);
      return;
    }
    if (action.action === 'query_receipt' && pending) {
      await recover();
      return;
    }
    if (native && menu === '05' && ['query_receipt', 'retry'].includes(action.action)) {
      decisionForm.resetFields();
      setActionDialog(action);
      return;
    }
    if (action.action === 'save') {
      const doc = await save(!action.to);
      if (doc && action.to) navigate(action.to, action.to.endsWith('-01') ? {} : { record: doc.name });
      return;
    }
    if (action.action === 'copy') {
      if (!record) return;
      const request = {
        module: menu,
        kind,
        action: 'copy',
        name: record.name,
        expected_version: record.version,
        request_id: newRequestID(),
        method: 'admin_v11_api.copy_version',
      };
      remember(request);
      setWriting(true);
      live.current.writing = true;
      let doc: Row | undefined;
      try {
        doc = received(
          await api<Receipt>(
            request.method,
            {
              module: menu,
              name: record.name,
              expected_version: record.version,
              request_id: request.request_id,
            },
            true,
          ),
        );
      } catch (e) {
        if (!(e instanceof ApiError) || (e.status !== 0 && e.status < 500)) forget();
        setError((e as Error).message);
      } finally {
        setWriting(false);
        live.current.writing = false;
      }
      if (doc) navigate(details[doc.kind] || screen.id, { record: doc.name });
      return;
    }
    if (['approve', 'return'].includes(action.action)) {
      const data = await form.validateFields(['review_decision', 'review_comment']);
      if (data.review_decision !== action.action) return;
      if (action.action === 'approve' && kind === 'rule' && record?.data?.domain === '筛查') {
        decisionForm.resetFields();
        decisionForm.setFieldsValue({ reason: data.review_comment, review_decision: action.action });
        setActionDialog(action);
        return;
      }
      const doc = await run(
        action.action,
        record,
        {},
        { reason: data.review_comment, review_decision: action.action },
      );
      if (doc && action.to) navigate(action.to, action.to.endsWith('-01') ? {} : { record: doc.name });
      return;
    }
    if (
      ['preview', 'simulate', 'test_mapping', 'resource_impact', 'acupoint_preview'].includes(action.action)
    ) {
      const doc = dirty || !record ? await save(!action.to) : record;
      if (!doc) return;
      const result = await run(action.action, doc);
      if (result && action.to) navigate(action.to, action.to.endsWith('-01') ? {} : { record: result.name });
      return;
    }
    decisionForm.resetFields();
    decisionForm.setFieldsValue({
      reviewer: record?.reviewer || form.getFieldValue('reviewer'),
      ...(action.action === 'verify' && screen.reviewChoices?.length ? { reason: reviewComment } : {}),
    });
    setActionDialog(action);
  }
  async function completeAction() {
    if (!actionDialog) return;
    const extra = serializeActionExtra(actionDialog.action, await decisionForm.validateFields());
    if (actionDialog.action === 'download' && (native || record)) {
      await exportAudit(extra.purpose);
      return;
    }
    if (native && menu === '05' && ['query_receipt', 'retry'].includes(actionDialog.action)) {
      await originalRequest(actionDialog, extra);
      return;
    }
    let doc = record;
    if (actionDialog.action === 'submit') {
      form.setFieldsValue({
        reviewer: extra.reviewer,
        reason: extra.reason,
        ...(extra.impact_acknowledged === true ? { impact_acknowledged: true } : {}),
      });
      setDirty(true);
      doc = await save(!actionDialog.to);
    } else if (['apply_master', 'staff_change_prepare'].includes(actionDialog.action)) {
      form.setFieldValue('reason', extra.reason);
      doc = await save(!actionDialog.to);
    } else if (!review && (dirty || !doc)) doc = await save(!actionDialog.to);
    if (!doc) return;
    const action =
      actionDialog.action === 'execute' && ['release', 'restore_drill'].includes(kind)
        ? 'record_execution'
        : actionDialog.action === 'rollback' && kind === 'release'
          ? 'record_rollback'
          : actionDialog.action;
    if (action === 'approve') {
      const current = await form.validateFields(['review_decision', 'review_comment']);
      if (current.review_decision !== 'approve') throw new Error('审核结论已变化，请重新核对。');
      extra.reason = current.review_comment;
      extra.review_decision = 'approve';
    }
    const result = await run(action, doc, {}, extra);
    if (result) {
      setActionDialog(undefined);
      if (action === 'inspection_issue' && result.result?.related_incident) {
        navigate('12-07-04', { record: result.result.related_incident });
        return;
      }
      if (actionDialog.to)
        navigate(actionDialog.to, actionDialog.to.endsWith('-01') ? {} : { record: result.name });
    }
  }
  async function originalRequest(action: AdminAction, extra: Row) {
    if (!native || !source || live.current.pending || live.current.writing) return;
    const request = {
      module: menu,
      kind,
      method: 'admin_v11_api.original_request',
      source,
      name: native.name,
      expected_version: native.modified,
      action: action.action,
      request_id: newRequestID(),
      extra: { ...extra, original_request_id: native.request_id },
    };
    remember(request);
    setWriting(true);
    live.current.writing = true;
    try {
      const { module: _module, kind: _kind, method, ...args } = request;
      const result = await api<Receipt>(method, args, true);
      if (result.request_id !== request.request_id) throw new ApiError('未取得可核验的原请求回执。', 0);
      received(result);
      setActionDialog(undefined);
    } catch (e) {
      if (!(e instanceof ApiError) || (e.status !== 0 && e.status < 500)) forget();
      setError((e as Error).message);
    } finally {
      setWriting(false);
      live.current.writing = false;
    }
  }
  async function downloadAudit(output: Row) {
    const url = new URL('/api/method/rehab.admin_v11_audit.download', window.location.origin);
    url.searchParams.set('name', output.name);
    const response = await fetch(url, { credentials: 'same-origin' });
    if (!response.ok) throw new Error('未通过当前来源、本人输出权限或有效期核验。请重新核对输出记录。');
    const blob = URL.createObjectURL(await response.blob());
    const link = document.createElement('a');
    link.href = blob;
    link.download = `management-evidence-${output.name}.csv`;
    link.click();
    URL.revokeObjectURL(blob);
    message.success('已完成本次受控证据下载。');
  }
  async function exportAudit(purpose: string) {
    if (live.current.pending || live.current.writing) return;
    const recordOutput = !native && record && ['dictionary_import', 'rule'].includes(record.kind);
    if (!recordOutput && (!native || !source)) return;
    if (recordOutput && dirty) throw new Error('请先保存并重新运行本版本预览或模拟，再导出结果。');
    const args: Row = {
      ...(recordOutput ? { module: menu } : { source }),
      name: recordOutput ? record.name : native.name,
      expected_version: recordOutput ? record.version : native.modified,
      purpose,
      request_id: newRequestID(),
    };
    const request: Row = {
      ...args,
      module: menu,
      kind,
      action: 'download',
      method: recordOutput ? 'admin_v11_audit.export_record' : 'admin_v11_audit.export_evidence',
    };
    remember(request);
    setWriting(true);
    live.current.writing = true;
    let output: Row | undefined;
    try {
      output = await api<Row>(request.method, args, true);
      if (output.request_id !== request.request_id || !output.download_ready)
        throw new ApiError('未取得可核验的证据输出回执，请查询原请求。', 0);
      forget();
      setAuditOutput(output);
      setActionDialog(undefined);
    } catch (e) {
      if (!(e instanceof ApiError) || (e.status !== 0 && e.status < 500)) forget();
      setError((e as Error).message);
    } finally {
      setWriting(false);
      live.current.writing = false;
    }
    if (output?.download_ready) await downloadAudit(output);
  }
  const sourceLoadSequence = useRef(0);
  const onValuesChange = (changed: Row) => {
    if ('review_decision' in changed) form.setFieldValue('review_comment', undefined);
    if ('staff' in changed && ['identity', 'staff_change'].includes(kind)) {
      const selectedStaff = changed.staff;
      const sourceSeq = ++sourceLoadSequence.current;
      form.setFieldValue('expected_source_version', undefined);
      if (selectedStaff)
        api<Row>('detail', { module: '01', name: selectedStaff, source: 'staff' })
          .then((result) => {
            if (sourceSeq === sourceLoadSequence.current && form.getFieldValue('staff') === selectedStaff) {
              form.setFieldsValue({ expected_source_version: result.native.modified });
            }
          })
          .catch((error) => {
            if (sourceSeq === sourceLoadSequence.current) setError(error.message);
          });
    }
    setDirty(true);
    live.current.dirty = true;
  };
  const route = (target: string) => navigate(target);
  if (!boot) return <Spin />;
  const unavailable = denied || !allowed;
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
        location={{ pathname: `/12/${routeMenu}` }}
        menu={{ locale: false, defaultOpenAll: false }}
        route={{ routes: navigation(boot) }}
        menuItemRender={(item) => (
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
        {unavailable ? (
          <Result
            status="403"
            title="当前岗位未获此管理功能授权"
            extra={<Button href="/desk">返回医院桌面</Button>}
          />
        ) : <PageContainer
          title={standalonePage ? stateName : screen.title}
          breadcrumbRender={() => (
            <Breadcrumb
              items={[
                { title: <HomeOutlined /> },
                { title: '系统管理' },
                {
                  title: standalonePage ? (
                    stateName
                  ) : (
                    <Button type="link" onClick={() => navigate(`12-${menu}-01`)}>
                      {stateName}
                    </Button>
                  ),
                },
                ...(standalonePage || screen.id.endsWith('-01') ? [] : [{ title: screen.title }]),
              ]}
            />
          )}
          content={
            <Space>
              <Badge color="#2785e6" />
              {standalonePage
                ? '当前岗位授权范围'
                : record?.title ||
                  native?.practitioner_name ||
                  native?.name ||
                  filters.company ||
                  '当前岗位授权范围'}
              {!standalonePage && record && <Tag>{statusNames[record.status] || record.status}</Tag>}
              {!standalonePage && record?.runtime_status && (
                <Tag color="blue">{statusNames[record.runtime_status] || record.runtime_status}</Tag>
              )}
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
          {auditOutput?.download_ready && (
            <Alert
              type="success"
              showIcon
              title="本次证据输出已生成"
              description={`仅本人当前授权可下载，有效截止 ${auditOutput.expires_at}`}
              action={
                <Button onClick={() => downloadAudit(auditOutput).catch((error) => setError(error.message))}>
                  核验并下载
                </Button>
              }
            />
          )}
          {receipt && (
            <Alert
              type={receipt.status === 'NotConfigured' ? 'warning' : 'success'}
              showIcon
              title={`${(receipt as any).original_context ? '已核对原请求' : '已保存'} · ${statusNames[receipt.status] || receipt.status}`}
              description={receipt.message}
            />
          )}
          {menu === '05' &&
            (source || chooseObject) &&
            ['12-05-04', '12-05-05', '12-05-06', '12-05-07', '12-05-08'].includes(screen.id) && (
              <Card className="admin11-source-picker" size="small">
                <Space wrap>
                  <Typography.Text>业务来源</Typography.Text>
                  <Select
                    value={source}
                    style={{ minWidth: 240 }}
                    options={[
                      { value: 'integration_logs', label: '接口技术日志' },
                      { value: 'clinical_operations', label: '诊疗业务原请求' },
                      { value: 'patient_operations', label: '患者业务原请求' },
                      { value: 'orders', label: '康复医嘱与签名' },
                      { value: 'clinical_records', label: '原临床文书' },
                      { value: 'alert_deliveries', label: '原消息投递' },
                    ]}
                    onChange={(next) => navigate(screen.id, { source: next })}
                  />
                  {native && <Button onClick={() => navigate(screen.id, { source })}>更换原对象</Button>}
                  <Typography.Text type="secondary">切换来源会重新核对对象、版本与原请求</Typography.Text>
                </Space>
              </Card>
            )}
          {screen.id === '12-02-05' && kind !== 'export_permission' && (
            <Card size="small" className="admin11-source-picker">
              <Space wrap>
                <Typography.Text>
                  当前配置岗位角色的输出矩阵。人员授权另行限定用途、对象及有效期。
                </Typography.Text>
                <Button onClick={() => navigate(screen.id, { workflow: 'output-permission' })}>
                  申请人员打印 / 导出授权
                </Button>
              </Space>
            </Card>
          )}
          {optimizationRulesPage ? (
            <OptimizationRules />
          ) : rosterDetailPage ? (
            <RosterDetails today={boot.date || dayjs().format('YYYY-MM-DD')} canGenerate={!!boot.capabilities.roster_plan_management} />
          ) : rosterPlanPage ? (
            <RosterPlans today={boot.date || dayjs().format('YYYY-MM-DD')} />
          ) : medicalTemplatePage ? (
            <MedicalTemplates refresh={refresh} />
          ) : staffProjectPage ? (
            <StaffProjectScope refresh={refresh} />
          ) : dictionaryPage ? (
            <AcupointDictionary refresh={refresh} />
          ) : templatesPage ? (
            <ClinicalTemplates key={query.get('therapy_type') || ''} initialProject={query.get('therapy_type') || undefined} refresh={refresh} />
          ) : projectCatalog ? (
            <ProjectManagement
              key={projectCatalog}
              catalog={projectCatalog}
              refresh={refresh}
              canViewChargeMapping={!!boot?.capabilities.billing_modules?.includes('03')}
              canViewClinicalTemplates={!!boot?.capabilities.clinical_template_management}
            />
          ) : teamsPage ? (
            <TeamManagement
              key={initialCompany || ''}
              initialCompany={initialCompany}
              refresh={refresh}
              canOpenOrganization={boot.capabilities.modules.includes('01')}
            />
          ) : screen.layout === 'list' || chooseObject ? (
            <>
              {!staffDirectory && !roleMaintenance && (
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
                        <AdminLookupControl
                          id="admin-list-company"
                          field={{ key: 'company', label: '院区 / 机构', type: 'select' }}
                          module={menu}
                          options={options}
                          disabled={loading || writing}
                          value={filters.company}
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
                    {menu === '06' && (
                      <>
                        <Col flex="220px">
                          <Form.Item label="实际操作者">
                            <Select
                              allowClear
                              showSearch
                              optionFilterProp="label"
                              options={options.users || []}
                              value={filters.actor}
                              onChange={(actor) => {
                                setFilters((f) => ({ ...f, actor }));
                                setPage(1);
                              }}
                            />
                          </Form.Item>
                        </Col>
                        <Col flex="390px">
                          <Form.Item label="事件发生时间">
                            <DatePicker.RangePicker
                              showTime
                              value={
                                filters.starts_on && filters.ends_on
                                  ? [dayjs(filters.starts_on), dayjs(filters.ends_on)]
                                  : null
                              }
                              onChange={(range) => {
                                setFilters((f) => ({
                                  ...f,
                                  starts_on: range?.[0]?.format('YYYY-MM-DD HH:mm:ss'),
                                  ends_on: range?.[1]?.format('YYYY-MM-DD HH:mm:ss'),
                                }));
                                setPage(1);
                              }}
                            />
                          </Form.Item>
                        </Col>
                      </>
                    )}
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
              )}
              <div className={screen.tree ? 'admin11-tree-layout' : ''}>
                {screen.tree && (
                  <Card title={screen.tree === 'organization' ? '科室' : '字典分类'} className="admin11-tree">
                    {screen.tree === 'organization' ? (
                      <DepartmentTree
                        selected={filters.department}
                        onSelect={(department) => {
                          setFilters((current) => ({ ...current, department }));
                          setPage(1);
                        }}
                      />
                    ) : (
                      <Tree
                        blockNode
                        defaultExpandAll
                        treeData={[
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
                        ]}
                        onSelect={(keys) => {
                          const key = String(keys[0] || '');
                          const q = new URLSearchParams(location.search);
                          q.set('source', key === 'all' ? 'therapy_types' : key);
                          history.replace({ pathname: location.pathname, search: `?${q}` });
                        }}
                      />
                    )}
                  </Card>
                )}
                <Card
                  title={
                    staffDirectory || roleMaintenance
                      ? undefined
                      : chooseObject
                        ? '选择本次办理对象'
                        : view.main.title
                  }
                  className="admin11-list"
                >
                  {screen.listTabs && (
                    <Tabs
                      activeKey={roleMaintenance ? 'maintenance' : listTab?.key}
                      items={[
                        ...(showRoleTab ? [{ key: 'maintenance', label: '角色维护' }] : []),
                        ...screen.listTabs.map((t) => ({ key: t.key, label: t.title })),
                      ]}
                      onChange={(key) => {
                        const q = new URLSearchParams(location.search);
                        q.set('list', key);
                        q.delete('source');
                        q.delete('native');
                        q.delete('record');
                        setSelected(undefined);
                        setPage(1);
                        history.replace({ pathname: location.pathname, search: `?${q}` });
                      }}
                    />
                  )}
                  {!roleMaintenance && currentContext.notice && (
                    <Alert type="info" title={currentContext.notice} />
                  )}
                  {roleMaintenance ? (
                    <RoleManagement refresh={refresh} />
                  ) : staffDirectory ? (
                    <StaffDirectoryTable
                      rows={currentContext.listing?.rows || []}
                      columns={view.main.columns || []}
                      loading={loading}
                      page={page}
                      total={currentContext.listing?.total || 0}
                      company={filters.company}
                      lookupOptions={options}
                      selected={selected}
                      onPageChange={setPage}
                      onQuery={(params) => {
                        setFilters((current) => ({
                          ...current,
                          search: params.search?.trim(),
                          company: params.company,
                          department: params.company === current.company ? current.department : undefined,
                          status: params.account_status,
                        }));
                        setPage(1);
                      }}
                      onReset={() => {
                        setFilters({});
                        setPage(1);
                      }}
                      onReload={() => setRefresh((value) => value + 1)}
                      onSelect={(row) => selectRow(row, 'rows')}
                      onOpen={openRow}
                    />
                  ) : (
                    <AdminPanelView
                      panel={{
                        ...view.main,
                        title: '',
                        type: 'table',
                        dataset: 'rows',
                        columns: currentContext.listing?.columns || view.main.columns,
                        fields: undefined,
                      }}
                      data={{}}
                      datasets={currentContext.datasets || {}}
                      form={form}
                      disabled
                      options={options}
                      kind={kind}
                      module={menu}
                      record={record}
                      loading={loading}
                      onSelectRow={selectRow}
                    />
                  )}
                  {!staffDirectory && !roleMaintenance && (
                    <div className="admin11-list-controls">
                      <span>
                        {currentContext.listing?.total || 0} 条 · 第 {page} 页
                      </span>
                      <Space>
                        <Button disabled={page <= 1 || loading} onClick={() => setPage((p) => p - 1)}>
                          上一页
                        </Button>
                        <Button
                          disabled={page * 20 >= (currentContext.listing?.total || 0) || loading}
                          onClick={() => setPage((p) => p + 1)}
                        >
                          下一页
                        </Button>
                        <Button
                          type="primary"
                          disabled={!selected || loading}
                          onClick={() => selected && openRow(selected)}
                        >
                          打开所选记录
                        </Button>
                      </Space>
                    </div>
                  )}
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
                  {editing &&
                    !review &&
                    isManagedKind(kind) &&
                    (!visibleFields.includes('company') || !visibleFields.includes('department')) && (
                      <Card size="small" className="admin11-scope-card">
                        <GridRow gutter={16}>
                          {!visibleFields.includes('company') && (
                            <Col xs={24} md={12}>
                              <Form.Item
                                name="company"
                                label="办理院区 / 机构"
                                rules={[{ required: true, message: '请选择本次办理机构' }]}
                              >
                                <AdminLookupControl
                                  field={{ key: 'company', label: '办理院区 / 机构', type: 'select' }}
                                  module={menu}
                                  options={options}
                                  record={record}
                                  disabled={loading || writing}
                                />
                              </Form.Item>
                            </Col>
                          )}
                          {!visibleFields.includes('department') && (
                            <Col xs={24} md={12}>
                              <Form.Item name="department" label="办理科室">
                                <Select
                                  allowClear
                                  showSearch
                                  optionFilterProp="label"
                                  options={options.departments || []}
                                  placeholder="按本次业务选择科室"
                                />
                              </Form.Item>
                            </Col>
                          )}
                        </GridRow>
                      </Card>
                    )}
                  <div className={view.side ? 'admin11-panels' : 'admin11-panels single'}>
                    <AdminPanelView
                      panel={view.main}
                      data={panelData}
                      datasets={currentContext.datasets || {}}
                      form={form}
                      disabled={!editing || loading}
                      options={options}
                      kind={kind}
                      module={menu}
                      record={record}
                      reviewChoices={
                        review
                          ? screen.reviewChoices || [
                              { value: 'approve', label: '同意当前申请' },
                              { value: 'return', label: '退回补充' },
                            ]
                          : undefined
                      }
                      onSelectRow={selectRow}
                      onUpload={upload}
                      onDownload={download}
                    />
                    {view.side && (
                      <AdminPanelView
                        panel={view.side}
                        data={panelData}
                        datasets={currentContext.datasets || {}}
                        form={form}
                        disabled={!editing || loading}
                        options={options}
                        kind={kind}
                        module={menu}
                        record={record}
                        reviewChoices={
                          review
                            ? screen.reviewChoices || [
                                { value: 'approve', label: '同意当前申请' },
                                { value: 'return', label: '退回补充' },
                              ]
                            : undefined
                        }
                        onSelectRow={selectRow}
                        onUpload={upload}
                        onDownload={download}
                      />
                    )}
                  </div>
                  {review && !screen.reviewChoices && (
                    <Card className="admin11-review-card" title="本次审核">
                      <AdminPanelView
                        panel={{
                          title: '',
                          type: 'form',
                          fields: [
                            { key: 'review_decision', label: '审核结论', type: 'select', required: true },
                            {
                              key: 'review_comment',
                              label: '本次审核意见',
                              type: 'textarea',
                              required: true,
                            },
                          ],
                        }}
                        data={panelData}
                        datasets={{}}
                        form={form}
                        disabled={!editing}
                        options={options}
                        kind={kind}
                        module={menu}
                        record={record}
                        reviewChoices={[
                          { value: 'approve', label: '同意当前申请' },
                          { value: 'return', label: '退回补充' },
                        ]}
                      />
                      <Space>
                        <Button
                          type="primary"
                          disabled={actionDisabled({ label: '同意当前申请', action: 'approve' })}
                          onClick={() => act({ label: '同意当前申请', action: 'approve' })}
                        >
                          同意当前申请
                        </Button>
                        <Button
                          disabled={actionDisabled({ label: '退回补充', action: 'return' })}
                          onClick={() => act({ label: '退回补充', action: 'return' })}
                        >
                          退回补充
                        </Button>
                      </Space>
                    </Card>
                  )}
                </Form>
              </Spin>
              {record && (
                <Collapse
                  className="admin11-evidence"
                  items={[
                    {
                      key: 'evidence',
                      label: '当前版本证据材料',
                      children: (
                        <AdminPanelView
                          panel={{ title: '证据材料', type: 'evidence', dataset: 'evidence' }}
                          data={panelData}
                          datasets={currentContext.datasets || {}}
                          form={form}
                          disabled={
                            writing ||
                            loading ||
                            (menu === '02' && !boot.capabilities.create_kinds.includes(kind)) ||
                            !['Draft', 'Returned', 'In Progress', 'Pending Verification'].includes(
                              record.status,
                            )
                          }
                          options={options}
                          kind={kind}
                          module={menu}
                          record={record}
                          onUpload={upload}
                          onDownload={download}
                        />
                      ),
                    },
                  ]}
                />
              )}
              {kind === 'role_profile' && (
                <Card size="small" className="admin11-scope-card">
                  <Space wrap>
                    <Typography.Text type="secondary">
                      数据范围沿用已生效原生权限，业务说明不自动施加患者或字段限制。
                    </Typography.Text>
                    <Button onClick={() => navigate('12-02-06')}>申请临时范围</Button>
                    <Button onClick={() => navigate('12-02-07')}>申请代班范围</Button>
                    {editing &&
                      [
                        'team',
                        'cross_department',
                        'grant_scope',
                        'sensitive_fields',
                        'field_scope',
                        'output_scope',
                        'print_scope',
                      ].some((key) => draftValues[key]?.length) && (
                        <Button
                          onClick={() => {
                            form.setFieldsValue({
                              team: '',
                              cross_department: '',
                              grant_scope: [],
                              sensitive_fields: '',
                              field_scope: [],
                              output_scope: '',
                              print_scope: '',
                              scope_mode: 'existing_native',
                            });
                            setDirty(true);
                            live.current.dirty = true;
                          }}
                        >
                          清除草稿中未生效的自定义范围
                        </Button>
                      )}
                  </Space>
                </Card>
              )}
              {record?.activation_blocker && (
                <Alert type="warning" showIcon title={record.activation_blocker} />
              )}
              {record && (
                <div className="admin11-record-tools">
                  <Space wrap>
                    <Tag>版本 {record.revision}</Tag>
                    <Typography.Text type="secondary">{record.name}</Typography.Text>
                    {editing && !review && (
                      <Button disabled={writing || !!pending} onClick={() => save()}>
                        保存本阶段草稿
                      </Button>
                    )}
                    {record.can_edit &&
                      record.kind === 'dictionary' &&
                      record.data?.target_name &&
                      ['Rehab Resource', 'Therapy Type', 'Healthcare Service Unit'].includes(
                        record.data.target_doctype,
                      ) && (
                        <Button
                          disabled={writing || !!pending}
                          onClick={() => act({ label: '重新核对预约影响', action: 'resource_impact' })}
                        >
                          重新核对预约影响
                        </Button>
                      )}
                    {capabilities.submit && !screen.actions.some((a) => a.action === 'submit') && (
                      <Button onClick={() => act({ label: '提交审核', action: 'submit' })}>提交审核</Button>
                    )}
                    {capabilities.activate &&
                      kind !== 'remote_session' &&
                      !screen.actions.some((a) => a.action === 'activate') && (
                        <Button onClick={() => act({ label: '核对并执行生效', action: 'activate' })}>
                          核对并执行生效
                        </Button>
                      )}
                    {capabilities.start &&
                      ['inspection', 'incident', 'security_check', 'security_issue', 'handover'].includes(
                        kind,
                      ) &&
                      !screen.actions.some((a) => a.action === 'start') && (
                        <Button onClick={() => act({ label: '本人接收并开始处理', action: 'start' })}>
                          本人接收并开始处理
                        </Button>
                      )}
                    {record.kind === 'dictionary' &&
                      record.data?.target_doctype === 'Rehab Acupoint' &&
                      record.status === 'Pending Verification' && (
                        <>
                          <Button
                            disabled={writing || !!pending}
                            onClick={() => act({ label: '核对穴位专业来源', action: 'acupoint_preview' })}
                          >
                            核对穴位专业来源
                          </Button>
                          <Button
                            disabled={writing || !!pending || !record.result?.acupoint_review?.digest}
                            onClick={() => act({ label: '确认专业来源并启用', action: 'acupoint_approve' })}
                          >
                            确认专业来源并启用
                          </Button>
                        </>
                      )}
                    <Button onClick={() => setRefresh((value) => value + 1)} disabled={dirty}>
                      重新核对来源
                    </Button>
                  </Space>
                </div>
              )}
            </>
          )}
          {!standalonePage && !roleMaintenance && (
            <div className="admin11-footer" style={{ left: collapsed ? 80 : 216 }}>
              <Typography.Text type="secondary">
                {record
                  ? `当前版本 ${record.revision}`
                  : native
                    ? `当前来源 ${native.name}`
                    : '请选择当前业务对象'}
                {dirty ? ' · 有未保存内容' : ''}
              </Typography.Text>
              <Space wrap>
                {screen.actions.map((action) => (
                  <Button
                    key={`${action.action}-${action.label}`}
                    type={action.primary ? 'primary' : 'default'}
                    danger={action.danger}
                    title={
                      record?.kind === 'remote_session' &&
                      action.action === 'navigate' &&
                      action.to === '12-06-02' &&
                      !canReadAudit
                        ? '此入口需要获准的安全审计岗位权限'
                        : undefined
                    }
                    disabled={actionDisabled(action)}
                    loading={writing}
                    onClick={() => act(action).catch((e) => setError(e.message || '请核对必填内容。'))}
                  >
                    {action.label}
                  </Button>
                ))}
              </Space>
            </div>
          )}
        </PageContainer>}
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

export default function AdminWorkspace() {
  return (
    <App component={false}>
      <AdminWorkspaceContent />
    </App>
  );
}
