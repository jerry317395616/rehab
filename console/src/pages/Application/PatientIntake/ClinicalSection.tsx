import { AuditOutlined, FormOutlined } from '@ant-design/icons';
import { ProCard } from '@ant-design/pro-components';
import { Col, Row } from 'antd';
import { type ReactNode, useEffect, useRef } from 'react';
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

export function ClinicalFormGroup({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <Col span={24} className={styles.formGroup}>
      <ClinicalSection title={title} icon={<FormOutlined />}>
        <Row gutter={[16, 0]}>{children}</Row>
      </ClinicalSection>
    </Col>
  );
}

export function ClinicalPreview({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  const container = useRef<HTMLElement>(null);
  useEffect(() => {
    container.current?.focus({ preventScroll: true });
    container.current?.scrollIntoView({ block: 'start' });
  }, []);
  return (
    <section
      ref={container}
      aria-label={title}
      tabIndex={-1}
      className={styles.reviewPanel}
    >
      <ClinicalSection title={title} icon={<AuditOutlined />}>
        {children}
      </ClinicalSection>
    </section>
  );
}
