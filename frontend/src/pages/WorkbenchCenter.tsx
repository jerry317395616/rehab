import { useLocation } from '@umijs/max';
import { App, Skeleton } from 'antd';
import { lazy, Suspense } from 'react';
import { NativePersonal } from '../workbench/NativePersonal';

const LegacyWorkspace = lazy(() => import('../workbench/LegacyWorkspace'));

export default function WorkbenchCenter() {
  const location = useLocation();
  return (
    <App>
      {location.pathname.replace(/\/$/, '') === '/01/01' ? (
        <NativePersonal />
      ) : (
        <Suspense fallback={<Skeleton active />}>
          <LegacyWorkspace />
        </Suspense>
      )}
    </App>
  );
}
