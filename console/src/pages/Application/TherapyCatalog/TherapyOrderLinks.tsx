import {
  CheckOutlined,
  FileSearchOutlined,
  LinkOutlined,
  PlusOutlined,
  SearchOutlined,
  SwapOutlined,
} from '@ant-design/icons';
import { ProCard } from '@ant-design/pro-components';
import {
  Alert,
  Button,
  Empty,
  Input,
  type InputRef,
  Segmented,
  Skeleton,
  Switch,
} from 'antd';
import {
  forwardRef,
  useEffect,
  useId,
  useImperativeHandle,
  useRef,
  useState,
} from 'react';
import type { RelationsHandle } from './Relations';
import { errorMessage, type Link, links, type Relation } from './service';
import styles from './TherapyOrderLinks.module.css';

type Props = {
  initial: Relation[];
  editable: boolean;
  onDirty: () => void;
  onCountChange?: (count: number) => void;
};
type SearchResult = { keyword: string; options: Link[]; error?: string };
type Pane = 'library' | 'linked';
const limit = 100;
const searchLimit = 30;

function OrderInfo({
  code,
  name,
  term,
  sessions,
}: {
  code?: string;
  name?: string;
  term?: string;
  sessions?: number;
}) {
  const termLabel =
    term === 'Long Term' ? '长期' : term === 'Temporary' ? '临时' : undefined;
  return (
    <div className={styles.orderInfo}>
      <strong>{name || code}</strong>
      <div className={styles.meta}>
        {name && code && name !== code && <code>{code}</code>}
        {termLabel && (
          <span className={styles.term} data-term={term} title="医嘱期限">
            {termLabel}
          </span>
        )}
        {sessions != null && <span>默认 {sessions} 次</span>}
      </div>
    </div>
  );
}

function identity(option: Link) {
  return {
    order_item: option.value,
    item_name: option.item_name || option.label,
    order_term: option.order_term,
    default_sessions: option.default_sessions,
  };
}

export default forwardRef<RelationsHandle, Props>(function TherapyOrderLinks(
  { initial, editable, onDirty, onCountChange },
  ref,
) {
  const [rows, setRows] = useState<Relation[]>(() =>
    initial.map((row) => ({
      ...row,
      _key: row.name || row._key || crypto.randomUUID(),
    })),
  );
  const [search, setSearch] = useState('');
  const [linkedSearch, setLinkedSearch] = useState('');
  const [onlyAvailable, setOnlyAvailable] = useState(false);
  const [pane, setPane] = useState<Pane>('library');
  const [result, setResult] = useState<SearchResult>();
  const [attempt, setAttempt] = useState(0);
  const [replaceKey, setReplaceKey] = useState<string>();
  const filterId = useId();
  const input = useRef<InputRef>(null);
  const keyword = search.trim();
  const current = result?.keyword === keyword ? result : undefined;
  const selected = new Set(rows.map((row) => row.order_item));
  const candidates = current?.options || [];
  const available = candidates.filter((option) => !selected.has(option.value));
  const visibleOptions = onlyAvailable ? available : candidates;
  const linkedKeyword = linkedSearch.trim().toLocaleLowerCase();
  const visibleRows = rows.filter(
    (row) =>
      [row.item_name, row.order_item].some((value) =>
        value?.toLocaleLowerCase().includes(linkedKeyword),
      ) || !linkedKeyword,
  );
  const replacing = rows.find((row) => row._key === replaceKey);
  const space = Math.max(0, limit - rows.length);

  useEffect(() => {
    onCountChange?.(rows.length);
  }, [onCountChange, rows.length]);

  useEffect(() => {
    if (!editable) return;
    let active = true;
    const timer = window.setTimeout(
      () => {
        links('order_item', keyword)
          .then((options) => {
            if (!active) return;
            const unique = new Map(
              options.map((option) => [option.value, option]),
            );
            setResult({ keyword, options: [...unique.values()] });
          })
          .catch((reason) => {
            if (active)
              setResult({ keyword, options: [], error: errorMessage(reason) });
          });
      },
      keyword ? 200 : 0,
    );
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [editable, keyword, attempt]);

  useImperativeHandle(ref, () => ({
    async values() {
      return rows.map(({ _key, name, order_item }) => ({
        _key,
        name,
        order_item,
      }));
    },
  }));

  function add(options: Link[]) {
    if (!editable || replacing) return;
    const additions = options.filter((option) => !selected.has(option.value));
    if (!additions.length || additions.length > space) return;
    const savedNames = new Set(rows.map((row) => row.name));
    const newRows = additions.map((option) => {
      const original = initial.find(
        (row) =>
          row.order_item === option.value &&
          row.name &&
          !savedNames.has(row.name),
      );
      return {
        ...identity(option),
        name: original?.name,
        _key: original?.name || crypto.randomUUID(),
      };
    });
    setRows([...rows, ...newRows]);
    setLinkedSearch('');
    onDirty();
  }

  function choose(option: Link) {
    if (!editable || selected.has(option.value)) return;
    if (!replacing) {
      add([option]);
      return;
    }
    setRows(
      rows.map((row) =>
        row._key === replacing._key ? { ...row, ...identity(option) } : row,
      ),
    );
    setReplaceKey(undefined);
    setLinkedSearch('');
    setPane('linked');
    onDirty();
  }

  function remove(row: Relation) {
    if (!editable) return;
    setRows(rows.filter((entry) => entry._key !== row._key));
    if (rows.length === 1) setLinkedSearch('');
    if (replaceKey === row._key) setReplaceKey(undefined);
    onDirty();
  }

  function beginReplace(row: Relation) {
    setReplaceKey(row._key);
    setSearch('');
    setPane('library');
    requestAnimationFrame(() => input.current?.focus());
  }

  return (
    <div className={styles.workspace}>
      {editable && (
        <div className={styles.mobileNav}>
          <Segmented<Pane>
            block
            aria-label="切换医嘱清单"
            value={pane}
            options={[
              {
                value: 'library',
                label: '候选目录',
                icon: <FileSearchOutlined aria-hidden />,
              },
              {
                value: 'linked',
                label: `关联清单 ${rows.length}`,
                icon: <LinkOutlined aria-hidden />,
              },
            ]}
            onChange={setPane}
          />
        </div>
      )}
      <div className={styles.orderLinkWorkbench} data-editable={editable}>
        {editable && (
          <section
            aria-label="可选医嘱项目"
            className={styles.pane}
            data-active={pane === 'library'}
          >
            <ProCard
              className={styles.card}
              title={
                <span className={styles.title}>
                  <span className={styles.libraryIcon}>
                    <FileSearchOutlined aria-hidden />
                  </span>
                  可选医嘱项目
                </span>
              }
            >
              <div className={styles.tools}>
                {replacing && (
                  <div className={styles.replaceHint} role="status">
                    <span>
                      正在更换{' '}
                      <strong>
                        {replacing.item_name || replacing.order_item}
                      </strong>
                    </span>
                    <Button
                      type="link"
                      size="small"
                      onClick={() => setReplaceKey(undefined)}
                    >
                      取消更换
                    </Button>
                  </div>
                )}
                <Input
                  ref={input}
                  allowClear
                  maxLength={120}
                  aria-label="搜索医嘱项目"
                  prefix={<SearchOutlined aria-hidden />}
                  placeholder="搜索医嘱名称或编码"
                  value={search}
                  onPressEnter={(event) => event.preventDefault()}
                  onChange={(event) => setSearch(event.target.value)}
                />
                <div className={styles.filterRow}>
                  <span aria-live="polite">
                    {current && !current.error
                      ? `当前结果 ${visibleOptions.length} 项`
                      : '查询结果'}
                  </span>
                  <label htmlFor={filterId} className={styles.switchLabel}>
                    <Switch
                      id={filterId}
                      size="small"
                      aria-label="仅看未关联"
                      checked={onlyAvailable}
                      onChange={setOnlyAvailable}
                    />
                    仅看未关联
                  </label>
                </div>
              </div>
              {!current ? (
                <div
                  role="status"
                  className={styles.loading}
                  aria-label="正在查询医嘱项目"
                >
                  <Skeleton active title={false} paragraph={{ rows: 3 }} />
                </div>
              ) : current.error ? (
                <Alert
                  type="error"
                  showIcon
                  title={current.error}
                  className={styles.notice}
                  action={
                    <Button
                      size="small"
                      onClick={() => {
                        setResult(undefined);
                        setAttempt((a) => a + 1);
                      }}
                    >
                      重新查询
                    </Button>
                  }
                />
              ) : visibleOptions.length ? (
                <ul className={styles.options}>
                  {visibleOptions.map((option) => {
                    const added = selected.has(option.value);
                    const label =
                      option.item_name || option.label || option.value;
                    const action = added
                      ? '已关联'
                      : replacing
                        ? '替换为'
                        : '添加';
                    return (
                      <li
                        key={option.value}
                        className={styles.option}
                        data-added={added}
                      >
                        <OrderInfo
                          code={option.value}
                          name={label}
                          term={option.order_term}
                          sessions={option.default_sessions}
                        />
                        <Button
                          className={styles.add}
                          size="small"
                          type={added ? 'text' : 'default'}
                          disabled={added || (!space && !replacing)}
                          aria-label={`${action} ${label}`}
                          icon={
                            added ? (
                              <CheckOutlined aria-hidden />
                            ) : replacing ? (
                              <SwapOutlined aria-hidden />
                            ) : (
                              <PlusOutlined aria-hidden />
                            )
                          }
                          onClick={() => choose(option)}
                        >
                          {added ? '已关联' : replacing ? '替换' : '添加'}
                        </Button>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <Empty
                  className={styles.empty}
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                  description={
                    candidates.length
                      ? '当前结果已全部关联'
                      : keyword
                        ? '未找到匹配的医嘱项目'
                        : '暂无可选医嘱项目'
                  }
                />
              )}
              {current && !current.error && candidates.length > 0 && (
                <div className={styles.libraryFooter}>
                  {candidates.length >= searchLimit && (
                    <span>
                      仅显示前 {searchLimit} 项，可输入名称或编码缩小范围。
                    </span>
                  )}
                  {!replacing && available.length > 0 && (
                    <div className={styles.bulkRow}>
                      <span>
                        {available.length > space
                          ? `剩余可关联 ${space} 项，请缩小搜索范围或逐项添加。`
                          : '添加当前结果中的未关联项'}
                      </span>
                      <Button
                        size="small"
                        disabled={available.length > space}
                        aria-label={`批量添加 ${available.length} 项`}
                        onClick={() => add(available)}
                      >
                        批量添加 {available.length} 项
                      </Button>
                    </div>
                  )}
                </div>
              )}
            </ProCard>
          </section>
        )}
        <section
          aria-label="已关联医嘱项目"
          className={styles.pane}
          data-active={!editable || pane === 'linked'}
        >
          <ProCard
            className={styles.card}
            title={
              <span className={styles.title}>
                <span className={styles.linkIcon}>
                  <LinkOutlined aria-hidden />
                </span>
                已关联医嘱项目
              </span>
            }
            extra={
              <span className={styles.count} aria-live="polite">
                {rows.length} 项
              </span>
            }
          >
            {rows.length > 0 && (
              <div className={styles.tools}>
                <Input
                  allowClear
                  aria-label="搜索已关联医嘱"
                  prefix={<SearchOutlined aria-hidden />}
                  placeholder="在已关联项目中查找"
                  value={linkedSearch}
                  onPressEnter={(event) => event.preventDefault()}
                  onChange={(event) => setLinkedSearch(event.target.value)}
                />
              </div>
            )}
            {visibleRows.length ? (
              <ol className={styles.options}>
                {visibleRows.map((row) => {
                  const label = row.item_name || row.order_item;
                  return (
                    <li
                      key={row._key}
                      className={styles.chosen}
                      data-replacing={replacing?._key === row._key}
                    >
                      <span aria-hidden className={styles.index}>
                        {rows.indexOf(row) + 1}
                      </span>
                      <OrderInfo
                        code={row.order_item}
                        name={row.item_name}
                        term={row.order_term}
                        sessions={row.default_sessions}
                      />
                      {editable && (
                        <div className={styles.actions}>
                          <Button
                            size="small"
                            type="text"
                            aria-label={`更换 ${label}`}
                            onClick={() => beginReplace(row)}
                          >
                            更换
                          </Button>
                          <Button
                            size="small"
                            type="text"
                            danger
                            aria-label={`移除 ${label}`}
                            onClick={() => remove(row)}
                          >
                            移除
                          </Button>
                        </div>
                      )}
                    </li>
                  );
                })}
              </ol>
            ) : rows.length ? (
              <Empty
                className={styles.empty}
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="没有匹配的已关联项目"
              >
                <Button size="small" onClick={() => setLinkedSearch('')}>
                  清除搜索
                </Button>
              </Empty>
            ) : (
              <div className={styles.emptySelected}>
                <span className={styles.emptyIcon}>
                  <LinkOutlined aria-hidden />
                </span>
                <strong>尚未关联医嘱项目</strong>
                {editable && <span>在候选目录中按名称或编码查找并添加</span>}
              </div>
            )}
            {editable && (
              <p className={styles.saveNote}>
                {!space && '已达到 100 项上限。'}关联调整在保存治疗项目后生效。
              </p>
            )}
          </ProCard>
        </section>
      </div>
    </div>
  );
});
