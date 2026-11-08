import { ConfigProvider } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import dayjs from 'dayjs';
import 'dayjs/locale/zh-cn';
import type React from 'react';
import { api } from './services/api';
import type { Bootstrap } from './services/types';

dayjs.locale('zh-cn');

export async function getInitialState(): Promise<Bootstrap | undefined> {
  if (
    [
      '/rehab/document-sign',
      '/rehab/vr-prepare',
      '/rehab/checkin-terminal',
      '/rehab/waiting-display',
      '/rehab/my-visit',
      '/rehab/my-education',
    ].includes(window.location.pathname.replace(/\/$/, ''))
  )
    return undefined;
  return api<Bootstrap>('workbench_v15_api.bootstrap');
}

export function rootContainer(container: React.ReactNode) {
  return (
    <ConfigProvider locale={zhCN}>
      {container}
    </ConfigProvider>
  );
}
