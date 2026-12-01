import {
  ApartmentOutlined,
  FolderOpenOutlined,
  TeamOutlined,
} from '@ant-design/icons';
import {
  ProCard,
  ProFormRadio,
  ProFormSegmented,
  ProFormText,
} from '@ant-design/pro-components';
import type { ReactNode } from 'react';
import FormSectionNav from '../FormSectionNav';
import styles from './DepartmentCreateForm.module.css';
import type { DepartmentField } from './service';

const types = [
  {
    value: 0,
    title: '普通部门',
    detail: '用于具体业务，不设下级部门',
    icon: <TeamOutlined />,
  },
  {
    value: 1,
    title: '分组部门',
    detail: '用于组织分层，可以添加下级',
    icon: <FolderOpenOutlined />,
  },
].map(({ value, title, detail, icon }) => ({
  value,
  label: (
    <span className={styles.typeLabel}>
      <strong>
        <span aria-hidden="true">{icon}</span>
        {title}
      </strong>
      <small>{detail}</small>
    </span>
  ),
}));

export default function DepartmentCreateFields({
  fields,
  children,
}: {
  fields: DepartmentField[];
  children: ReactNode;
}) {
  return (
    <div className={styles.cards}>
      <FormSectionNav sections={['部门资料', '组织归属']} />
      <ProCard
        className={styles.card}
        data-form-section="部门资料"
        tabIndex={-1}
        title={
          <h3 className={styles.heading}>
            <TeamOutlined aria-hidden="true" />
            部门资料
          </h3>
        }
      >
        <ProFormText
          name="department_name"
          label="部门名称"
          placeholder="例如：康复治疗部"
          rules={[
            { required: true, whitespace: true, message: '请输入部门名称' },
          ]}
          fieldProps={{
            maxLength: 140,
            autoComplete: 'off',
            'aria-label': '部门名称',
          }}
        />
        {fields.includes('is_group') && (
          <ProFormRadio.Group
            name="is_group"
            label="部门类型"
            fieldProps={{ className: styles.types, 'aria-label': '部门类型' }}
            options={types}
          />
        )}
      </ProCard>
      <ProCard
        className={styles.card}
        data-form-section="组织归属"
        tabIndex={-1}
        title={
          <h3 className={styles.heading}>
            <ApartmentOutlined aria-hidden="true" />
            组织归属
          </h3>
        }
      >
        <div className={styles.placement}>{children}</div>
      </ProCard>
      {fields.includes('disabled') && (
        <div className={styles.status}>
          <span className={styles.statusHeading}>创建时状态</span>
          <ProFormSegmented
            name="disabled"
            fieldProps={{
              'aria-label': '创建时状态',
              options: [
                { label: '启用', value: 0 },
                { label: '停用', value: 1 },
              ],
            }}
          />
        </div>
      )}
    </div>
  );
}
