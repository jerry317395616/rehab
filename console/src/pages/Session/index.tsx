import {
  AppstoreOutlined,
  SafetyCertificateOutlined,
  UserOutlined,
} from '@ant-design/icons';
import {
  PageContainer,
  ProCard,
  ProDescriptions,
} from '@ant-design/pro-components';
import { history, useModel } from '@umijs/max';
import { Avatar, Button, Empty, Input, Space, Tag } from 'antd';
import { useState } from 'react';
import styles from '../Apps/Desktop.module.css';

export default function Session() {
  const { initialState } = useModel('@@initialState');
  const user = initialState?.currentUser;
  const [query, setQuery] = useState('');
  if (!user) return null;
  const roles = user.roles.filter((role) =>
    role.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()),
  );
  return (
    <PageContainer
      title="当前账号"
      breadcrumbRender={false}
      extra={
        <Button
          icon={<AppstoreOutlined />}
          onClick={() => history.push('/apps')}
        >
          应用桌面
        </Button>
      }
    >
      <div className={styles.desktop}>
        <ProCard className={styles.profileCard}>
          <div className={styles.profile}>
            <Avatar
              size={52}
              shape="square"
              src={user.avatar}
              icon={<UserOutlined />}
            />
            <div>
              <h2>{user.name || user.userid}</h2>
              <span className={styles.secondary}>{user.site}</span>
            </div>
          </div>
          <ProDescriptions
            column={{ xs: 1, sm: 2 }}
            style={{ marginTop: 20 }}
            dataSource={user}
            columns={[
              { title: '登录账号', dataIndex: 'userid', copyable: true },
              { title: '邮箱', dataIndex: 'email', copyable: true },
            ]}
          />
        </ProCard>
        <ProCard
          className={styles.profileCard}
          title={
            <Space>
              <SafetyCertificateOutlined />
              已分配角色 <Tag>{user.roles.length}</Tag>
            </Space>
          }
        >
          {user.roles.length > 10 && (
            <Input.Search
              value={query}
              allowClear
              aria-label="搜索角色"
              placeholder="搜索角色"
              onChange={(e) => setQuery(e.target.value)}
              style={{ maxWidth: 320, marginBottom: 16 }}
            />
          )}
          {roles.length ? (
            <div className={styles.roleTags}>
              {roles.map((role) => (
                <Tag key={role}>{role}</Tag>
              ))}
            </div>
          ) : (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={query ? '没有匹配的角色' : '暂无已分配角色'}
            />
          )}
        </ProCard>
      </div>
    </PageContainer>
  );
}
