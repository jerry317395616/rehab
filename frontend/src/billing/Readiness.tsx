import { ProDescriptions, type ProColumns, ProTable } from '@ant-design/pro-components';
import { Alert, App, Button, Space, Tag } from 'antd';
import type { Row } from './shared';
import { C, State } from './shared';

export function Readiness({ menu, company }: { menu: string; company: string }) {
  const { message, modal } = App.useApp();
  const columns: ProColumns<Row>[] = [
    { title: menu === '01' || menu === '02' ? '原任务' : '原项目', dataIndex: 'name', ellipsis: true },
    { title: '项目名称', dataIndex: 'label', ellipsis: true },
    ...(menu === '01' || menu === '02'
      ? [
          { title: '患者', dataIndex: 'patient_name' },
          { title: '计划时间', dataIndex: 'starts_at' },
        ]
      : [{ title: '原生项目关联', dataIndex: 'item' }]),
    { title: '来源状态', dataIndex: 'status', render: (_, row) => <State value={row.status} /> },
    { title: '核对事项', dataIndex: 'readiness', render: (_, row) => <Tag>{row.readiness}</Tag> },
    {
      title: '操作',
      valueType: 'option',
      render: (_, row) => [
        <Button
          key="conditions"
          type="link"
          onClick={() =>
            modal.info({
              title: row.readiness,
              width: 680,
              content: (
                <ProDescriptions
                  column={1}
                  dataSource={row}
                  columns={[
                    { title: '来源类型', dataIndex: 'source_doctype' },
                    { title: '来源编号', dataIndex: 'source_name' },
                    { title: '项目名称', dataIndex: 'label' },
                    { title: '需核对条件', dataIndex: 'reason' },
                  ]}
                />
              ),
            })
          }
        >
          查看条件
        </Button>,
        <Button key="source" type="link" href={row.source_url}>
          打开原始来源
        </Button>,
      ],
    },
  ];
  return (
    <Space orientation="vertical" size="middle" style={{ width: '100%' }}>
      <Alert
        type="info"
        showIcon
        title="以下为业务前置核对清单，尚未形成正式账务"
        description="清单来自当前有权读取的治疗任务和共享项目字典。未完成签章、有效目录映射及 HIS 对接时，不生成费用、账单回执或医保结论。"
      />
      <ProTable<Row>
        rowKey="name"
        headerTitle="业务前置核对"
        search={false}
        columns={columns}
        pagination={{
          defaultPageSize: 20,
          showSizeChanger: false,
          showTotal: (total) => `共 ${total} 条原始来源`,
        }}
        request={async (params) => {
          const value = await C('readiness', { menu, company, page: params.current || 1 });
          return { data: value.rows, total: value.total, success: true };
        }}
        onRequestError={(error) => message.error(error.message)}
      />
    </Space>
  );
}
