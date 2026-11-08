import { useLocation } from '@umijs/max';
import { App, Skeleton } from 'antd';
import { lazy, Suspense } from 'react';
import { NativePersonal } from '../workbench/NativePersonal';
import { NativeMessages } from '../workbench/NativeMessages';

const LegacyWorkspace = lazy(() => import('../workbench/LegacyWorkspace'));

export default function WorkbenchCenter() {
  const location = useLocation();
  return (
    <App>
      {location.pathname.replace(/\/$/, '') === '/01/01' ? (
        <NativePersonal />
      ) : location.pathname.replace(/\/$/, '') === '/01/03' ? (
        <NativeMessages />
      ) : (
        <Suspense fallback={<Skeleton active />}>
          <LegacyWorkspace />
        </Suspense>
      )}
    </App>
  );
}
