import {
  CheckOutlined,
  FileSearchOutlined,
  LinkOutlined,
  PlusOutlined,
  SearchOutlined,
  SwapOutlined,
} from '@ant-design/icons';
import { ProCard } from '@ant-design/pro-components';
import { Alert, Button, Empty, Input, type InputRef, Skeleton } from 'antd';
import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
} from 'react';
import type { RelationsHandle } from './Relations';
import { errorMessage, type Link, links, type Relation } from './service';
import styles from './TherapyOrderLinks.module.css';

type Props = { initial: Relation[]; editable: boolean; onDirty: () => void };
type SearchResult = { keyword: string; options: Link[]; error?: string };
const limit = 100;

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
          <span className={styles.term} title="医嘱期限">
            {termLabel}
          </span>
        )}
        {sessions != null && <span>默认 {sessions} 次</span>}
      </div>
    </div>
  );
}

export default forwardRef<RelationsHandle, Props>(function TherapyOrderLinks(
  { initial, editable, onDirty },
  ref,
) {
  const [rows, setRows] = useState<Relation[]>(() =>
    initial.map((row) => ({
      ...row,
      _key: row.name || row._key || crypto.randomUUID(),
    })),
  );
  const [search, setSearch] = useState('');
  const [result, setResult] = useState<SearchResult>();
  const [attempt, setAttempt] = useState(0);
  const [replaceKey, setReplaceKey] = useState<string>();
  const input = useRef<InputRef>(null);
  const keyword = search.trim();
  const current = result?.keyword === keyword ? result : undefined;
  const selected = new Set(rows.map((row) => row.order_item));
  const replacing = rows.find((row) => row._key === replaceKey);
  const full = rows.length >= limit;

  useEffect(() => {
    if (!editable) return;
    let active = true;
    const timer = window.setTimeout(
      () => {
        links('order_item', keyword)
          .then((options) => {
            if (active) setResult({ keyword, options });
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

  function choose(option: Link) {
    if (!editable || selected.has(option.value) || (!replacing && full)) return;
    const identity = {
      order_item: option.value,
      item_name: option.item_name || option.label,
      order_term: option.order_term,
      default_sessions: option.default_sessions,
    };
    if (replacing) {
      setRows((currentRows) =>
        currentRows.map((row) =>
          row._key === replacing._key ? { ...row, ...identity } : row,
        ),
      );
      setReplaceKey(undefined);
    } else {
      const original = initial.find(
        (row) =>
          row.order_item === option.value &&
          row.name &&
          !rows.some((currentRow) => currentRow.name === row.name),
      );
      const row = {
        ...identity,
        name: original?.name,
        _key: original?.name || crypto.randomUUID(),
      };
      setRows((currentRows) => [...currentRows, row]);
    }
    onDirty();
  }
  function remove(row: Relation) {
    setRows((currentRows) =>
      currentRows.filter((entry) => entry._key !== row._key),
    );
    if (replaceKey === row._key) setReplaceKey(undefined);
    onDirty();
  }
  function beginReplace(row: Relation) {
    setReplaceKey(row._key);
    setSearch('');
    input.current?.focus();
  }
  return (
    <div className={styles.orderLinkWorkbench} data-editable={editable}>
      {editable && (
        <section aria-label="可选医嘱项目" className={styles.pane}>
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
                <div className={styles.replaceHint}>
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
                onChange={(event) => setSearch(event.target.value)}
              />
            </div>
            {!current ? (
              <div className={styles.loading}>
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
            ) : current.options.length ? (
              <ul className={styles.options}>
                {current.options.map((option) => {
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
                        disabled={added || (full && !replacing)}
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
                  keyword ? '未找到匹配的医嘱项目' : '暂无可选医嘱项目'
                }
              />
            )}
          </ProCard>
        </section>
      )}
      <section aria-label="已关联医嘱项目" className={styles.pane}>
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
          {rows.length ? (
            <ol className={styles.options}>
              {rows.map((row, index) => {
                const label = row.item_name || row.order_item;
                return (
                  <li
                    key={row._key}
                    className={styles.chosen}
                    data-replacing={replacing?._key === row._key}
                  >
                    <span aria-hidden className={styles.index}>
                      {index + 1}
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
          ) : (
            <div className={styles.emptySelected}>
              <span className={styles.emptyIcon}>
                <LinkOutlined aria-hidden />
              </span>
              <strong>尚未关联医嘱项目</strong>
              {editable && <span>在可选清单中点击「添加」</span>}
            </div>
          )}
          {editable && (
            <p className={styles.saveNote}>
              {full && '已达到 100 项上限。'}关联调整在保存治疗项目后生效。
            </p>
          )}
        </ProCard>
      </section>
    </div>
  );
});
