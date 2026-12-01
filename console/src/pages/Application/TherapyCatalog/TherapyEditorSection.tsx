import { ProCard } from '@ant-design/pro-components';
import { Row } from 'antd';
import { Children, type ReactNode } from 'react';
import styles from './TherapyEditor.module.css';

export default function TherapyEditorSection({
  title,
  icon,
  children,
}: {
  title: string;
  icon: ReactNode;
  children: ReactNode;
}) {
  if (!Children.toArray(children).length) return null;
  return (
    <ProCard
      className={styles.card}
      title={
        <div className={styles.sectionHeading}>
          <span aria-hidden className={styles.sectionIcon}>
            {icon}
          </span>
          <h3>{title}</h3>
        </div>
      }
    >
      <Row gutter={[18, 14]}>{children}</Row>
    </ProCard>
  );
}
