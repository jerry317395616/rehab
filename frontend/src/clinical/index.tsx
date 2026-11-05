import { useRemote } from '../patient/shared';
import { Assessment } from './Assessment';
import { MDT } from './MDT';
import { Orders } from './Orders';
import { Paths } from './Paths';
import { Plans } from './Plans';
import { Reports } from './Reports';
import { C, type ClinicalContext, ContextSelector } from './shared';
import './clinical.css';

export function ClinicalModule(props: ClinicalContext & { menu: string }) {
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
      {props.menu === '01' && <Assessment {...ctx} />} {props.menu === '02' && <Reports {...ctx} />}{' '}
      {props.menu === '03' && <Plans {...ctx} />} {props.menu === '04' && <Orders {...ctx} />}{' '}
      {props.menu === '05' && <Paths {...ctx} />} {props.menu === '06' && <MDT {...ctx} />}
    </>
  );
}
