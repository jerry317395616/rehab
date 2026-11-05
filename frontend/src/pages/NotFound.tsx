import { Button, Result } from 'antd';
export default function NotFound() {
  return (
    <Result
      status="404"
      title="页面不存在"
      subTitle="请从系统管理菜单进入对应功能。"
      extra={
        <Button href="/rehab/12/01" type="primary">
          返回组织与人员
        </Button>
      }
    />
  );
}
