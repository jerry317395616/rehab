import {
  FileSearchOutlined,
  LinkOutlined,
  SearchOutlined,
  SwapOutlined,
  TagsOutlined,
} from '@ant-design/icons';
import { ProCard } from '@ant-design/pro-components';
import {
  Alert,
  Button,
  DatePicker,
  Empty,
  InputNumber,
  Select,
  Switch,
  Tag,
} from 'antd';
import dayjs from 'dayjs';
import {
  forwardRef,
  useEffect,
  useId,
  useImperativeHandle,
  useState,
} from 'react';
import { errorMessage } from './feedback';
import styles from './OrderItemCharges.module.css';
import {
  type DirectCharge,
  get,
  type LinkOption,
  searchPriceOptions,
} from './service';

export type ChargesHandle = { values: () => Promise<DirectCharge[]> };
type Props = {
  initial: DirectCharge[];
  editable: boolean;
  readFields: string[];
  canReadPrices: boolean;
  canSelectItems: boolean;
  onDirty: () => void;
};

function ChargePicker({
  label,
  selected,
  showUnit,
  onPick,
  disabled,
}: {
  label: string;
  selected: Set<string | undefined>;
  showUnit: boolean;
  onPick: (option: LinkOption) => void;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [keyword, setKeyword] = useState('');
  const [result, setResult] = useState<{
    keyword: string;
    options: LinkOption[];
    error?: string;
  }>();
  useEffect(() => {
    if (!open) return;
    let current = true;
    const timer = window.setTimeout(
      () => {
        get<LinkOption[]>('order_item_charges', 'search_items', { keyword })
          .then((options) => {
            if (current) setResult({ keyword, options });
          })
          .catch((reason) => {
            if (current)
              setResult({ keyword, options: [], error: errorMessage(reason) });
          });
      },
      keyword ? 220 : 0,
    );
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [keyword, open]);
  const current = result?.keyword === keyword ? result : undefined;
  return (
    <Select<string, LinkOption & { disabled: boolean }>
      className={styles.picker}
      aria-label={label}
      placeholder="输入收费项目名称或编码"
      prefix={<SearchOutlined />}
      open={open}
      disabled={disabled}
      value={null}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) {
          setKeyword('');
          setResult(undefined);
        }
      }}
      showSearch={{
        searchValue: keyword,
        onSearch: setKeyword,
        filterOption: false,
      }}
      loading={open && !current}
      notFoundContent={
        current?.error || (current ? '未找到匹配的收费项目' : '正在查询…')
      }
      options={(current?.options || []).map((option) => ({
        ...option,
        disabled: selected.has(option.value),
      }))}
      optionRender={({ data }) => (
        <div className={styles.option}>
          <span>
            <strong>{data.label}</strong>
            <small>
              {data.value}
              {showUnit && data.uom && ` · ${data.uom}`}
            </small>
          </span>
          {data.disabled && <span className={styles.muted}>已关联</span>}
        </div>
      )}
      onSelect={(_, option) => {
        if (!option.disabled) onPick(option);
        setKeyword('');
        setOpen(false);
        setResult(undefined);
      }}
    />
  );
}

type Price = { status: string; amount?: number; currency?: string };
const modes = [
  { value: 'Fixed' as const, label: '固定数量' },
  { value: 'Actual' as const, label: '按本次实际数量' },
];
const requirements = [
  { value: 'Required' as const, label: '必选项' },
  { value: 'Optional' as const, label: '按实际选用' },
];
const maxLines = 100;
const maxQuantity = 100000000000;
const validQuantity = (quantity?: number) =>
  Number(quantity) > 0 && Number(quantity) <= maxQuantity;

export default forwardRef<ChargesHandle, Props>(function OrderItemCharges(
  { initial, editable, readFields, canReadPrices, canSelectItems, onDirty },
  ref,
) {
  const [rows, setRows] = useState<DirectCharge[]>(() =>
    initial.map((row) => ({ ...row, _key: crypto.randomUUID() })),
  );
  const [replacing, setReplacing] = useState<string>();
  const [validated, setValidated] = useState(false);
  const visible = new Set(readFields);
  const showCode = visible.has('item_code');
  const showUnit = visible.has('uom');
  const showEnabled = visible.has('enabled');
  const canEdit =
    editable &&
    canSelectItems &&
    [
      'item_code',
      'default_qty',
      'quantity_mode',
      'requirement',
      'enabled',
    ].every((field) => visible.has(field));
  const selected = new Set(rows.map((row) => row.item_code));
  const previewId = useId();
  const [preview, setPreview] = useState(false);
  const showPreview = preview && canReadPrices && showCode;
  const [priceLists, setPriceLists] = useState<LinkOption[]>([]);
  const [listError, setListError] = useState('');
  const [priceList, setPriceList] = useState<string>();
  const [onDate, setOnDate] = useState(() => dayjs());
  const [result, setResult] = useState<{
    key: string;
    prices: Record<string, Price>;
    error?: string;
  }>();
  const codes = JSON.stringify([...selected].filter(Boolean).sort());
  const date = onDate.format('YYYY-MM-DD');
  const priceKey = JSON.stringify([codes, priceList, date]);
  useEffect(() => {
    if (!showPreview) return;
    let active = true;
    setListError('');
    searchPriceOptions('price_list')
      .then((options) => {
        if (active) setPriceLists(options);
      })
      .catch((reason) => {
        if (active) setListError(errorMessage(reason));
      });
    return () => {
      active = false;
    };
  }, [showPreview]);
  useEffect(() => {
    if (!showPreview || !priceList || codes === '[]') return;
    let active = true;
    setResult(undefined);
    get<Record<string, Price>>('charge_price_api', 'get_item_prices', {
      item_codes: codes,
      price_list: priceList,
      on_date: date,
    })
      .then((prices) => {
        if (active) setResult({ key: priceKey, prices });
      })
      .catch((reason) => {
        if (active)
          setResult({ key: priceKey, prices: {}, error: errorMessage(reason) });
      });
    return () => {
      active = false;
    };
  }, [showPreview, codes, priceList, date, priceKey]);
  const prices = result?.key === priceKey ? result : undefined;
  function priceText(code?: string) {
    if (!prices) return '查询中…';
    const price = prices.prices[code || ''];
    if (price?.status === 'priced')
      return [price.amount, price.currency].join(' ');
    if (price?.status === 'ambiguous') return '有效价格冲突';
    if (price?.status === 'missing') return '未配置有效价格';
    return '未取得价格';
  }
  function update(key: string, values: Partial<DirectCharge>) {
    setRows((current) =>
      current.map((row) => (row._key === key ? { ...row, ...values } : row)),
    );
    onDirty();
  }
  function pick(option: LinkOption, key?: string) {
    if (!canEdit || selected.has(option.value)) return;
    const item = {
      item_code: option.value,
      item_name: option.label,
      uom: option.uom,
    };
    if (key) {
      update(key, item);
      setReplacing(undefined);
    } else if (rows.length < maxLines) {
      setRows((current) => [
        ...current,
        {
          ...item,
          _key: crypto.randomUUID(),
          default_qty: 1,
          quantity_mode: 'Fixed',
          requirement: 'Required',
          enabled: 1,
        },
      ]);
      onDirty();
    }
  }
  useImperativeHandle(ref, () => ({
    async values() {
      const invalid = rows.find((row) => !validQuantity(row.default_qty));
      if (invalid) {
        setValidated(true);
        requestAnimationFrame(() =>
          document.getElementById(`charge-quantity-${invalid._key}`)?.focus(),
        );
        throw new Error('请核对每次收费数量');
      }
      return rows.map(
        ({
          _key,
          name,
          item_code,
          uom,
          default_qty,
          quantity_mode,
          requirement,
          enabled,
        }) => ({
          _key,
          name,
          item_code,
          uom,
          default_qty,
          quantity_mode,
          requirement,
          enabled,
        }),
      );
    },
  }));
  return (
    <div className={styles.panel}>
      {canEdit && (
        <ProCard className={styles.searchCard}>
          <div className={styles.searchHeader}>
            <span className={styles.symbol}>
              <LinkOutlined />
            </span>
            <div>
              <h3>添加收费项目</h3>
              <span className={styles.muted}>
                按名称或编码搜索，选择后加入收费明细。
              </span>
            </div>
          </div>
          <ChargePicker
            label="搜索并添加收费项目"
            selected={selected}
            showUnit={showUnit}
            onPick={pick}
            disabled={rows.length >= maxLines}
          />
          {rows.length >= maxLines && (
            <small>已达到每个医嘱项目可关联的 100 项上限。</small>
          )}
        </ProCard>
      )}
      <div className={styles.sectionHeader}>
        <div className={styles.heading}>
          <h3>收费明细</h3>
          <span className={styles.count}>{rows.length} 项</span>
          {showEnabled && rows.length > 0 && (
            <small className={styles.muted}>
              {rows.filter((row) => Number(row.enabled) === 1).length} 项启用
            </small>
          )}
        </div>
        {canReadPrices && showCode && (
          <Button
            type={preview ? 'default' : 'text'}
            size="small"
            aria-label="价格预览"
            icon={<FileSearchOutlined aria-hidden />}
            aria-expanded={preview}
            onClick={() => setPreview(!preview)}
          >
            价格预览
          </Button>
        )}
      </div>
      {showPreview && (
        <section className={styles.preview} aria-label="价格预览条件">
          <label htmlFor={`${previewId}-list`}>
            销售价目表
            <Select
              id={`${previewId}-list`}
              aria-label="预览价目表"
              placeholder="选择价目表"
              value={priceList}
              options={priceLists}
              allowClear
              onChange={setPriceList}
            />
          </label>
          <label htmlFor={`${previewId}-date`}>
            价格日期
            <DatePicker
              id={`${previewId}-date`}
              aria-label="价格日期"
              value={onDate}
              allowClear={false}
              onChange={(value) => {
                if (value) setOnDate(value);
              }}
            />
          </label>
          {(listError || (priceList && prices?.error)) && (
            <Alert showIcon type="error" title={listError || prices?.error} />
          )}
        </section>
      )}
      {!rows.length && (
        <div className={styles.empty}>
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="尚未关联收费项目"
          />
        </div>
      )}
      {rows.map((row, index) => {
        const name =
          (showCode && (row.item_name || row.item_code)) ||
          `收费明细 ${index + 1}`;
        const invalid = validated && !validQuantity(row.default_qty);
        return (
          <section
            key={row._key}
            className={styles.chargeLineCard}
            aria-label={name}
            data-inactive={showEnabled && Number(row.enabled) === 0}
          >
            <header className={styles.lineHeader}>
              <span className={styles.lineIcon}>
                <TagsOutlined />
              </span>
              <div className={styles.identity}>
                <strong>{name}</strong>
                {showCode &&
                  row.item_name &&
                  row.item_name !== row.item_code && (
                    <small>{row.item_code}</small>
                  )}
                {showUnit && row.uom && !visible.has('default_qty') && (
                  <small>计价单位 · {row.uom}</small>
                )}
              </div>
              {showEnabled &&
                (canEdit ? (
                  <Switch
                    size="small"
                    aria-label="启用收费关联"
                    checked={Number(row.enabled) === 1}
                    checkedChildren="启用"
                    unCheckedChildren="停用"
                    onChange={(value) =>
                      update(row._key, { enabled: Number(value) })
                    }
                  />
                ) : (
                  <Tag>{Number(row.enabled) === 1 ? '启用' : '停用'}</Tag>
                ))}
              {canEdit && (
                <div className={styles.actions}>
                  <Button
                    type="text"
                    size="small"
                    icon={<SwapOutlined aria-hidden />}
                    aria-expanded={replacing === row._key}
                    onClick={() =>
                      setReplacing(
                        replacing === row._key ? undefined : row._key,
                      )
                    }
                  >
                    {replacing === row._key ? '取消更换' : '更换'}
                  </Button>
                  <Button
                    type="text"
                    size="small"
                    danger
                    onClick={() => {
                      setRows((current) =>
                        current.filter((entry) => entry._key !== row._key),
                      );
                      onDirty();
                    }}
                  >
                    移除
                  </Button>
                </div>
              )}
            </header>
            {canEdit && replacing === row._key && (
              <ChargePicker
                label="搜索替换收费项目"
                selected={selected}
                showUnit={showUnit}
                onPick={(option) => pick(option, row._key)}
              />
            )}
            <div className={styles.fields}>
              {visible.has('default_qty') && (
                <div>
                  <span>每次收费数量</span>
                  {canEdit ? (
                    <InputNumber
                      id={`charge-quantity-${row._key}`}
                      aria-label="每次收费数量"
                      min={0.000001}
                      max={maxQuantity}
                      value={
                        row.default_qty == null ? null : Number(row.default_qty)
                      }
                      suffix={showUnit && row.uom}
                      status={invalid ? 'error' : undefined}
                      aria-invalid={invalid}
                      onChange={(value) =>
                        update(row._key, { default_qty: value ?? undefined })
                      }
                    />
                  ) : (
                    <strong>
                      {row.default_qty ?? '—'} {showUnit && row.uom}
                    </strong>
                  )}
                  {invalid && (
                    <small role="alert" className={styles.error}>
                      请输入大于零的有效数量
                    </small>
                  )}
                </div>
              )}
              {visible.has('quantity_mode') && (
                <div>
                  <span>数量依据</span>
                  {canEdit ? (
                    <Select
                      aria-label="数量依据"
                      value={row.quantity_mode}
                      options={modes}
                      onChange={(value) =>
                        update(row._key, { quantity_mode: value })
                      }
                    />
                  ) : (
                    <strong>
                      {modes.find((mode) => mode.value === row.quantity_mode)
                        ?.label || '—'}
                    </strong>
                  )}
                </div>
              )}
              {visible.has('requirement') && (
                <div>
                  <span>计费属性</span>
                  {canEdit ? (
                    <Select
                      aria-label="计费属性"
                      value={row.requirement}
                      options={requirements}
                      onChange={(value) =>
                        update(row._key, { requirement: value })
                      }
                    />
                  ) : (
                    <strong>
                      {requirements.find(
                        (option) => option.value === row.requirement,
                      )?.label || '—'}
                    </strong>
                  )}
                </div>
              )}
            </div>
            {showPreview && priceList && (
              <div className={styles.unitPrice}>
                <span>参考单价</span>
                <strong>{priceText(row.item_code)}</strong>
              </div>
            )}
          </section>
        );
      })}
      {canEdit && (
        <small className={styles.note}>
          明细随医嘱项目一起保存，变更用于之后提交的医嘱。
        </small>
      )}
    </div>
  );
});
