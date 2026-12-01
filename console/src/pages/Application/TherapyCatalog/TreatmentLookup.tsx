import { LinkOutlined } from '@ant-design/icons';
import { ProTable } from '@ant-design/pro-components';
import { Alert, Empty, Space, Tag } from 'antd';
import { useState } from 'react';
import { DataTitle, dataStyles, RecordLabel } from '../DataWorkspace';
import {
  careSettings,
  errorMessage,
  propertiesApi,
  type Treatment,
} from './service';

export default function TreatmentLookup({ orderItem }: { orderItem: string }) {
  return <LinkedTreatments key={orderItem} orderItem={orderItem} />;
}
function LinkedTreatments({ orderItem }: { orderItem: string }) {
  const [error, setError] = useState<string>();
  const [fields, setFields] = useState<string[]>([]);
  const [readState, setReadState] = useState(false);
  const [total, setTotal] = useState<number>();
  return (
    <div className={dataStyles.directory}>
      {error && <Alert type="error" title={error} showIcon />}
      <ProTable<Treatment>
        rowKey="name"
        search={false}
        params={{ orderItem }}
        scroll={{ x: 480 }}
        headerTitle={
          <DataTitle icon={<LinkOutlined />} count={total}>
            关联治疗项目
          </DataTitle>
        }
        size="small"
        pagination={{
          defaultPageSize: 10,
          showSizeChanger: true,
          hideOnSinglePage: true,
        }}
        locale={{
          emptyText: (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={
                error
                  ? '关联项目暂时无法读取'
                  : '当前可见范围内没有关联治疗项目'
              }
            />
          ),
        }}
        request={async ({ current, pageSize, orderItem: selected }) => {
          const result = await propertiesApi<{
            data: Treatment[];
            total: number;
            success: boolean;
            read_fields: string[];
            can_read_state: boolean;
          }>('get_order_treatments', {
            order_item: selected,
            current,
            page_size: pageSize,
          });
          setTotal(result.total);
          setFields(result.read_fields);
          setReadState(result.can_read_state);
          setError(undefined);
          return result;
        }}
        onRequestError={(reason) => {
          setTotal(undefined);
          setError(errorMessage(reason));
        }}
        columns={[
          {
            title: '治疗项目',
            key: 'identity',
            hideInTable: !['rehab_display_label', 'rehab_treatment_code'].some(
              (f) => fields.includes(f),
            ),
            render: (_, row) => (
              <RecordLabel
                name={
                  fields.includes('rehab_display_label')
                    ? row.rehab_display_label || '—'
                    : row.rehab_treatment_code
                }
                detail={
                  fields.includes('rehab_display_label') &&
                  fields.includes('rehab_treatment_code')
                    ? row.rehab_treatment_code
                    : undefined
                }
              />
            ),
          },
          {
            title: '默认时长（分钟）',
            dataIndex: 'default_duration',
            hideInTable: !fields.includes('default_duration'),
          },
          {
            title: '适用场景',
            key: 'scope',
            hideInTable: !careSettings.some((setting) =>
              fields.includes(setting.field),
            ),
            render: (_, row) => {
              const settings = careSettings.filter(
                (setting) =>
                  fields.includes(setting.field) && row[setting.field],
              );
              return settings.length ? (
                <Space wrap size={[4, 4]}>
                  {settings.map((setting) => (
                    <Tag key={setting.value}>{setting.label}</Tag>
                  ))}
                </Space>
              ) : (
                '—'
              );
            },
          },
          {
            title: '状态',
            key: 'state',
            hideInTable: !readState,
            render: (_, row) => (
              <Tag color={row.enabled ? 'success' : 'default'}>
                {row.enabled ? '启用' : '停用'}
              </Tag>
            ),
          },
        ]}
      />
    </div>
  );
}
