import { useLocation } from '@umijs/max';
import { App } from 'antd';
import { NativeDepartment } from '../workbench/NativeDepartment';
import { NativeMessages } from '../workbench/NativeMessages';
import { NativePersonal } from '../workbench/NativePersonal';

export default function WorkbenchCenter() {
  const location = useLocation();
  return (
    <App>
      {location.pathname.replace(/\/$/, '') === '/01/01' ? (
        <NativePersonal />
      ) : location.pathname.replace(/\/$/, '') === '/01/03' ? (
        <NativeMessages />
      ) : (
        <NativeDepartment />
      )}
    </App>
  );
}
