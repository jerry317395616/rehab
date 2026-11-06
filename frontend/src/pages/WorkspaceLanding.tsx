import { Navigate, useModel } from '@umijs/max';
import { Result, Skeleton } from 'antd';
import { useEffect } from 'react';
import { navigation } from '../components/navigation';
import type { Bootstrap } from '../services/types';

export default function WorkspaceLanding() {
  const { initialState, loading, error } = useModel('@@initialState');
  const first = initialState && navigation(initialState as Bootstrap)[0]?.routes[0]?.path;
  const desk = first?.startsWith('/desk/') ? first : undefined;
  useEffect(() => {
    if (desk && !loading && !error) window.location.replace(desk);
  }, [desk, loading, error]);
  if (loading) return <Skeleton active />;
  if (!initialState || error) return <Result status="error" title="未能打开康复平台" extra={<a href="/rehab/">重新加载</a>} />;
  if (desk) return <Skeleton active />;
  return first ? <Navigate replace to={first} /> : <Result status="403" title="当前账号未获工作区授权" extra={<a href="/desk">返回医院桌面</a>} />;
}
