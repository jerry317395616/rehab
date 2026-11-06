import { type ProColumns, type ProFormInstance, ProTable } from '@ant-design/pro-components';
import { Button, Empty, Tag } from 'antd';
import { useEffect, useRef } from 'react';
import type { Row } from '../services/types';
import { AdminLookupControl } from './Panels';
import type { AdminColumn } from './types';

const accountStatus = {
  Enabled: { label: '已启用', color: 'success' },
  Disabled: { label: '已停用', color: 'error' },
  Unbound: { label: '未绑定', color: 'default' },
};

export default function StaffDirectoryTable({
  rows,
  columns,
  loading,
  page,
  total,
  company,
  lookupOptions,
  selected,
  onPageChange,
  onQuery,
  onReset,
  onReload,
  onSelect,
  onOpen,
}: {
  rows: Row[];
  columns: AdminColumn[];
  loading: boolean;
  page: number;
  total: number;
  company?: string;
  lookupOptions: Row;
  selected?: Row;
  onPageChange: (page: number) => void;
  onQuery: (params: Row) => void;
  onReset: () => void;
  onReload: () => void;
  onSelect: (row: Row) => void;
  onOpen: (row: Row) => void;
}) {
  const formRef = useRef<ProFormInstance<Row> | undefined>(undefined);
  useEffect(() => formRef.current?.setFieldsValue({ company }), [company]);
  const staffColumns: ProColumns<Row>[] = columns.map(({ key, title }) => ({
    key,
    title,
    dataIndex: key,
    hideInSearch: key !== 'account_status',
    ...(key === 'account_status'
      ? {
          valueType: 'select' as const,
          valueEnum: Object.fromEntries(
            Object.entries(accountStatus).map(([key, value]) => [key, { text: value.label }]),
          ),
        }
      : {}),
    render: (_, row) => {
      if (key === 'name') {
        return (
          <Button type="link" className="admin-row-link" onClick={() => onSelect(row)}>
            {row.name}
          </Button>
        );
      }
      if (key === 'account_status') {
        const current = accountStatus[row.account_status as keyof typeof accountStatus];
        return <Tag color={current?.color}>{current?.label ?? '未核验'}</Tag>;
      }
      return row[key] || '—';
    },
  }));

  return (
    <ProTable<Row>
      className="admin-staff-directory"
      rowKey="name"
      headerTitle="人员清单"
      formRef={formRef}
      search={{ labelWidth: 'auto', defaultCollapsed: false, collapseRender: false }}
      onSubmit={onQuery}
      onReset={onReset}
      options={{ reload: onReload, setting: false }}
      toolBarRender={() => [
        <Button
          key="open"
          type="primary"
          disabled={!selected || loading}
          onClick={() => selected && onOpen(selected)}
        >
          打开所选记录
        </Button>,
      ]}
      pagination={{
        current: page,
        pageSize: 20,
        total,
        showSizeChanger: false,
        showTotal: (count) => `共 ${count} 条`,
        onChange: onPageChange,
      }}
      loading={loading}
      dataSource={rows}
      columns={[
        {
          title: '人员',
          dataIndex: 'search',
          hideInTable: true,
          fieldProps: { placeholder: '输入姓名或人员号' },
        },
        {
          title: '院区 / 机构',
          dataIndex: 'company',
          hideInTable: true,
          formItemRender: () => (
            <AdminLookupControl
              field={{ key: 'company', label: '院区 / 机构', type: 'select' }}
              module="01"
              options={lookupOptions}
              disabled={loading}
            />
          ),
        },
        ...staffColumns,
      ]}
      scroll={{ x: 'max-content' }}
      locale={{
        emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前范围暂无人员" />,
      }}
    />
  );
}
