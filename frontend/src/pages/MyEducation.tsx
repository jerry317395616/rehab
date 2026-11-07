import {
  type ActionType,
  ModalForm,
  PageContainer,
  ProDescriptions,
  ProFormCheckbox,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import { Alert, App, Button, Drawer, Form, Result, Select, Space, Tabs, Tag, Typography } from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';
import { KnowledgeBody } from '../catalog/KnowledgeBody';
import { ApiError, api } from '../services/api';
import type { Row } from '../services/types';

const call = (method: string, args: Row = {}) => api<Row>(`education_api.${method}`, args, true);
const required = [{ required: true, message: '请填写' }];
const confirmation = [
  {
    validator: (_: unknown, value: boolean) =>
      value ? Promise.resolve() : Promise.reject(new Error('请阅读后明确勾选确认')),
  },
];
const states: Record<string, string> = { Available: '待查阅', Opened: '已打开', Acknowledged: '已确认收到' };

function PatientPage() {
  const { message } = App.useApp();
  const action = useRef<ActionType>(undefined);
  const [portal, setPortal] = useState<Row>();
  const [selected, setSelected] = useState<string>();
  const [detail, setDetail] = useState<Row>();
  const [operation, setOperation] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string>();
  const [categories, setCategories] = useState<string[]>([]);
  const [form] = Form.useForm();
  const grant = portal?.accesses.find((item: Row) => item.name === selected);
  const record = detail?.record;
  const fail = (error: unknown) => {
    const text = error instanceof Error ? error.message : '服务暂不可用，请稍后重试';
    message.error(text);
    if (error instanceof ApiError && [401, 403].includes(error.status)) {
      setDetail(undefined);
      setPortal(undefined);
      setSelected(undefined);
      setOperation(undefined);
      setFailure(text);
    }
  };
  const load = useCallback(async () => {
    try {
      const value = await call('get_patient_portal');
      setPortal(value);
      setSelected((previous) =>
        value.accesses.some((item: Row) => item.name === previous) ? previous : value.accesses[0]?.name,
      );
      setFailure(undefined);
      return true;
    } catch (error) {
      setFailure(error instanceof Error ? error.message : '服务暂不可用');
      setPortal(undefined);
      return false;
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  const run = async (work: () => Promise<void>) => {
    if (busy) return false;
    setBusy(true);
    try {
      await work();
      return true;
    } catch (error) {
      fail(error);
      return false;
    } finally {
      setBusy(false);
    }
  };
  const begin = (kind: string) => {
    form.resetFields();
    setOperation(kind);
  };
  if (failure)
    return (
      <Result
        status="warning"
        title="暂时无法读取本人宣教服务"
        subTitle={failure}
        extra={<Button onClick={() => void load()}>重新核对</Button>}
      />
    );
  return (
    <PageContainer
      title="我的宣教"
      extra={[
        <Button key="home" href="/rehab-patient">
          我的康复
        </Button>,
        <Button
          key="refresh"
          loading={busy}
          onClick={() =>
            void run(async () => {
              if (await load()) message.success('已更新本人服务状态');
              else message.error('服务状态刷新未完成，请重新核对');
            })
          }
        >
          刷新授权
        </Button>,
      ]}
      loading={!portal}
    >
      {portal && (
        <>
          <Form layout="inline">
            <Form.Item label="本人服务机构">
              <Select
                aria-label="本人服务机构"
                value={selected}
                options={portal.accesses.map((item: Row) => ({
                  value: item.name,
                  label: `${item.company} · ${item.patient_name}`,
                }))}
                onChange={(value) => {
                  setSelected(value);
                  setDetail(undefined);
                  setCategories([]);
                }}
              />
            </Form.Item>
          </Form>
          {grant ? (
            <Tabs
              defaultActiveKey="received"
              items={[
                {
                  key: 'received',
                  label: '收到的宣教',
                  children:
                    grant.status !== 'Active' ? (
                      <Result
                        status="info"
                        title="请先阅读并确认患者服务授权"
                        extra={<Button onClick={() => begin('portal')}>阅读患者服务范围</Button>}
                      />
                    ) : !grant.education ? (
                      <Result
                        status="info"
                        title="尚未开启本人宣教服务"
                        extra={
                          <Button type="primary" onClick={() => begin('enroll')}>
                            阅读并开启宣教服务
                          </Button>
                        }
                      />
                    ) : (
                      <ProTable<Row>
                        actionRef={action}
                        form={{ name: 'patient_education_query' }}
                        rowKey="name"
                        params={{ access: grant.name, enrollment: grant.education.name }}
                        pagination={{ pageSize: 20, showSizeChanger: false }}
                        search={{ defaultCollapsed: false }}
                        request={async (params) => {
                          try {
                            const value = await call('get_patient_queue', {
                              name: grant.name,
                              search: params.search || '',
                              category: params.category || '',
                              state: params.receipt_state || '',
                              page: params.current || 1,
                            });
                            setCategories((previous) =>
                              JSON.stringify(previous) === JSON.stringify(value.categories)
                                ? previous
                                : value.categories,
                            );
                            return { data: value.rows, total: value.total, success: true };
                          } catch (error) {
                            fail(error);
                            return { data: [], total: 0, success: false };
                          }
                        }}
                        columns={[
                          { title: '资料检索', dataIndex: 'search', hideInTable: true },
                          { title: '资料名称', dataIndex: 'title', search: false, ellipsis: true },
                          {
                            title: '分类',
                            dataIndex: 'category',
                            valueType: 'select',
                            fieldProps: { options: categories.map((value) => ({ value, label: value })) },
                          },
                          {
                            title: '查阅状态',
                            dataIndex: 'receipt_state',
                            valueEnum: Object.fromEntries(
                              Object.entries(states).map(([value, text]) => [value, { text }]),
                            ),
                          },
                          { title: '发送时间', dataIndex: 'sent_at', valueType: 'dateTime', search: false },
                          {
                            title: '操作',
                            valueType: 'option',
                            render: (_, item) => [
                              <Button
                                key="read"
                                type="link"
                                loading={busy}
                                onClick={() =>
                                  void run(async () => {
                                    setDetail(await call('open_patient_assignment', { name: item.name }));
                                    action.current?.reload();
                                  })
                                }
                              >
                                查看资料
                              </Button>,
                            ],
                          },
                        ]}
                      />
                    ),
                },
                {
                  key: 'service',
                  label: '服务授权',
                  children: (
                    <>
                      <ProDescriptions
                        column={1}
                        dataSource={grant}
                        columns={[
                          { title: '本人', dataIndex: 'patient_name' },
                          { title: '机构', dataIndex: 'company' },
                          {
                            title: '患者服务',
                            render: () => (grant.status === 'Active' ? '已开启' : '待本人同意'),
                          },
                          { title: '有效期', dataIndex: 'expires_on', valueType: 'date' },
                          { title: '宣教服务', render: () => (grant.education ? '已开启' : '尚未开启') },
                        ]}
                      />
                      <Typography.Paragraph>{portal.education_policy.text}</Typography.Paragraph>
                      <Space>
                        {grant.status !== 'Active' ? (
                          <Button onClick={() => begin('portal')}>阅读患者服务范围</Button>
                        ) : grant.education ? (
                          <Button danger onClick={() => begin('unenroll')}>
                            关闭宣教服务
                          </Button>
                        ) : (
                          <Button type="primary" onClick={() => begin('enroll')}>
                            开启宣教服务
                          </Button>
                        )}
                      </Space>
                    </>
                  ),
                },
              ]}
            />
          ) : (
            <Result
              status="info"
              title="暂无可用的本人患者服务授权"
              subTitle="请联系医院核对本人账号与患者档案。"
            />
          )}
        </>
      )}
      <Drawer
        closable={!busy}
        maskClosable={!busy}
        keyboard={!busy}
        open={Boolean(detail)}
        title={record?.title || '宣教资料'}
        width="85%"
        destroyOnHidden
        onClose={() => {
          if (!busy) setDetail(undefined);
        }}
        extra={
          record && (
            <Button
              type="primary"
              disabled={busy || Boolean(record.acknowledged_at)}
              onClick={() => begin('acknowledge')}
            >
              {record.acknowledged_at ? '已确认收到' : '确认收到资料'}
            </Button>
          )
        }
      >
        {record && (
          <>
            <ProDescriptions
              column={2}
              dataSource={record}
              columns={[
                { title: '康复团队', render: () => detail.sender_name },
                { title: '查阅状态', render: () => <Tag>{states[detail.receipt_state]}</Tag> },
                { title: '发送时间', dataIndex: 'sent_at', valueType: 'dateTime' },
                { title: '首次打开', dataIndex: 'opened_at', valueType: 'dateTime' },
                { title: '确认收到', dataIndex: 'acknowledged_at', valueType: 'dateTime' },
                { title: '团队说明', dataIndex: 'staff_note', span: 2 },
              ]}
            />
            <KnowledgeBody content={detail.content} media={detail.media} />
          </>
        )}
      </Drawer>
      {operation && grant && (
        <ModalForm
          name="patient_education_operation"
          form={form}
          open
          title={
            operation === 'portal'
              ? '患者服务授权'
              : operation === 'enroll'
                ? '开启宣教服务'
                : operation === 'unenroll'
                  ? '关闭宣教服务'
                  : '确认收到资料'
          }
          modalProps={{ destroyOnHidden: true, maskClosable: false, closable: !busy, keyboard: !busy }}
          onOpenChange={(value) => {
            if (!value && !busy) setOperation(undefined);
          }}
          submitter={{ submitButtonProps: { loading: busy }, resetButtonProps: { disabled: busy } }}
          onFinish={async (values) =>
            run(async () => {
              if (operation === 'portal')
                await api(
                  'patient_portal_api.accept_consent',
                  { name: grant.name, consent_digest: grant.consent_digest, confirmed: values.confirmed },
                  true,
                );
              else if (operation === 'enroll')
                await call('enroll', {
                  name: grant.name,
                  policy_digest: portal?.education_policy_digest,
                  confirmed: values.confirmed,
                });
              else if (operation === 'unenroll') {
                await call('unenroll', { name: grant.education.name, reason: values.reason });
                setDetail(undefined);
              } else if (record) {
                setDetail(
                  await call('acknowledge', {
                    name: record.name,
                    expected_modified: record.modified,
                    confirmed: values.confirmed,
                  }),
                );
                action.current?.reload();
              }
              setOperation(undefined);
              if (await load())
                message.success(operation === 'acknowledge' ? '已保存本人确认收到的回执' : '服务状态已更新');
              else message.warning('办理已保存，服务状态待重新核对');
            })
          }
        >
          {operation === 'portal' || operation === 'enroll' ? (
            <>
              <Typography.Paragraph>
                {operation === 'portal' ? grant.consent.text : portal?.education_policy.text}
              </Typography.Paragraph>
              <ProFormCheckbox name="confirmed" rules={confirmation}>
                本人已阅读，并同意上述服务范围
              </ProFormCheckbox>
            </>
          ) : operation === 'unenroll' ? (
            <>
              <Alert type="info" showIcon title="关闭后停止查阅和接收，医院保留既有发送及回执历史。" />
              <ProFormTextArea
                name="reason"
                label="关闭说明"
                rules={required}
                fieldProps={{ maxLength: 1000 }}
              />
            </>
          ) : (
            <ProFormCheckbox name="confirmed" rules={confirmation}>
              本人已收到这份宣教资料
            </ProFormCheckbox>
          )}
        </ModalForm>
      )}
    </PageContainer>
  );
}
export default function MyEducation() {
  return (
    <App>
      <PatientPage />
    </App>
  );
}
