import {
  CheckCircleFilled,
  ClockCircleOutlined,
  ReloadOutlined,
  UserOutlined,
} from '@ant-design/icons';
import { ProCard } from '@ant-design/pro-components';
import {
  Alert,
  Button,
  Empty,
  Flex,
  Input,
  type InputRef,
  Pagination,
  Space,
  Spin,
  Switch,
  Tag,
  Typography,
  theme,
} from 'antd';
import { useEffect, useRef, useState } from 'react';
import { type Choice, errorMessage, type Order, read } from './service';

type Props = {
  selectedOrder?: string;
  selectedDuration?: number;
  onSelect: (order: Order) => void;
  onTherapists?: (choices: Choice[]) => void;
  revision: number;
  initialOrder?: string;
  company?: string;
  department?: string;
  therapist?: string;
  disabled?: boolean;
};

type QueueOrder = Order & { duration?: number };
type Result = { data: QueueOrder[]; total: number; therapists: Choice[] };
type QueueError = { kind: 'scope' } | { kind: 'request'; message: string };
const pageSize = 5;

export default function OrderQueue({
  selectedOrder,
  selectedDuration,
  onSelect,
  onTherapists,
  revision,
  initialOrder = '',
  company,
  department,
  therapist,
  disabled,
}: Props) {
  const { token } = theme.useToken();
  const search = useRef<InputRef>(null);
  const [input, setInput] = useState(initialOrder);
  const [keyword, setKeyword] = useState(initialOrder);
  const [includeBlocked, setIncludeBlocked] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const scope = JSON.stringify([
    company,
    department,
    therapist,
    keyword,
    includeBlocked,
  ]);
  const [paging, setPaging] = useState({ scope: '', page: 1 });
  const page = scope === paging.scope ? paging.page : 1;
  const [result, setResult] = useState<Result>();
  const [error, setError] = useState<QueueError>();
  const [loading, setLoading] = useState(true);
  const publishTherapists = useRef(onTherapists);
  useEffect(() => {
    publishTherapists.current = onTherapists;
  }, [onTherapists]);

  useEffect(() => {
    setInput(initialOrder);
    setKeyword(initialOrder);
  }, [initialOrder]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setResult(undefined);
    setError(undefined);
    read<Result>('pending_orders', {
      company,
      department,
      therapist,
      keyword,
      include_blocked: Number(includeBlocked),
      current: page,
      page_size: pageSize,
    })
      .then((next) => {
        if (!active) return;
        const lastPage = Math.max(1, Math.ceil(next.total / pageSize));
        if (page > lastPage) {
          setPaging({ scope, page: lastPage });
          return;
        }
        setResult(next);
        publishTherapists.current?.(next.therapists);
      })
      .catch((reason) => {
        if (!active) return;
        setError(
          reason?.response?.data?.exc_type === 'BookingSearchLimitError'
            ? { kind: 'scope' }
            : { kind: 'request', message: errorMessage(reason) },
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [
    company,
    department,
    therapist,
    keyword,
    includeBlocked,
    page,
    scope,
    revision,
    refresh,
  ]);

  const reload = () => setRefresh((previous) => previous + 1);
  return (
    <ProCard
      variant="outlined"
      size="small"
      title={
        <Space size={6}>
          待预约医嘱
          {result && (
            <Tag variant="filled" style={{ margin: 0, borderRadius: 12 }}>
              {result.total}
            </Tag>
          )}
        </Space>
      }
      extra={
        <Button
          type="text"
          size="small"
          aria-label="刷新待预约医嘱"
          title="刷新待预约医嘱"
          icon={<ReloadOutlined spin={loading} />}
          onClick={reload}
          disabled={loading}
        />
      }
      styles={{ body: { padding: 12 } }}
    >
      <Flex vertical gap={12}>
        <Input.Search
          ref={search}
          aria-label="搜索待预约医嘱"
          placeholder="患者、医嘱号或治疗项目"
          value={input}
          maxLength={100}
          allowClear
          onChange={(event) => {
            setInput(event.target.value);
            if (!event.target.value) setKeyword('');
          }}
          onSearch={(value) => setKeyword(value.trim())}
        />
        <Flex align="center" justify="space-between">
          <Typography.Text type="secondary">显示暂不可约</Typography.Text>
          <Switch
            size="small"
            aria-label="显示暂不可约医嘱"
            checked={includeBlocked}
            onChange={setIncludeBlocked}
          />
        </Flex>
        {error?.kind === 'scope' ? (
          <Alert
            type="warning"
            showIcon
            title="请缩小待预约医嘱范围"
            description="候选医嘱超过 500 条。请输入患者、医嘱号或治疗项目，或在「筛选」中选择机构、科室。"
            action={
              <Button size="small" onClick={() => search.current?.focus()}>
                搜索医嘱
              </Button>
            }
          />
        ) : error ? (
          <Alert
            type="error"
            showIcon
            title="待预约医嘱加载失败"
            description={error.message}
            action={
              <Button
                size="small"
                aria-label="重新加载待预约医嘱"
                onClick={reload}
              >
                重试
              </Button>
            }
          />
        ) : loading ? (
          <Flex
            align="center"
            justify="center"
            style={{ minHeight: 116 }}
            aria-label="正在加载待预约医嘱"
          >
            <Spin />
          </Flex>
        ) : result?.data.length ? (
          <Flex
            vertical
            gap={8}
            aria-label="待预约医嘱列表"
            style={{
              maxHeight: 'min(61vh, 760px)',
              overflowY: 'auto',
              padding: 2,
            }}
          >
            {result.data.map((order) => {
              const selected = selectedOrder === order.name;
              const duration =
                (selected ? selectedDuration : undefined) ?? order.duration;
              return (
                <Flex
                  key={order.name}
                  vertical
                  style={{
                    border: `1px solid ${selected ? token.colorPrimary : token.colorBorderSecondary}`,
                    borderRadius: token.borderRadiusLG,
                    background: selected
                      ? token.colorPrimaryBg
                      : token.colorBgContainer,
                    padding: 4,
                  }}
                >
                  <Button
                    block
                    type="text"
                    aria-label={`${order.patient_name}，${order.therapy_type}，${order.name}`}
                    aria-pressed={selected}
                    disabled={Boolean(order.reason) || disabled}
                    onClick={() => onSelect(order)}
                    style={{
                      padding: 7,
                      height: 'auto',
                      whiteSpace: 'normal',
                      textAlign: 'start',
                    }}
                  >
                    <Flex
                      component="span"
                      vertical
                      gap={4}
                      style={{ width: '100%', minWidth: 0 }}
                    >
                      <Flex
                        component="span"
                        align="center"
                        justify="space-between"
                        gap={5}
                      >
                        <Typography.Text
                          strong
                          ellipsis={{ tooltip: order.patient_name }}
                          style={{ flex: 1 }}
                        >
                          {selected && (
                            <CheckCircleFilled
                              style={{
                                marginInlineEnd: 5,
                                color: token.colorPrimary,
                              }}
                            />
                          )}
                          {order.patient_name}
                        </Typography.Text>
                        <Tag
                          color={order.reason ? 'default' : 'blue'}
                          variant="filled"
                          style={{ margin: 0 }}
                        >
                          剩余 {order.counts.remaining} 次
                        </Tag>
                      </Flex>
                      <Typography.Text
                        ellipsis={{ tooltip: order.therapy_type }}
                      >
                        {order.therapy_type}
                      </Typography.Text>
                      <Flex component="span" gap={8} align="center" wrap>
                        <Typography.Text
                          type="secondary"
                          style={{ fontSize: token.fontSizeSM }}
                        >
                          <UserOutlined />{' '}
                          {order.assigned_to
                            ? order.therapist_label || order.assigned_to
                            : '待分派治疗师'}
                        </Typography.Text>
                        {duration != null && duration > 0 && (
                          <Typography.Text
                            type="secondary"
                            style={{ fontSize: token.fontSizeSM }}
                          >
                            <ClockCircleOutlined /> {duration} 分钟
                          </Typography.Text>
                        )}
                      </Flex>
                      <Typography.Text
                        type="secondary"
                        style={{ fontSize: token.fontSizeSM }}
                      >
                        有效期{' '}
                        {order.end_date
                          ? `${order.start_date} 至 ${order.end_date}`
                          : `${order.start_date} 起`}
                      </Typography.Text>
                      <Typography.Text
                        type="secondary"
                        style={{ fontSize: token.fontSizeSM }}
                      >
                        {order.name}
                      </Typography.Text>
                    </Flex>
                  </Button>
                  {order.reason && (
                    <Typography.Text
                      type="warning"
                      style={{
                        padding: '2px 8px 6px',
                        fontSize: token.fontSizeSM,
                      }}
                    >
                      暂不可约 · {order.reason}
                    </Typography.Text>
                  )}
                </Flex>
              );
            })}
          </Flex>
        ) : (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={
              keyword || company || department || therapist
                ? '当前条件下没有待预约医嘱'
                : '暂无待预约医嘱'
            }
          />
        )}
        {result && result.total > pageSize && (
          <Pagination
            size="small"
            align="center"
            current={page}
            pageSize={pageSize}
            total={result.total}
            showSizeChanger={false}
            simple={{ readOnly: true }}
            onChange={(nextPage) => setPaging({ scope, page: nextPage })}
          />
        )}
      </Flex>
    </ProCard>
  );
}
