import {
  type ActionType,
  ModalForm,
  type ProColumns,
  ProFormDependency,
  ProFormSelect,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import { App, Button, Form, Space, Tag } from 'antd';
import { useRef, useState } from 'react';
import { api } from '../services/api';
import type { Row } from '../services/types';

type Choice = { label: string; value: string };
type Options = { teams: Choice[]; people: Choice[] };
const statusLabels: Record<string, { text: string; status?: string }> = {
  open: { text: '待办理' },
  Pending: { text: '待分派', status: 'Processing' },
  Returned: { text: '已回收 · 待重派', status: 'Warning' },
  Dispatched: { text: '已分派', status: 'Success' },
  Withdrawn: { text: '已撤回', status: 'Default' },
  all: { text: '全部' },
};
const required = [{ required: true, message: '请填写或选择此项' }];
const getOptions = (params: Row) => api<Options>('team_dispatch.options', params);

export function DispatchQueue({
  company,
  patient,
  originTeam,
  initialOrder,
  closeOrder,
}: {
  company?: string;
  patient?: string;
  originTeam?: string;
  initialOrder?: Row;
  closeOrder: () => void;
}) {
  const { message } = App.useApp();
  const table = useRef<ActionType | undefined>(undefined);
  const [form] = Form.useForm<Row>();
  const [operation, setOperation] = useState<{ row: Row; action: 'dispatch' | 'withdraw' }>();
  const columns: ProColumns<Row>[] = [
    { title: '医嘱编号', dataIndex: 'rehab_order' },
    { title: '患者', dataIndex: 'patient_name', search: false },
    { title: '治疗项目', dataIndex: 'therapy_type', search: false },
    { title: '原治疗组', dataIndex: 'team_name', search: false },
    { title: '组长', dataIndex: 'lead_name', search: false },
    {
      title: '状态',
      dataIndex: 'status',
      valueType: 'select',
      valueEnum: statusLabels,
      initialValue: 'open',
    },
    { title: '接收治疗师', dataIndex: 'assigned_name', search: false },
    { title: '接收组', dataIndex: 'assigned_team_name', search: false },
    { title: '回收时间', dataIndex: 'returned_at', search: false },
    { title: '办理说明', dataIndex: 'reason', search: false, ellipsis: true },
    {
      title: '操作',
      valueType: 'option',
      fixed: 'right',
      width: 168,
      render: (_, row) => (
        <Space>
          {row.can_handle && (
            <Button type="link" onClick={() => setOperation({ row, action: 'dispatch' })}>
              {row.status === 'Returned' ? '重新分派' : '分派'}
            </Button>
          )}
          {row.can_withdraw && (
            <Button type="link" danger onClick={() => setOperation({ row, action: 'withdraw' })}>
              撤回
            </Button>
          )}
        </Space>
      ),
    },
  ];
  return (
    <>
      <ProTable<Row>
        headerTitle="待分派任务"
        rowKey="name"
        actionRef={table}
        columns={columns}
        params={{ company, patient, origin_team: originTeam }}
        request={async ({ current, pageSize, ...params }) => {
          const result = await api<{ rows: Row[]; total: number }>('team_dispatch.list_items', {
            ...params,
            page: current,
            page_size: pageSize,
          });
          return { data: result.rows, total: result.total, success: true };
        }}
        onRequestError={(error) => message.error(error.message)}
        pagination={{ defaultPageSize: 20, pageSizeOptions: [10, 20, 50, 100] }}
        scroll={{ x: 'max-content' }}
      />
      {initialOrder && (
        <ModalForm<Row>
          open
          title="加入待分派"
          modalProps={{ destroyOnHidden: true }}
          onOpenChange={(open) => !open && closeOrder()}
          submitter={{ searchConfig: { submitText: '加入队列' } }}
          onFinish={async (values) => {
            try {
              await api('team_dispatch.enqueue', { ...values, rehab_order: initialOrder.name }, true);
              closeOrder();
              table.current?.reload();
              message.success('已加入治疗组待分派队列');
              return true;
            } catch (error) {
              message.error((error as Error).message);
              return false;
            }
          }}
        >
          <p>
            {initialOrder.patient_name} · {initialOrder.therapy_type} · {initialOrder.name}
          </p>
          <ProFormSelect
            name="origin_team"
            label="接收治疗组"
            rules={required}
            request={async () => (await getOptions({ rehab_order: initialOrder.name })).teams}
            fieldProps={{ 'aria-label': '待分派接收治疗组', showSearch: { optionFilterProp: 'label' } }}
          />
        </ModalForm>
      )}
      {operation && (
        <ModalForm<Row>
          form={form}
          open
          title={operation.action === 'dispatch' ? '确认分派' : '撤回待分派任务'}
          modalProps={{ destroyOnHidden: true }}
          onOpenChange={(open) => !open && setOperation(undefined)}
          onValuesChange={(changed) => {
            if ('target_team' in changed) form.setFieldValue('assigned_to', undefined);
          }}
          submitter={{
            searchConfig: { submitText: operation.action === 'dispatch' ? '确认分派' : '确认撤回' },
          }}
          onFinish={async (values) => {
            try {
              await api(
                'team_dispatch.resolve',
                {
                  ...values,
                  name: operation.row.name,
                  expected: operation.row.version,
                  action: operation.action,
                },
                true,
              );
              message.success(operation.action === 'dispatch' ? '已写入后续派工规则' : '待分派任务已撤回');
              setOperation(undefined);
              table.current?.reload();
              return true;
            } catch (error) {
              message.error((error as Error).message);
              return false;
            }
          }}
        >
          <p>
            {operation.row.patient_name} · {operation.row.therapy_type} · {operation.row.rehab_order}
          </p>
          {operation.row.status === 'Returned' && <Tag color="warning">原组停用，已回收给组长</Tag>}
          {operation.action === 'dispatch' && (
            <>
              <ProFormSelect
                name="target_team"
                label="接收治疗组"
                placeholder="可留空，由治疗师个人接收"
                request={async () => (await getOptions({ name: operation.row.name })).teams}
                fieldProps={{ 'aria-label': '分派接收治疗组', showSearch: { optionFilterProp: 'label' } }}
              />
              <ProFormDependency name={['target_team']}>
                {({ target_team }) => (
                  <ProFormSelect
                    key={target_team || 'individual'}
                    name="assigned_to"
                    label="接收治疗师"
                    rules={required}
                    params={{ target_team }}
                    request={async (params) =>
                      (await getOptions({ ...params, name: operation.row.name, include_people: 1 })).people
                    }
                    fieldProps={{ 'aria-label': '分派接收治疗师', showSearch: { optionFilterProp: 'label' } }}
                  />
                )}
              </ProFormDependency>
            </>
          )}
          <ProFormTextArea name="reason" label="办理说明" rules={required} fieldProps={{ maxLength: 1000 }} />
        </ModalForm>
      )}
    </>
  );
}
