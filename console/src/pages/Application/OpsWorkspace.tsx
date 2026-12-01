import {
  type ParamsType,
  ProCard,
  ProTable,
  type ProTableProps,
} from '@ant-design/pro-components';
import {
  Empty,
  type FormInstance,
  type FormProps,
  Segmented,
  Steps,
} from 'antd';
import { type ReactNode, useEffect, useRef, useState } from 'react';
import styles from './OpsWorkspace.module.css';

export function OpsFilter({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: { label: string; value: string }[];
  onChange: (value: string) => void;
}) {
  return (
    <div className={styles.filter}>
      <Segmented
        aria-label={label}
        value={value}
        options={options}
        onChange={onChange}
      />
    </div>
  );
}
export const activeFilters = [
  { label: '全部状态', value: 'all' },
  { label: '启用', value: '1' },
  { label: '停用', value: '0' },
];

export function OpsSection({
  title,
  children,
  columns = 1,
}: {
  title: string;
  children: ReactNode;
  columns?: 1 | 2;
}) {
  return (
    <ProCard
      variant="outlined"
      size="small"
      title={title}
      className={styles.section}
    >
      <div className={columns === 2 ? styles.fields : styles.stack}>
        {children}
      </div>
    </ProCard>
  );
}

export function revealOpsField(
  form: FormInstance,
  failure: Parameters<NonNullable<FormProps['onFinishFailed']>>[0],
  reveal: (field: string) => void,
) {
  const field = failure.errorFields[0]?.name;
  if (!field?.length) return;
  reveal(String(field[0]));
  requestAnimationFrame(() =>
    form.scrollToField(field, { block: 'center', focus: true }),
  );
}

export function OpsScope({
  company,
  department,
}: {
  company: string;
  department?: string;
}) {
  return (
    <dl className={styles.scope}>
      <div>
        <dt>机构</dt>
        <dd>{company}</dd>
      </div>
      {department && (
        <div>
          <dt>医疗科室</dt>
          <dd>{department}</dd>
        </div>
      )}
    </dl>
  );
}
export function OpsReview({ children }: { children: ReactNode }) {
  const region = useRef<HTMLElement>(null);
  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      region.current?.focus({ preventScroll: true });
      region.current?.scrollIntoView({ block: 'start' });
    });
    return () => cancelAnimationFrame(frame);
  }, []);
  return (
    <section
      aria-label="本次操作预览"
      tabIndex={-1}
      ref={region}
      className={styles.review}
    >
      {children}
    </section>
  );
}

function useCompactWidth<ElementType extends HTMLElement>() {
  const elementRef = useRef<ElementType>(null);
  const [compact, setCompact] = useState(false);
  useEffect(() => {
    const element = elementRef.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) =>
      setCompact(entry.borderBoxSize[0].inlineSize <= 680),
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return [elementRef, compact] as const;
}

function responsiveColumns<Row extends object>(
  columns: ProTableProps<Row, ParamsType>['columns'],
  compact: boolean,
) {
  return columns?.map((column) => ({
    ...column,
    fixed: compact ? undefined : column.fixed,
    onCell: (...args: Parameters<NonNullable<typeof column.onCell>>) => ({
      ...column.onCell?.(...args),
      className: styles.cell,
      'data-field': typeof column.title === 'string' ? column.title : undefined,
    }),
  }));
}

export function OpsDetailTable<Row extends object>(
  props: ProTableProps<Row, ParamsType>,
) {
  const [container, compact] = useCompactWidth<HTMLDivElement>();
  return (
    <div ref={container} className={styles.detailTable}>
      <ProTable<Row>
        {...props}
        columns={responsiveColumns(props.columns, compact)}
        scroll={compact ? undefined : props.scroll}
      />
    </div>
  );
}

type DirectoryProps<Row extends object> = ProTableProps<Row, ParamsType> & {
  heading: string;
  icon: ReactNode;
  primaryAction?: ReactNode;
  filters?: ReactNode;
  emptyMessage: string;
  failed?: boolean;
};
export function OpsDirectory<Row extends object>({
  heading,
  icon,
  primaryAction,
  filters,
  emptyMessage,
  failed,
  pagination,
  columns,
  search,
  ...rest
}: DirectoryProps<Row>) {
  const [header, compact] = useCompactWidth<HTMLElement>();
  return (
    <ProCard
      variant="outlined"
      className={styles.directory}
      styles={{ body: { padding: 0 } }}
    >
      <header ref={header} className={styles.header}>
        <div className={styles.title}>
          <span className={styles.icon} aria-hidden="true">
            {icon}
          </span>
          <h2>{heading}</h2>
        </div>
        {primaryAction && <div className={styles.actions}>{primaryAction}</div>}
      </header>
      {filters}
      <ProTable<Row>
        {...rest}
        scroll={compact ? undefined : rest.scroll}
        columns={responsiveColumns(columns, compact)}
        cardProps={false}
        size="middle"
        search={
          search === false
            ? false
            : { labelWidth: 'auto', defaultCollapsed: true, ...search }
        }
        pagination={
          pagination === false
            ? false
            : {
                defaultPageSize: 20,
                showSizeChanger: true,
                showTotal: (total) => `共 ${total} 条`,
                ...pagination,
                ...(compact ? { simple: true, showSizeChanger: false } : {}),
              }
        }
        locale={{
          emptyText: (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={failed ? '查询未完成，请重新加载' : emptyMessage}
            />
          ),
        }}
      />
    </ProCard>
  );
}

export function OpsIdentity({
  name,
  detail,
  onOpen,
}: {
  name: string;
  detail?: string;
  onOpen?: () => void;
}) {
  return (
    <div className={styles.identity}>
      {onOpen ? (
        <button type="button" onClick={onOpen}>
          {name}
        </button>
      ) : (
        <strong>{name}</strong>
      )}
      {detail && <small>{detail}</small>}
    </div>
  );
}
export function OpsReviewSteps({ preview }: { preview: boolean }) {
  return (
    <Steps
      className={styles.steps}
      size="small"
      responsive={false}
      current={preview ? 1 : 0}
      items={[{ title: '填写变更' }, { title: '核对预览' }]}
    />
  );
}
