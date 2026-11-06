import { Navigate, useModel } from '@umijs/max';
import { Button, Result } from 'antd';
import { navigation } from '../components/navigation';

export default function Home() {
  const { initialState } = useModel('@@initialState');
  const firstMenu = initialState && navigation(initialState)[0]?.routes[0]?.path;
  if (firstMenu) return <Navigate replace to={firstMenu} />;
  return (
    <Result
      status="403"
      title="当前账号暂无可见的康复系统菜单"
      extra={<Button href="/desk">返回医院桌面</Button>}
    />
  );
}
