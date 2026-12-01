import {
  AccountBookOutlined,
  ApartmentOutlined,
  CalendarOutlined,
  DesktopOutlined,
  EditOutlined,
  HeartOutlined,
  LockOutlined,
  MedicineBoxOutlined,
  MoreOutlined,
  SafetyCertificateOutlined,
  SlidersOutlined,
  TeamOutlined,
  UserOutlined,
} from '@ant-design/icons';
import { Badge, Button, Dropdown, Tag } from 'antd';
import type { RoleAction } from './RoleActionModal';
import styles from './RoleDirectory.module.css';
import type { ManagedRoleRow } from './service';

const identities = new Map([
  ['康复系统管理员', { icon: SafetyCertificateOutlined, tone: 'teal' }],
  ['康复科负责人', { icon: ApartmentOutlined, tone: 'violet' }],
  ['Rehab Physician', { icon: MedicineBoxOutlined, tone: 'blue' }],
  ['Rehab Therapist', { icon: HeartOutlined, tone: 'teal' }],
  ['登记与预约员', { icon: CalendarOutlined, tone: 'amber' }],
  ['Rehab Billing Clerk', { icon: AccountBookOutlined, tone: 'blue' }],
]);

export function RoleIcon({ name }: { name: string }) {
  const { icon: Icon, tone } = identities.get(name) ?? {
    icon: TeamOutlined,
    tone: 'neutral',
  };
  return (
    <span aria-hidden="true" className={styles.icon} data-tone={tone}>
      <Icon />
    </span>
  );
}

export default function RoleCard({
  row,
  onView,
  onPermissions,
  onEdit,
  onAction,
}: {
  row: ManagedRoleRow;
  onView: () => void;
  onPermissions?: () => void;
  onEdit: () => void;
  onAction: (action: RoleAction) => void;
}) {
  const actions = [
    ...(row.can_edit
      ? [
          {
            key: 'edit',
            label: '编辑角色',
            icon: <EditOutlined aria-hidden="true" />,
            onClick: onEdit,
          },
        ]
      : []),
    ...(row.can_rename
      ? [
          {
            key: 'rename',
            label: '重命名',
            onClick: () => onAction({ kind: 'rename', role: row.name }),
          },
        ]
      : []),
    ...(row.can_delete
      ? [
          {
            key: 'delete',
            label: '删除角色',
            danger: true,
            onClick: () => onAction({ kind: 'delete', role: row.name }),
          },
        ]
      : []),
  ];
  return (
    <article className={styles.card} aria-label={row.label}>
      <div className={styles.cardTop}>
        <RoleIcon name={row.name} />
        <Badge
          status={row.disabled ? 'default' : 'success'}
          text={row.disabled ? '停用' : '启用'}
        />
      </div>
      <div className={styles.identity}>
        <h3>
          <button type="button" onClick={onView}>
            {row.label}
          </button>
        </h3>
        {row.label !== row.name && <small>{row.name}</small>}
        {(row.self_protected || row.is_reserved) && (
          <div className={styles.tags}>
            {row.self_protected && <Tag icon={<UserOutlined />}>本人在用</Tag>}
            {row.is_reserved && <Tag icon={<LockOutlined />}>系统保留</Tag>}
          </div>
        )}
      </div>
      <dl className={styles.facts}>
        <div>
          <dt>
            <DesktopOutlined /> 桌面访问
          </dt>
          <dd>{row.desk_access ? '允许' : '不允许'}</dd>
        </div>
        <div>
          <dt>最近修改</dt>
          <dd title={row.modified}>{row.modified.slice(0, 10)}</dd>
        </div>
      </dl>
      <div className={styles.cardFooter}>
        {onPermissions && (
          <Button
            color="primary"
            variant="filled"
            icon={<SlidersOutlined aria-hidden="true" />}
            onClick={onPermissions}
          >
            业务权限
          </Button>
        )}
        <Button type="text" onClick={onView}>
          查看详情
        </Button>
        {actions.length > 0 && (
          <Dropdown
            menu={{ items: actions }}
            trigger={['click']}
            placement="bottomRight"
          >
            <Button
              className={styles.more}
              type="text"
              icon={<MoreOutlined />}
              aria-label={`更多操作 · ${row.label}`}
            />
          </Dropdown>
        )}
      </div>
    </article>
  );
}
