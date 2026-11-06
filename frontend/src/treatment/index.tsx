import { useLocation, useModel } from '@umijs/max';
import { Alert } from 'antd';
import { useRemote } from '../patient/shared';
import type { Bootstrap } from '../services/types';
import { Checkin } from './Checkin';
import { Handover } from './Handover';
import { Nursing } from './Nursing';
import { Records } from './Records';
import { Schedule } from './Schedule';
import { C, type ClinicalContext, ContextSelector } from './shared';
import { Treatment } from './Treatment';
import { AssessmentHandoff } from '../workbench/Personal';
import '../clinical/clinical.css';

export function TreatmentModule(props: ClinicalContext & { menu: string }) {
  const { initialState } = useModel('@@initialState');
  const boot = initialState as Bootstrap;
  const location = useLocation();
  const assessmentTransfer = new URLSearchParams(location.search).get('assessment_transfer');
  const options = useRemote(
    () =>
      C('options', {
        patient: props.patient,
        encounter: props.encounter === 'current' ? '' : props.encounter,
        episode: props.episode,
      }),
    [props.patient, props.encounter, props.episode],
  );
  const ctx = { ...props, options: options.data || { date: boot?.date, timezone: boot?.timezone } };
  if (props.menu === '04' && assessmentTransfer) return <AssessmentHandoff name={assessmentTransfer} user={boot.user} standalone />;
  return (
    <>
      <ContextSelector {...props} />
      {options.error && <Alert type="error" showIcon title={options.error} />}
      {props.menu === '01' && <Schedule {...ctx} />}
      {props.menu === '02' && <Checkin {...ctx} />}
      {props.menu === '03' && <Treatment {...ctx} />}
      {props.menu === '04' && <Handover {...ctx} />}
      {props.menu === '05' && <Nursing {...ctx} />}
      {props.menu === '06' && <Records {...ctx} />}
    </>
  );
}
