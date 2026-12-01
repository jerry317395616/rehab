import { App } from 'antd';

export default function useConfirmFormClose() {
  const { modal } = App.useApp();
  return (changed: boolean, title: string, close: () => void) => {
    if (!changed) {
      close();
      return;
    }
    modal.confirm({
      title,
      okText: '放弃修改',
      cancelText: '继续编辑',
      onOk: close,
    });
  };
}
