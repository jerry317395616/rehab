import { AppstoreOutlined, ArrowRightOutlined } from '@ant-design/icons';
import { PageContainer, ProCard } from '@ant-design/pro-components';
import { Link, useModel } from '@umijs/max';
import { Avatar, Button, Empty, Result } from 'antd';
import React, { useEffect, useState } from 'react';
import DesktopSearch from '@/components/DesktopSearch';
import {
  applicationRoute,
  type DesktopApp,
  filterApplications,
  getApplications,
  safeApplicationPath,
} from '@/services/rehab/apps';
import { statusOf } from '@/services/rehab/auth';
import styles from './Desktop.module.css';

function Applications({ userId }: { userId: string }) {
  const { query, setQuery } = useModel('desktop');
  const [apps, setApps] = useState<DesktopApp[]>([]);
  const [loading, setLoading] = useState(true);
  const [failure, setFailure] = useState<'403' | '500'>();
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    setQuery('');
  }, [userId, setQuery]);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setFailure(undefined);
    getApplications()
      .then((data) => {
        if (active) setApps(data);
      })
      .catch((error) => {
        if (!active) return;
        if (statusOf(error) === 401)
          window.dispatchEvent(new Event('rehab:session-expired'));
        else setFailure(statusOf(error) === 403 ? '403' : '500');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [attempt]);

  const visible = filterApplications(apps, query);
  return (
    <PageContainer
      title="应用桌面"
      breadcrumbRender={false}
      loading={
        loading ? { spinning: true, description: '正在读取可用应用' } : false
      }
    >
      <div className={styles.desktop}>
        {!loading &&
          (failure ? (
            <Result
              status={failure}
              title={
                failure === '403'
                  ? '当前账号无法读取应用列表'
                  : '暂时无法读取应用列表'
              }
              subTitle={
                failure === '403'
                  ? '请联系管理员核对应用授权。'
                  : '请检查网络后重试。'
              }
              extra={
                <Button
                  type="primary"
                  onClick={() => setAttempt((value) => value + 1)}
                >
                  重试
                </Button>
              }
            />
          ) : (
            <ProCard className={styles.launchpad}>
              <div className={styles.header}>
                <div>
                  <h2>可用应用</h2>
                  <span className={styles.secondary} aria-live="polite">
                    {query.trim()
                      ? `找到 ${visible.length} 个应用，共 ${apps.length} 个`
                      : `共 ${apps.length} 个应用`}
                  </span>
                </div>
                <div className={styles.search}>
                  <DesktopSearch />
                </div>
              </div>
              {visible.length ? (
                <ul className={styles.grid} aria-label="可用应用">
                  {visible.map((app) => {
                    const route = applicationRoute(app.name);
                    const title = app.title || app.name;
                    const tile = (
                      <ProCard
                        className={styles.tile}
                        styles={{ body: { padding: 18 } }}
                      >
                        <div className={styles.appRow}>
                          <Avatar
                            shape="square"
                            size={48}
                            src={safeApplicationPath(app.logo)}
                            icon={<AppstoreOutlined />}
                          />
                          <div className={styles.names}>
                            <strong>{title}</strong>
                            {title !== app.name && (
                              <span className={styles.secondary}>
                                {app.name}
                              </span>
                            )}
                            {!route && (
                              <span className={styles.secondary}>
                                应用标识无效
                              </span>
                            )}
                          </div>
                          {route && (
                            <ArrowRightOutlined
                              className={styles.arrow}
                              aria-hidden="true"
                            />
                          )}
                        </div>
                      </ProCard>
                    );
                    return (
                      <li key={app.name}>
                        {route ? (
                          <Link
                            className={styles.link}
                            to={route}
                            aria-label={`打开${title}`}
                          >
                            {tile}
                          </Link>
                        ) : (
                          tile
                        )}
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <Empty
                  className={styles.empty}
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                  description={
                    apps.length
                      ? '没有匹配的应用'
                      : '当前账号暂无可用应用，请联系管理员。'
                  }
                >
                  {apps.length > 0 && (
                    <Button onClick={() => setQuery('')}>清除搜索</Button>
                  )}
                </Empty>
              )}
            </ProCard>
          ))}
      </div>
    </PageContainer>
  );
}

export default function ApplicationDesktop() {
  const { initialState } = useModel('@@initialState');
  const userId = initialState?.currentUser?.userid || '';
  if (!userId) return null;
  return <Applications key={userId} userId={userId} />;
}
