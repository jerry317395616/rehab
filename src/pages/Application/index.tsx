import { AppstoreOutlined, UserOutlined } from '@ant-design/icons';
import { PageContainer, ProLayout } from '@ant-design/pro-components';
import { history, Link, useLocation, useModel, useParams } from '@umijs/max';
import { Avatar, Button, Card, Empty, Grid, Result } from 'antd';
import React, { useEffect, useState } from 'react';
import { AvatarDropdown } from '@/components/RightContent/AvatarDropdown';
import {
  type ApplicationContext,
  getApplication,
  moduleRoute,
  safeApplicationPath,
} from '@/services/rehab/apps';
import { type RehabUser, statusOf } from '@/services/rehab/auth';
import { localRoute } from '@/services/rehab/session';
import defaultSettings from '../../../config/defaultSettings';

function Application({ appName, user }: { appName: string; user: RehabUser }) {
  const { moduleName } = useParams<{ moduleName?: string }>();
  const location = useLocation();
  const screens = Grid.useBreakpoint();
  const [data, setData] = useState<ApplicationContext>();
  const [loading, setLoading] = useState(true);
  const [failure, setFailure] = useState<'403' | '500'>();
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setData(undefined);
    setFailure(undefined);
    getApplication(appName)
      .then((result) => {
        if (active) setData(result);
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
  }, [appName, attempt]);

  useEffect(() => {
    if (!moduleName && data?.supported && data.modules.length)
      history.replace(moduleRoute(appName, data.modules[0].name));
  }, [data, appName, moduleName]);

  const selected = data?.modules.find((module) => module.name === moduleName);
  const deniedModule = Boolean(moduleName && data && !selected);
  const back = (
    <Button
      aria-label="返回应用桌面"
      title="返回应用桌面"
      icon={<AppstoreOutlined />}
      onClick={() => history.push('/apps')}
    >
      {screens.md ? '返回应用桌面' : null}
    </Button>
  );
  // ProLayout retains measured action width; reset it when the header changes shape.
  return (
    <ProLayout
      key={screens.md ? 'desktop' : 'mobile'}
      {...defaultSettings}
      title={data?.app.title || '应用'}
      logo={safeApplicationPath(data?.app.logo) || defaultSettings.logo}
      layout="mix"
      splitMenus={false}
      menu={{ locale: false }}
      menuRender={data?.modules.length ? undefined : false}
      menuProps={{ 'aria-label': '应用模块' }}
      location={{ pathname: localRoute(location.pathname) }}
      route={{
        routes: (data?.modules || []).map((module) => ({
          path: moduleRoute(appName, module.name),
          name: module.title,
          icon: <AppstoreOutlined />,
        })),
      }}
      menuItemRender={(item, dom) => (
        <Link
          to={item.path || '/apps'}
          aria-label={item.name}
          onClick={() => {
            if (item.isMobile) item.onClick?.();
          }}
        >
          {dom}
        </Link>
      )}
      onMenuHeaderClick={() => history.push('/apps')}
      actionsRender={() => [
        <React.Fragment key="apps">{back}</React.Fragment>,
        !screens.md ? (
          <AvatarDropdown key="account">
            <Button
              type="text"
              aria-label="账号菜单"
              title="账号菜单"
              icon={
                <Avatar size={24} src={user.avatar} icon={<UserOutlined />} />
              }
            />
          </AvatarDropdown>
        ) : null,
      ]}
      avatarProps={
        screens.md
          ? {
              src: user.avatar,
              icon: <UserOutlined />,
              title: user.name,
              render: (_, dom) => <AvatarDropdown>{dom}</AvatarDropdown>,
            }
          : false
      }
      pageTitleRender={() =>
        `${selected?.title || data?.app.title || '应用'} - 工作台`
      }
      style={{ minHeight: '100vh' }}
    >
      <PageContainer
        title={
          <h1 style={{ margin: 0, font: 'inherit' }}>
            {selected?.title || data?.app.title || '应用'}
          </h1>
        }
        breadcrumbRender={false}
        loading={
          loading ? { spinning: true, description: '正在读取应用模块' } : false
        }
      >
        {!loading &&
          (failure || deniedModule ? (
            <Result
              status={failure || '403'}
              title={
                failure === '500'
                  ? '暂时无法读取应用模块'
                  : deniedModule
                    ? '当前账号无法访问该模块'
                    : '当前账号无法访问该应用'
              }
              subTitle={
                failure === '500'
                  ? '请检查网络后重试。'
                  : '请联系管理员核对授权。'
              }
              extra={
                failure === '500' ? (
                  <Button
                    type="primary"
                    onClick={() => setAttempt((value) => value + 1)}
                  >
                    重试
                  </Button>
                ) : (
                  back
                )
              }
            />
          ) : (
            <Card>
              <Empty
                description={
                  !data?.supported
                    ? '该应用的新前端暂未开发'
                    : !data.modules.length
                      ? '当前账号没有可用模块，请联系管理员。'
                      : '本模块内容暂未开发'
                }
              />
            </Card>
          ))}
      </PageContainer>
    </ProLayout>
  );
}

export default function ApplicationPage() {
  const { appName = '' } = useParams<{ appName: string }>();
  const { initialState } = useModel('@@initialState');
  const user = initialState?.currentUser;
  if (!user) return null;
  return (
    <Application
      key={`${user.userid}:${appName}`}
      appName={appName}
      user={user}
    />
  );
}
