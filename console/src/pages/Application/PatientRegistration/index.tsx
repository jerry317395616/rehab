import { IdcardOutlined, PlusOutlined } from '@ant-design/icons';
import {
  type ActionType,
  ModalForm,
  ProDescriptions,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import {
  Alert,
  App,
  Button,
  Drawer,
  Empty,
  Grid,
  Space,
  Table,
  Tabs,
  Tag,
} from 'antd';
import { useEffect, useRef, useState } from 'react';
import { errorMessage } from '../ChargeCatalog/feedback';
import { ClinicalTitle } from '../PatientIntake/ClinicalSection';
import styles from '../PatientIntake/clinical.module.css';
import PatientVisits from '../PatientVisits';
import { columns, labels } from './fields';
import PatientEditor, { type RegistrationEditContext } from './PatientEditor';
import * as S from './service';

export default function PatientRegistration({
  onOpenWorkstation,
}: {
  onOpenWorkstation?: (key: string) => void;
} = {}) {
  const { message } = App.useApp();
  const screens = Grid.useBreakpoint();
  const table = useRef<ActionType>(undefined);
  const [opts, setOpts] = useState<S.Options>();
  const [loadError, setLoadError] = useState('');
  const [editor, setEditor] = useState<{ context?: RegistrationEditContext }>();
  const editRequest = useRef(0);
  const detailRequest = useRef(0);
  const [selected, setSelected] = useState<S.Detail>();
  const [revealed, setRevealed] = useState<Record<string, string>>();
  const [revealOpen, setRevealOpen] = useState(false);
  const [tab, setTab] = useState('basic');
  const [visitPatient, setVisitPatient] = useState<{
    name: string;
    key?: string;
  }>();

  const fail = (e: unknown) => message.error(errorMessage(e));
  const load = () => {
    setLoadError('');
    S.options()
      .then(setOpts)
      .catch((e) => setLoadError(errorMessage(e)));
  };
  useEffect(() => {
    load();
  }, []);
  async function view(name: string) {
    const current = ++detailRequest.current;
    try {
      setRevealed(undefined);
      const result = await S.detail(name);
      if (current !== detailRequest.current) return;
      setSelected(result);
      setTab('basic');
    } catch (e) {
      fail(e);
    }
  }
  function closeDetail() {
    detailRequest.current += 1;
    setSelected(undefined);
    setRevealed(undefined);
    setRevealOpen(false);
  }
  async function edit(row?: S.Patient) {
    if (!opts || (row ? !row.can_edit : !opts.can_create)) return;
    const current = ++editRequest.current;
    try {
      const context = row ? await S.editContext(row.name) : undefined;
      if (current === editRequest.current) setEditor({ context });
    } catch (e) {
      if (current === editRequest.current) fail(e);
    }
  }
  const read = (key: string) => opts?.read_fields.includes(key);
  const description = (keys: string[], row: S.Patient) => (
    <ProDescriptions
      column={screens.md ? 2 : 1}
      dataSource={{
        ...row,
        ...revealed,
        sex: opts?.genders.find((g) => g.value === row.sex)?.label || row.sex,
      }}
      columns={keys.filter(read).map((k) => ({
        title: labels[k],
        dataIndex: k,
        render: (_, r) => String(r[k] ?? '') || '—',
      }))}
    />
  );
  if (loadError)
    return (
      <Alert
        type="error"
        title={loadError}
        action={<Button onClick={load}>重试</Button>}
      />
    );
  return (
    <>
      <ProTable<S.Patient>
        actionRef={table}
        rowKey="name"
        loading={!opts ? true : undefined}
        headerTitle={
          <ClinicalTitle icon={<IdcardOutlined />}>患者档案</ClinicalTitle>
        }
        size="middle"
        search={{
          labelWidth: 'auto',
          span: { xs: 24, sm: 12, md: 8, lg: 8, xl: 8, xxl: 8 },
        }}
        scroll={{ x: 840 }}
        pagination={{ defaultPageSize: 20, showSizeChanger: true }}
        toolBarRender={() =>
          opts?.can_create
            ? [
                <Button
                  key="new"
                  icon={<PlusOutlined aria-hidden="true" />}
                  type="primary"
                  onClick={() => edit()}
                >
                  新增患者
                </Button>,
              ]
            : []
        }
        request={async (p) => {
          try {
            return await S.patients({
              keyword: p.keyword,
              status: p.status,
              current: p.current,
              page_size: p.pageSize,
            });
          } catch (e) {
            fail(e);
            return { data: [], total: 0, success: false };
          }
        }}
        columns={[
          {
            title: '查找患者',
            fieldProps: {
              placeholder: '姓名、编号、证件或完整电话',
              allowClear: true,
            },
            dataIndex: 'keyword',
            hideInTable: true,
          },
          {
            title: '患者姓名',
            dataIndex: 'patient_name',
            search: false,
            width: 195,
            render: (_, row) => (
              <span className={styles.rowIdentity}>
                <strong>{row.patient_name}</strong>
                <small>{row.name}</small>
              </span>
            ),
          },
          {
            title: '性别',
            dataIndex: 'sex',
            search: false,
            hideInTable: !read('sex'),
            width: 90,
            renderText: (v) =>
              opts?.genders.find((g) => g.value === v)?.label || v,
          },
          {
            title: '年龄',
            dataIndex: 'age',
            search: false,
            hideInTable: !read('dob'),
            width: 90,
            render: (_, r) => (r.age == null ? '—' : `${r.age} 岁`),
          },
          {
            title: '手机号',
            dataIndex: 'mobile',
            search: false,
            hideInTable: !read('mobile'),
            width: 130,
          },
          {
            title: '身份信息',
            dataIndex: 'identity_state',
            search: false,
            hideInTable: !read('uid'),
            width: 150,
          },
          {
            title: '档案状态',
            dataIndex: 'status',
            valueType: 'select',
            valueEnum: {
              Active: { text: '在用', status: 'Success' },
              Disabled: { text: '停用／待办理', status: 'Default' },
            },
            width: 130,
          },
          {
            title: '操作',
            valueType: 'option',
            width: 130,
            fixed: screens.md ? 'right' : undefined,
            render: (_, r) => [
              <Button key="view" type="link" onClick={() => view(r.name)}>
                查看
              </Button>,
              r.can_edit && (
                <Button key="edit" type="link" onClick={() => edit(r)}>
                  修改
                </Button>
              ),
            ],
          },
        ]}
      />
      {editor && opts && (
        <PatientEditor
          options={opts}
          context={editor.context}
          onClose={() => setEditor(undefined)}
          onViewPatient={view}
          onSaved={(patient) => {
            setEditor(undefined);
            table.current?.reload();
            void view(patient.value);
          }}
        />
      )}
      <Drawer
        title={
          <ClinicalTitle icon={<IdcardOutlined />}>患者档案详情</ClinicalTitle>
        }
        open={!!selected}
        size={screens.md ? 860 : '100%'}
        onClose={closeDetail}
        extra={<Button onClick={closeDetail}>关闭</Button>}
        destroyOnHidden
      >
        {selected && (
          <>
            <Space wrap>
              <strong>{selected.row.patient_name}</strong>
              <Tag>{selected.row.name}</Tag>
              {selected.row.can_reveal && (
                <Button onClick={() => setRevealOpen(true)}>
                  查看敏感资料
                </Button>
              )}
            </Space>
            <Tabs
              activeKey={tab}
              onChange={setTab}
              items={[
                {
                  key: 'basic',
                  label: '基本资料',
                  children: (
                    <>
                      {description(
                        [
                          'first_name',
                          'middle_name',
                          'last_name',
                          'sex',
                          'dob',
                          'rehab_id_type',
                          'rehab_id_country',
                          'uid',
                          'rehab_registration_source',
                          'rehab_registration_note',
                        ],
                        selected.row,
                      )}
                      <Alert
                        type="info"
                        title="证件登记不等同于身份已核验。档案启停状态沿用原生患者管理规则。"
                      />
                    </>
                  ),
                },
                {
                  key: 'contact',
                  label: '联系方式',
                  children: description(
                    [
                      'mobile',
                      'phone',
                      'email',
                      'rehab_contact_name',
                      'rehab_contact_relation',
                      'rehab_contact_phone',
                      'rehab_registration_address',
                    ],
                    selected.row,
                  ),
                },
                {
                  key: 'visits',
                  label: '就诊来源',
                  children: (
                    <>
                      <Alert type="info" title={selected.notice} />
                      {opts?.can_read_visits && (
                        <Button
                          onClick={() =>
                            setVisitPatient({ name: selected.row.name })
                          }
                        >
                          管理本患者就诊
                        </Button>
                      )}
                      <Table
                        size="small"
                        rowKey={(r) => `${r.kind}:${r.name}`}
                        scroll={{ x: 650 }}
                        dataSource={selected.visits}
                        columns={[
                          {
                            title: '类型',
                            dataIndex: 'kind',
                            render: (v) =>
                              v === 'Patient Encounter' ? '门诊' : '住院',
                          },
                          { title: '记录编号', dataIndex: 'name' },
                          { title: '机构', dataIndex: 'company' },
                          { title: '科室', dataIndex: 'department' },
                          { title: '日期', dataIndex: 'date' },
                          {
                            title: '操作',
                            render: (_, r) => (
                              <Button
                                type="link"
                                onClick={() =>
                                  setVisitPatient({
                                    name: selected.row.name,
                                    key:
                                      (r.kind === 'Patient Encounter'
                                        ? 'pe:'
                                        : 'ip:') + r.name,
                                  })
                                }
                              >
                                查看就诊
                              </Button>
                            ),
                          },
                        ]}
                        locale={{
                          emptyText: (
                            <Empty description="暂无可读取的就诊来源" />
                          ),
                        }}
                      />
                    </>
                  ),
                },
                {
                  key: 'history',
                  label: '操作记录',
                  children: (
                    <Table
                      size="small"
                      rowKey="name"
                      scroll={{ x: 650 }}
                      dataSource={selected.history}
                      columns={[
                        { title: '操作', dataIndex: 'action' },
                        { title: '操作人', dataIndex: 'actor' },
                        { title: '时间', dataIndex: 'creation' },
                        { title: '原因', dataIndex: 'reason' },
                      ]}
                      expandable={{
                        expandedRowRender: (r) => (
                          <Table
                            size="small"
                            rowKey="field"
                            columns={columns}
                            dataSource={r.changes}
                            pagination={false}
                          />
                        ),
                      }}
                    />
                  ),
                },
              ]}
            />
          </>
        )}
      </Drawer>
      <ModalForm
        scrollToFirstError={{ focus: true }}
        title="查看敏感资料"
        open={revealOpen}
        onOpenChange={setRevealOpen}
        modalProps={{ destroyOnHidden: true }}
        onFinish={async (v) => {
          try {
            if (!selected) return false;
            const current = detailRequest.current;
            const result = await S.reveal(selected.row.name, v.reason);
            if (current !== detailRequest.current) return false;
            setRevealed(result);
            setRevealOpen(false);
            return true;
          } catch (e) {
            fail(e);
            return false;
          }
        }}
      >
        <Alert
          type="info"
          title={`查看患者敏感资料 · ${selected?.row.patient_name || selected?.row.name || ''}`}
          description="本次查看将记录操作人、时间和理由。关闭患者详情后恢复脱敏。"
        />
        <ProFormTextArea
          name="reason"
          label="查看理由"
          rules={[{ required: true, whitespace: true }]}
          fieldProps={{ maxLength: 1000 }}
        />
      </ModalForm>
      <Drawer
        title="本患者就诊"
        size={screens.md ? 1200 : '100%'}
        open={!!visitPatient}
        onClose={() => setVisitPatient(undefined)}
        destroyOnHidden
      >
        {visitPatient && (
          <PatientVisits
            key={`${visitPatient.name}:${visitPatient.key}`}
            patient={visitPatient.name}
            initialKey={visitPatient.key}
            onOpenWorkstation={onOpenWorkstation}
          />
        )}
      </Drawer>
    </>
  );
}
