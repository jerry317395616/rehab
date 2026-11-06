import { useRemote } from '../patient/shared';
import { Checkin } from './Checkin';
import { Handover } from './Handover';
import { Nursing } from './Nursing';
import { Records } from './Records';
import { Schedule } from './Schedule';
import { C, type ClinicalContext, ContextSelector } from './shared';
import { Treatment } from './Treatment';
import '../clinical/clinical.css';

export function TreatmentModule(props: ClinicalContext & { menu: string }) {
  const options = useRemote(
    () =>
      C('options', {
        patient: props.patient,
        encounter: props.encounter === 'current' ? '' : props.encounter,
        episode: props.episode,
      }),
    [props.patient, props.encounter, props.episode],
  );
  const ctx = { ...props, options: options.data };
  return (
    <>
      <ContextSelector {...props} />
      {props.menu === '01' && <Schedule {...ctx} />}
      {props.menu === '02' && <Checkin {...ctx} />}
      {props.menu === '03' && <Treatment {...ctx} />}
      {props.menu === '04' && <Handover {...ctx} />}
      {props.menu === '05' && <Nursing {...ctx} />}
      {props.menu === '06' && <Records {...ctx} />}
    </>
  );
}
