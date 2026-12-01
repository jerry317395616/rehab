import { ProCard, type ProColumns } from '@ant-design/pro-components';
import type { ReactNode } from 'react';
import styles from './DirectoryPane.module.css';

export function DirectoryPane({
  icon,
  title,
  detail,
  actions,
  children,
}: {
  icon: ReactNode;
  title: string;
  detail?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <ProCard className={styles.pane}>
      <div className={styles.bar}>
        <div className={styles.identity}>
          <span className={styles.icon} aria-hidden="true">
            {icon}
          </span>
          <div>
            <h2>{title}</h2>
            {detail != null && <div className={styles.detail}>{detail}</div>}
          </div>
        </div>
        {actions && <div className={styles.actions}>{actions}</div>}
      </div>
      {children && <div className={styles.filters}>{children}</div>}
    </ProCard>
  );
}

export function StaffName({ name, detail }: { name: string; detail?: string }) {
  return (
    <div className={styles.identity}>
      <span className={styles.monogram} aria-hidden="true">
        {Array.from(name.trim())[0] || '·'}
      </span>
      <div>
        <strong>{name}</strong>
        {detail && <div className={styles.detail}>{detail}</div>}
      </div>
    </div>
  );
}

export function staffColumns<T extends Record<string, unknown>>(
  columns: ProColumns<T>[],
): ProColumns<T>[] {
  return columns.map((column) => ({
    ...column,
    onCell: () => ({
      'data-label': typeof column.title === 'string' ? column.title : undefined,
      className: styles.cell,
    }),
  }));
}
