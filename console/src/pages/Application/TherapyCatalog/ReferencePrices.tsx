import { AccountBookOutlined, ReloadOutlined } from '@ant-design/icons';
import { type ProColumns, ProTable } from '@ant-design/pro-components';
import { Alert, Button, Empty, Select, Space, Tag, Typography } from 'antd';
import { useEffect, useId, useState } from 'react';
import {
  get,
  type LinkOption,
  searchPriceOptions,
} from '../ChargeCatalog/service';
import { DataSection, RecordLabel } from '../DataWorkspace';
import { errorMessage } from './service';

type Line = {
  key: string;
  order_label: string;
  item_label?: string;
  default_qty?: number;
  uom?: string;
  requirement?: 'Required' | 'Optional';
  quantity_mode?: 'Fixed' | 'Actual';
  reference_amount?: string;
  price: { status: string; amount?: number; currency?: string };
};
const statuses: Record<string, string> = {
  missing: '无当前有效价格',
  ambiguous: '有效价格重复，请核实',
  legacy: '历史方案，请到医嘱项目核实',
  unit_mismatch: '计价单位不一致，请核实',
};
export default function ReferencePrices({ name }: { name: string }) {
  const listId = useId();
  const [priceList, setPriceList] = useState<string>();
  const [options, setOptions] = useState<LinkOption[]>([]);
  const [rows, setRows] = useState<Line[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string>();
  const [restricted, setRestricted] = useState(false);
  const [keyword, setKeyword] = useState('');
  const [lookupError, setLookupError] = useState<string>();
  const [lookupAttempt, retryLookup] = useState(0);
  const [attempt, retry] = useState(0);
  const [finding, setFinding] = useState(false);
  useEffect(() => {
    let active = true;
    setLookupError(undefined);
    setOptions([]);
    setFinding(true);
    const timer = setTimeout(() => {
      searchPriceOptions('price_list', keyword)
        .then((value) => active && setOptions(value))
        .catch((reason) => active && setLookupError(errorMessage(reason)))
        .finally(() => active && setFinding(false));
    }, 200);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [keyword, lookupAttempt]);
  useEffect(() => {
    let active = true;
    setRows([]);
    setError(undefined);
    setRestricted(false);
    if (!priceList) {
      setLoading(false);
      return;
    }
    setLoading(true);
    get<{ data: Line[]; restricted: boolean }>(
      'therapy_reference_prices',
      'get_prices',
      {
        therapy_type: name,
        price_list: priceList,
      },
    )
      .then((value) => {
        if (active) {
          setRows(value.data);
          setRestricted(value.restricted);
        }
      })
      .catch((reason) => active && setError(errorMessage(reason)))
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, [name, priceList, attempt]);
  const columns: ProColumns<Line>[] = [
    {
      title: '收费项目 / 医嘱项目',
      key: 'item',
      render: (_, row) => (
        <RecordLabel name={row.item_label || '—'} detail={row.order_label} />
      ),
    },
    {
      title: '计费规则',
      key: 'configuration',
      render: (_, row) => (
        <Space size={[3, 3]} wrap>
          {row.requirement && (
            <Tag>{row.requirement === 'Required' ? '必选' : '可选'}</Tag>
          )}
          {row.quantity_mode && (
            <span>{row.quantity_mode === 'Fixed' ? '固定' : '按实际'}</span>
          )}
          {row.default_qty != null && (
            <span>
              {row.default_qty} {row.uom}
            </span>
          )}
        </Space>
      ),
    },
    {
      title: '当前单价',
      key: 'rate',
      render: (_, row) =>
        row.price.status === 'priced' ? (
          <span>
            {row.price.amount} {row.price.currency}
          </span>
        ) : (
          <Tag color="warning">
            {statuses[row.price.status] || '价格待核实'}
          </Tag>
        ),
    },
    {
      title: '默认数量参考金额',
      key: 'reference',
      align: 'right',
      render: (_, row) =>
        row.reference_amount != null ? (
          <strong>
            {row.reference_amount} {row.price.currency}
          </strong>
        ) : (
          '—'
        ),
    },
  ];
  return (
    <DataSection title="参考收费金额" icon={<AccountBookOutlined />}>
      <Space orientation="vertical" size="middle" style={{ width: '100%' }}>
        <Space wrap size="small">
          <label htmlFor={listId}>参考价目表</label>
          <Select
            id={listId}
            aria-label="参考价目表"
            placeholder="选择参考价目表"
            style={{ width: 'min(225px,100%)' }}
            showSearch={{ filterOption: false, onSearch: setKeyword }}
            onChange={setPriceList}
            value={priceList}
            options={options}
            allowClear
            loading={finding}
          />
          {priceList && (
            <Button
              aria-label="刷新参考价格"
              icon={<ReloadOutlined aria-hidden="true" />}
              onClick={() => retry((n) => n + 1)}
            >
              刷新
            </Button>
          )}
        </Space>
        {lookupError && (
          <Alert
            showIcon
            type="error"
            title={lookupError}
            action={
              <Button onClick={() => retryLookup((n) => n + 1)}>
                重试查询价目表
              </Button>
            }
          />
        )}
        {error && <Alert showIcon type="error" title={error} />}
        {restricted && (
          <Alert
            type="info"
            showIcon
            title="部分关联资料超出当前账号读取范围。"
          />
        )}
        {priceList ? (
          <>
            <ProTable<Line>
              rowKey="key"
              size="small"
              cardProps={false}
              columns={columns}
              dataSource={rows}
              loading={loading}
              search={false}
              toolBarRender={false}
              options={false}
              scroll={{ x: 600 }}
              pagination={{ pageSize: 10, hideOnSinglePage: true }}
              locale={{
                emptyText: error
                  ? '参考金额暂时无法读取'
                  : '暂无可查看的收费关联',
              }}
            />
            <Typography.Text type="secondary">
              按已保存关联和价目表的当日有效价格计算。可选项目和按实际数量项目以实际业务为准。
            </Typography.Text>
          </>
        ) : (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="选择价目表后可查看收费项目及参考金额"
          />
        )}
      </Space>
    </DataSection>
  );
}
