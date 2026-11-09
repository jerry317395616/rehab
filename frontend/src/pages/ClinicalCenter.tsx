import { useLocation } from '@umijs/max';
import { App, Skeleton } from 'antd';
import { lazy, Suspense } from 'react';
import { NativeAssessment } from '../clinical/NativeAssessment';

const LegacyClinical = lazy(() =>
  import('./PatientCenter').then((module) => ({ default: module.HospitalWorkspace })),
);

export default function ClinicalCenter() {
  const location = useLocation();
  return (
    <App>
      {location.pathname.replace(/\/$/, '') === '/03/01' ? (
        <NativeAssessment />
      ) : (
        <Suspense fallback={<Skeleton active />}>
          <LegacyClinical section="03" />
        </Suspense>
      )}
    </App>
  );
}
