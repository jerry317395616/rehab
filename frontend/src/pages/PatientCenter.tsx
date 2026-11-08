import { AppstoreOutlined, ArrowLeftOutlined, MenuOutlined, SearchOutlined } from '@ant-design/icons';
import { PageContainer, ProLayout } from '@ant-design/pro-components';
import { history, useLocation, useModel, useParams } from '@umijs/max';
import {
  Alert,
  Button as AntButton,
  App,
  Avatar,
  Badge,
  Drawer,
  Input,
  Modal,
  Result,
  Skeleton,
  Space,
  Tag,
  Typography,
} from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';
import { BillingModule } from '../billing';
import { ClinicalModule } from '../clinical';
import {
  billingMenus,
  clinicalMenus,
  documentMenus,
  equipmentMenus,
  navigation,
  navigationHref,
  operationsMenus,
  patientMenus,
  treatmentMenus,
  workbenchMenus,
} from '../components/navigation';
import { DocumentModule } from '../documents';
import { OperationsModule } from '../operations';
import { OperationsHeading } from '../operations/shared';
import { Courses } from '../patient/Courses';
import { PatientNotifications } from '../patient/Notifications';
import { Panorama } from '../patient/Panorama';
import { PatientList } from '../patient/PatientList';
import { Referrals } from '../patient/Referrals';
import { Screening } from '../patient/Screening';
import { SafeButton as Button, Clinical, useCommands } from '../patient/shared';
import { api } from '../services/api';
import type { Bootstrap, Row } from '../services/types';
import { TreatmentModule } from '../treatment';
import { Workbench } from '../workbench';
import './admin.css';
import '../patient/patient.css';

export function HospitalWorkspace({
  section = '02',
}: {
  section?: '01' | '02' | '03' | '04' | '07' | '08' | '09' | '10';
} = {}) {
  const { menu = '01' } = useParams<{ menu: string }>();
  const location = useLocation();
  const {
    initialState,
    setInitialState,
    loading: bootLoading,
    error: bootError,
  } = useModel('@@initialState');
  const boot = initialState as Bootstrap;
  const { modal, message } = App.useApp();
  const [dirty, setDirtyState] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [mobile, setMobile] = useState(false);
  const [denied, setDenied] = useState(false);
  const [globalSearch, setGlobalSearch] = useState('');
  const [documentScope, setDocumentScope] = useState<{ key: string; options?: Row }>();
  const updateDocumentScope = useCallback((key: string, options?: Row) => {
    setDocumentScope({ key, options });
  }, []);
  const documentCenterReference = section === '07' && menu === '01';
  const saver = useRef<(() => Promise<void>) | undefined>(undefined);
  const operations = section === '09' || section === '10';
  const workbench = section === '01';
  const compact = operations || workbench;
  const [operationsHeading, setOperationsHeading] = useState('');
  const commands = useCommands(
    section === '08'
      ? 'billing_v11_api'
      : section === '07'
        ? 'document_v10_api'
        : section === '04'
          ? 'treatment_v9_api'
          : section === '03'
            ? 'clinical_v8_api'
            : 'patient_v7_api',
    section === '08'
      ? 'rehab-v11-pending-request'
      : section === '07'
        ? 'rehab-v10-pending-request'
        : section === '04'
          ? 'rehab-v9-pending-request'
          : section === '03'
            ? 'rehab-v8-pending-request'
            : 'rehab-v7-pending-request',
    boot?.user || '',
  );
  const requestState = useRef({ dirty, busy: commands.writing, pending: commands.pending });
  requestState.current = { dirty, busy: commands.writing, pending: commands.pending };
  const setDirty = useCallback((value: boolean) => {
    requestState.current.dirty = value;
    setDirtyState(value);
  }, []);
  const allowed =
    (workbench
      ? boot?.capabilities.workbench_modules
      : section === '09'
        ? boot?.capabilities.operations_modules
        : section === '10'
          ? boot?.capabilities.equipment_modules
          : section === '08'
            ? boot?.capabilities.billing_modules
            : section === '07'
              ? boot?.capabilities.document_modules
              : section === '04'
                ? boot?.capabilities.treatment_modules
                : section === '03'
                  ? boot?.capabilities.clinical_modules
                  : boot?.capabilities.patient_modules) || [];
  const title = (
    workbench
      ? workbenchMenus
      : section === '09'
        ? operationsMenus
        : section === '10'
          ? equipmentMenus
          : section === '08'
            ? billingMenus
            : section === '07'
              ? documentMenus
              : section === '04'
                ? treatmentMenus
                : section === '03'
                  ? clinicalMenus
                  : patientMenus
  ).find((m) => m.code === menu)?.name;
  const sectionName = workbench
    ? '工作台'
    : section === '09'
      ? '科室运营'
      : section === '10'
        ? '设备管理'
        : section === '08'
          ? '费用与医保'
          : section === '07'
            ? '文书与质控'
            : section === '04'
              ? '治疗管理'
              : section === '03'
                ? '诊疗与评估'
                : '患者中心';
  const registerDraft = useCallback((value?: () => Promise<void>) => {
    saver.current = value;
  }, []);
  const go = (url: string, state?: Row) => {
    const perform = () => {
      setDirty(false);
      requestState.current.dirty = false;
      saver.current = undefined;
      setMobile(false);
      if (url.startsWith('/desk')) window.location.assign(url);
      else history.push(url, state);
    };
    const currentRequest = commands.getState();
    if (currentRequest.busy || currentRequest.pending) {
      message.warning('请先核对当前请求的处理回执。');
      return;
    }
    if (!requestState.current.dirty) {
      perform();
      return;
    }
    modal.confirm({
      title: '当前有未保存内容',
      content: '可以保存草稿后切换，或放弃当前输入。',
      cancelText: '继续填写',
      footer: (_, { CancelBtn }) => (
        <Space>
          <CancelBtn />
          {saver.current && (
            <Button
              onClick={async () => {
                try {
                  await saver.current?.();
                } catch {
                  return;
                }
                const afterSave = commands.getState();
                if (requestState.current.dirty || afterSave.busy || afterSave.pending) return;
                Modal.destroyAll();
                perform();
              }}
            >
              保存草稿并切换
            </Button>
          )}
          <Button
            danger
            onClick={() => {
              Modal.destroyAll();
              perform();
            }}
          >
            放弃修改并切换
          </Button>
        </Space>
      ),
    });
  };
  useEffect(() => {
    const unload = (e: BeforeUnloadEvent) => {
      if (requestState.current.dirty || requestState.current.busy || requestState.current.pending) {
        e.preventDefault();
        e.returnValue = '';
      }
    };
    const authority = () => {
      setDenied(true);
      setDirty(false);
      saver.current = undefined;
    };
    window.addEventListener('beforeunload', unload);
    window.addEventListener('rehab-authority-changed', authority);
    return () => {
      window.removeEventListener('beforeunload', unload);
      window.removeEventListener('rehab-authority-changed', authority);
    };
  }, [setDirty]);
  useEffect(() => {
    if (!boot || denied || allowed.includes(menu) || workbench) return;
    if (allowed.length) history.replace(`/${section}/${allowed[0]}`);
    else if (boot.capabilities.modules.length) history.replace(`/12/${boot.capabilities.modules[0]}`);
  }, [menu, allowed, denied, boot, section, workbench]);
  useEffect(() => {
    if (!workbench) return;
    const refresh = (event: Event) => {
      const next = (event as CustomEvent<Bootstrap>).detail;
      if (
        !next?.capabilities ||
        next.user !== boot?.user ||
        !next.capabilities.workbench_modules?.includes(menu)
      ) {
        setDenied(true);
        setDirty(false);
        saver.current = undefined;
      }
      if (next?.capabilities) void setInitialState(next);
    };
    window.addEventListener('rehab-workbench-authority', refresh);
    return () => window.removeEventListener('rehab-workbench-authority', refresh);
  }, [boot?.user, menu, setDirty, setInitialState, workbench]);
  useEffect(() => {
    if (!dirty && !commands.writing && !commands.pending) return;
    const unblock = history.block(({ retry }) => {
      const state = { ...requestState.current, ...commands.getState() };
      if (!state.dirty && !state.busy && !state.pending) {
        unblock();
        retry();
        return;
      }
      if (state.busy || state.pending) {
        message.warning('请先核对正在办理业务的原始回执。');
        return;
      }
      const proceed = () => {
        setDirty(false);
        requestState.current.dirty = false;
        unblock();
        retry();
      };
      modal.confirm({
        title: '离开前处理未保存内容',
        content: '可以继续填写，或保存草稿后离开。',
        cancelText: '继续填写',
        footer: (_, { CancelBtn }) => (
          <Space>
            <CancelBtn />
            {saver.current && (
              <Button
                onClick={async () => {
                  try {
                    await saver.current?.();
                  } catch {
                    return;
                  }
                  const afterSave = commands.getState();
                  if (requestState.current.dirty || afterSave.busy || afterSave.pending) return;
                  Modal.destroyAll();
                  proceed();
                }}
              >
                保存草稿并离开
              </Button>
            )}
            <Button
              danger
              onClick={() => {
                Modal.destroyAll();
                proceed();
              }}
            >
              放弃修改并离开
            </Button>
          </Space>
        ),
      });
    });
    return unblock;
  }, [dirty, commands.writing, commands.pending, commands.getState, message, modal, setDirty]);
  if (!boot)
    return bootError && !bootLoading ? (
      <Result
        status="error"
        title="无法读取工作区授权"
        extra={<Button onClick={() => window.location.reload()}>重新加载</Button>}
      />
    ) : (
      <div style={{ padding: 24 }}>
        <Skeleton active paragraph={{ rows: 5 }} />
      </div>
    );
  const unavailable = denied ? (
    <Result
      status="403"
      title="当前患者或岗位授权已变化"
      subTitle="已停止显示原患者资料，请按当前授权重新查询。"
      extra={
        <Button
          onClick={async () => {
            const current = await api<Bootstrap>('workbench_v15_api.bootstrap');
            await setInitialState(current);
            setDenied(false);
          }}
        >
          重新核对授权
        </Button>
      }
    />
  ) : !title || !allowed.includes(menu) ? (
    <Result
      status={title ? '403' : '404'}
      title={title ? `当前岗位未获${sectionName}授权` : '功能不存在'}
      extra={<Button href="/rehab">返回康复系统</Button>}
    />
  ) : null;
  const routes = navigation(boot);
  const q = new URLSearchParams(location.search);
  const patient = q.get('p') || '';
  const encounter = q.get('enc') || 'current';
  const episode = q.get('ep') || '';
  const selected = { patient, encounter, episode };
  const scopeOptions =
    documentScope?.key === `${patient}:${encounter}:${episode}` ? documentScope.options : undefined;
  const contextScope = scopeOptions?.context;
  const organization = contextScope
    ? [contextScope.company, contextScope.department].filter(Boolean).join(' / ')
    : [
        scopeOptions?.companies?.map((row: Row) => row.name).join('、'),
        scopeOptions?.departments?.map((row: Row) => row.department || row.name).join('、'),
      ]
        .filter(Boolean)
        .join(' / ');
  const navigateMenu = (path: string) => {
    const context = new URLSearchParams();
    if (
      patient &&
      (path.startsWith('/03/') ||
        path.startsWith('/04/') ||
        path.startsWith('/07/') ||
        ['/02/02', '/02/03'].includes(path))
    ) {
      context.set('p', patient);
      context.set('enc', encounter);
      if (episode) context.set('ep', episode);
    }
    go(path + (context.size ? `?${context}` : ''));
  };
  if (section === '08')
    return (
      <Clinical.Provider
        value={{
          recover: commands.recover,
          go,
          dirty,
          setDirty,
          registerDraft,
          pending: commands.pending,
          writing: commands.writing,
          perform: commands.perform,
        }}
      >
        <ProLayout
          title="康复诊疗平台"
          logo={<AppstoreOutlined />}
          layout="mix"
          fixedHeader
          fixSiderbar
          collapsed={collapsed}
          onCollapse={setCollapsed}
          location={{ pathname: `/${section}/${menu}` }}
          menu={{ locale: false, defaultOpenAll: false }}
          route={{ routes }}
          onMenuHeaderClick={() => go('/desk')}
          avatarProps={{ title: boot.full_name || boot.user }}
          actionsRender={() => [
            <Input.Search
              key="patient-search"
              aria-label="全局患者检索"
              placeholder="患者号 / 住院号 / 姓名"
              style={{ width: 240 }}
              value={globalSearch}
              onChange={(event) => setGlobalSearch(event.target.value)}
              onSearch={(value) => {
                go('/02/01', { v7Search: value });
                setGlobalSearch('');
              }}
            />,
            <PatientNotifications key="notifications" namespace="billing_v11_notifications" />,
            <AntButton key="desk" type="text" icon={<AppstoreOutlined />} onClick={() => go('/desk')}>
              应用导航
            </AntButton>,
          ]}
          menuItemRender={(item, dom) => (
            <a
              href={navigationHref(item.path || '/08/01')}
              onClick={(event) => {
                event.preventDefault();
                navigateMenu(item.path || '/08/01');
              }}
            >
              {dom}
            </a>
          )}
        >
          {unavailable || (
            <PageContainer
              title={title}
              breadcrumb={{ items: [{ title: sectionName }, { title }] }}
              extra={
                <AntButton icon={<ArrowLeftOutlined />} onClick={() => go('/desk/rehab-home')}>
                  原康复工作台
                </AntButton>
              }
            >
              {commands.pending && (
                <Alert
                  type="warning"
                  showIcon
                  title="本次操作回执待确认"
                  description="请先查询原请求，避免重复办理。"
                  action={
                    <AntButton loading={commands.writing} onClick={commands.recover}>
                      查询原请求
                    </AntButton>
                  }
                />
              )}
              <BillingModule key={menu} menu={menu} {...selected} />
            </PageContainer>
          )}
        </ProLayout>
      </Clinical.Provider>
    );
  return (
    <Clinical.Provider
      value={{
        recover: commands.recover,
        go,
        dirty,
        setDirty,
        registerDraft,
        pending: commands.pending,
        writing: commands.writing,
        perform: commands.perform,
      }}
    >
      <div
        className={`rehab-admin rehab-clinical${section === '07' ? ' rehab-documents' : ''}${documentCenterReference ? ' rehab-document-center-reference' : ''}${compact ? ' rehab-v13' : ''}${workbench ? ' rehab-v15' : ''}`}
        data-document-sidebar={documentCenterReference ? (collapsed ? 'collapsed' : 'expanded') : undefined}
        data-v13-sidebar={compact ? (collapsed ? 'collapsed' : 'expanded') : undefined}
      >
        <header className="app-header">
          <Button
            className="mobile-menu-button"
            type="text"
            icon={<MenuOutlined />}
            aria-label="打开功能菜单"
            onClick={() => setMobile(true)}
          />
          <div className="app-brand">
            <span className="brand-cross">✚</span>
            <strong>康复诊疗平台</strong>
          </div>
          {documentCenterReference ? (
            <>
              <Button
                className="document-center-collapse"
                type="text"
                icon={<MenuOutlined />}
                aria-label={collapsed ? '展开文书菜单' : '收起文书菜单'}
                onClick={() => setCollapsed((value) => !value)}
              />
              <Typography.Text
                className="document-center-organization"
                title={`${contextScope ? '当前就诊机构与科室' : '可见机构与科室（未选择就诊）'}：${organization || '尚未加载'}`}
              >
                {organization || '机构与科室待核对'}
              </Typography.Text>
            </>
          ) : (
            <Button type="text" icon={<AppstoreOutlined />} onClick={() => go('/desk')}>
              应用导航
            </Button>
          )}
          <div className="header-spacer" />
          {!compact && !documentCenterReference && <PatientNotifications namespace="patient_v7_api" />}
          <Input.Search
            className="patient-global-search"
            prefix={<SearchOutlined />}
            aria-label="全局患者检索"
            placeholder="患者号 / 住院号 / 姓名"
            value={globalSearch}
            onChange={(e) => setGlobalSearch(e.target.value)}
            onSearch={(value) => {
              go('/02/01', { v7Search: value });
              setGlobalSearch('');
            }}
          />
          <Tag>{boot.environment}</Tag>
          {documentCenterReference && <PatientNotifications />}
          <Space>
            <Avatar size="small">{boot.full_name.slice(0, 1)}</Avatar>
            <span>{boot.full_name}</span>
          </Space>
        </header>
        <ProLayout
          title={false}
          logo={false}
          layout="side"
          headerRender={false}
          menuHeaderRender={documentCenterReference || compact ? false : undefined}
          siderWidth={documentCenterReference || compact ? 171 : 216}
          collapsed={collapsed}
          onCollapse={setCollapsed}
          breakpoint="lg"
          location={{ pathname: `/${section}/${menu}` }}
          menu={{ locale: false, defaultOpenAll: false }}
          route={{ routes }}
          collapsedButtonRender={documentCenterReference ? false : undefined}
          menuExtraRender={
            documentCenterReference
              ? () => (
                  <Button
                    type="text"
                    className="document-center-app-navigation"
                    icon={<AppstoreOutlined />}
                    title="应用导航"
                    onClick={() => go('/desk')}
                  >
                    {!collapsed && '应用导航'}
                  </Button>
                )
              : undefined
          }
          menuItemRender={(item, dom) => (
            <a
              href={navigationHref(item.path || '/02/01')}
              onClick={(e) => {
                e.preventDefault();
                navigateMenu(item.path || '/02/01');
              }}
            >
              {dom}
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
          {unavailable || (
            <PageContainer
              pageHeaderRender={documentCenterReference || workbench ? false : undefined}
              title={
                operations ? (
                  <Typography.Title level={3} className="v13-shell-title">
                    {operationsHeading || title}
                  </Typography.Title>
                ) : (
                  title
                )
              }
              breadcrumb={{ items: [{ title: sectionName }, { title }] }}
              extra={
                <Space>
                  <Typography.Text type="secondary">{boot.date}</Typography.Text>
                  <Button icon={<ArrowLeftOutlined />} onClick={() => go('/desk/rehab-home')}>
                    原康复工作台
                  </Button>
                </Space>
              }
            >
              {commands.pending && (
                <Alert
                  className="patient-request-alert"
                  type="warning"
                  showIcon
                  title="本次操作回执待确认"
                  description="请先查询原请求，避免重复办理。页面刷新不会创建新的业务请求。"
                  action={
                    <Button loading={commands.writing} onClick={commands.recover}>
                      查询原请求
                    </Button>
                  }
                />
              )}
              <div key={`${menu}:${patient}:${encounter}:${episode}`}>
                {workbench ? (
                  <Workbench menu={menu} boot={boot} />
                ) : operations ? (
                  <OperationsHeading.Provider value={setOperationsHeading}>
                    <OperationsModule section={`${section}/${menu}`} />
                  </OperationsHeading.Provider>
                ) : section === '07' ? (
                  <DocumentModule
                    menu={menu}
                    {...selected}
                    onScopeChange={documentCenterReference ? updateDocumentScope : undefined}
                  />
                ) : section === '04' ? (
                  <TreatmentModule menu={menu} {...selected} />
                ) : section === '03' ? (
                  <ClinicalModule menu={menu} {...selected} />
                ) : (
                  <>
                    {menu === '01' && <PatientList />}
                    {menu === '02' && <Panorama {...selected} />}
                    {menu === '03' && <Courses {...selected} />}
                    {menu === '04' && <Screening />}
                    {menu === '05' && <Referrals {...selected} />}
                  </>
                )}
              </div>
            </PageContainer>
          )}
        </ProLayout>
        <Drawer title="康复系统" open={mobile} onClose={() => setMobile(false)} placement="left" width={280}>
          {documentCenterReference && (
            <Button block icon={<AppstoreOutlined />} onClick={() => go('/desk')}>
              应用导航
            </Button>
          )}
          {routes.map((group) => (
            <section key={group.path}>
              <Typography.Paragraph type="secondary">{group.name}</Typography.Paragraph>
              <Space direction="vertical" style={{ width: '100%' }}>
                {group.routes.map((item) => (
                  <Button
                    block
                    icon={item.icon}
                    type={item.path === `/${section}/${menu}` ? 'primary' : 'text'}
                    key={item.path}
                    onClick={() => navigateMenu(item.path)}
                  >
                    {item.name}
                  </Button>
                ))}
              </Space>
            </section>
          ))}
        </Drawer>
      </div>
    </Clinical.Provider>
  );
}
export default function PatientCenter() {
  return (
    <App>
      <HospitalWorkspace />
    </App>
  );
}
