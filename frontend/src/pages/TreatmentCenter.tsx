import { useLocation } from '@umijs/max';
import { App, Skeleton } from 'antd';
import { lazy, Suspense } from 'react';
import { NativeNursing } from '../treatment/NativeNursing';

const LegacyTreatment = lazy(() =>
  import('./PatientCenter').then((module) => ({ default: module.HospitalWorkspace })),
);
export default function TreatmentCenter() {
  const location = useLocation();
  return (
    <App>
      {location.pathname.replace(/\/$/, '') === '/04/05' ? (
        <NativeNursing />
      ) : (
        <Suspense fallback={<Skeleton active />}>
          <LegacyTreatment section="04" />
        </Suspense>
      )}
    </App>
  );
}
