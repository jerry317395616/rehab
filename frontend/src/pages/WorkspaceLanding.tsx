import { Navigate, useModel } from '@umijs/max';
import { Result, Skeleton } from 'antd';
import { navigation } from '../components/navigation';
import type { Bootstrap } from '../services/types';

export default function WorkspaceLanding() {
  const { initialState, loading, error } = useModel('@@initialState');
  if (loading) return <Skeleton active />;
  if (!initialState || error) return <Result status="error" title="未能打开康复平台" extra={<a href="/rehab/">重新加载</a>} />;
  const first = navigation(initialState as Bootstrap)[0]?.routes[0]?.path;
  return first ? <Navigate replace to={first} /> : <Result status="403" title="当前账号未获工作区授权" extra={<a href="/desk">返回医院桌面</a>} />;
}
