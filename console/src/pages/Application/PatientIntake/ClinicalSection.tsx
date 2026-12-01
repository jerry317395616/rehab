import { ProCard } from '@ant-design/pro-components';
import type { ReactNode } from 'react';
import styles from './clinical.module.css';

export function ClinicalTitle({
  icon,
  children,
}: {
  icon: ReactNode;
  children: ReactNode;
}) {
  return (
    <span className={styles.title}>
      <span aria-hidden="true" className={styles.icon}>
        {icon}
      </span>
      <span>{children}</span>
    </span>
  );
}

export function ClinicalSection({
  icon,
  title,
  extra,
  children,
}: {
  icon: ReactNode;
  title: ReactNode;
  extra?: ReactNode;
  children: ReactNode;
}) {
  return (
    <ProCard
      variant="outlined"
      size="small"
      className={styles.section}
      title={<ClinicalTitle icon={icon}>{title}</ClinicalTitle>}
      extra={extra}
    >
      {children}
    </ProCard>
  );
}
