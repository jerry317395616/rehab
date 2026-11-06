import { App } from 'antd';
import { HospitalWorkspace } from './PatientCenter';
import '../documents/workspace.css';

export default function DocumentCenter() {
  return (
    <App>
      <HospitalWorkspace section="07" />
    </App>
  );
}
