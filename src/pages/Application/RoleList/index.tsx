import { type ProColumns, ProTable } from '@ant-design/pro-components';
import { Button, Result, Tag, Typography } from 'antd';
import React, { useState } from 'react';
import { statusOf } from '@/services/rehab/auth';
import RoleDetailsDrawer from './RoleDetailsDrawer';
import { getRoles, type RoleRow, type RoleSearch } from './service';

export default function RoleList() {
  const [failure, setFailure] = useState<'403' | '500'>();
  const [role, setRole] = useState<string>();
  const columns: ProColumns<RoleRow>[] = [
    {
      title: '关键词',
      dataIndex: 'keyword',
      hideInTable: true,
      fieldProps: {
        placeholder: '角色名称或原始标识',
        maxLength: 120,
        allowClear: true,
      },
    },
    {
      title: '角色名称',
      dataIndex: 'role_name',
      search: false,
      sorter: true,
      defaultSortOrder: 'ascend',
      width: 240,
      render: (_, row) => (
        <div>
          <div>{row.label}</div>
          {row.label !== row.name && (
            <Typography.Text type="secondary">{row.name}</Typography.Text>
          )}
        </div>
      ),
    },
    {
      title: '状态',
      dataIndex: 'disabled',
      valueType: 'select',
      width: 100,
      valueEnum: {
        0: { text: '启用', status: 'Success' },
        1: { text: '停用', status: 'Default' },
      },
    },
    {
      title: '桌面访问',
      dataIndex: 'desk_access',
      valueType: 'select',
      width: 110,
      valueEnum: { 1: { text: '允许' }, 0: { text: '不允许' } },
    },
    {
      title: '保护规则',
      dataIndex: 'is_reserved',
      search: false,
      width: 110,
      render: (_, row) => (row.is_reserved ? <Tag>系统保留</Tag> : '普通角色'),
    },
    {
      title: '更新时间',
      dataIndex: 'modified',
      valueType: 'dateTime',
      search: false,
      sorter: true,
      width: 180,
    },
    {
      title: '操作',
      key: 'role_actions',
      valueType: 'option',
      width: 90,
      fixed: 'right',
      render: (_, row) => (
        <Button type="link" onClick={() => setRole(row.name)}>
          查看
        </Button>
      ),
    },
  ];
  if (failure)
    return (
      <Result
        status={failure}
        title={
          failure === '403'
            ? '当前账号没有读取角色列表的权限'
            : '暂时无法读取角色列表'
        }
        extra={<Button onClick={() => setFailure(undefined)}>重新加载</Button>}
      />
    );
  return (
    <>
      <ProTable<RoleRow, RoleSearch>
        rowKey="name"
        columns={columns}
        request={getRoles}
        headerTitle="角色列表"
        form={{ name: 'role-list-search' }}
        search={{ labelWidth: 'auto', defaultCollapsed: false }}
        pagination={{
          defaultPageSize: 20,
          pageSizeOptions: [10, 20, 50, 100],
          showSizeChanger: true,
        }}
        scroll={{ x: 830 }}
        dateFormatter="string"
        onRequestError={(error) => {
          const status = statusOf(error);
          setFailure(status === 401 || status === 403 ? '403' : '500');
          if (status === 401)
            window.dispatchEvent(new Event('rehab:session-expired'));
        }}
      />
      <RoleDetailsDrawer role={role} onClose={() => setRole(undefined)} />
    </>
  );
}
