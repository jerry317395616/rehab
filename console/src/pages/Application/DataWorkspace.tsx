import { ProCard } from '@ant-design/pro-components';
import type { ReactNode } from 'react';
import styles from './DataWorkspace.module.css';

export { styles as dataStyles };

export function DataTitle({
  icon,
  children,
  count,
}: {
  icon: ReactNode;
  children: ReactNode;
  count?: number;
}) {
  return (
    <span className={styles.title}>
      <span aria-hidden className={styles.symbol}>
        {icon}
      </span>
      {children}
      {count !== undefined && <span className={styles.count}>{count}</span>}
    </span>
  );
}

export function DataSection({
  title,
  icon,
  children,
  extra,
}: {
  title: string;
  icon: ReactNode;
  children: ReactNode;
  extra?: ReactNode;
}) {
  return (
    <ProCard
      className={styles.panel}
      size="small"
      title={<DataTitle icon={icon}>{title}</DataTitle>}
      extra={extra}
      variant="outlined"
    >
      {children}
    </ProCard>
  );
}

export function RecordLabel({
  name,
  detail,
}: {
  name: ReactNode;
  detail?: ReactNode;
}) {
  return (
    <span className={styles.record}>
      <strong>{name}</strong>
      {detail && <small>{detail}</small>}
    </span>
  );
}
