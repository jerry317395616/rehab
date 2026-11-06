import { useRemote } from '../patient/shared';
import { Documents } from './Documents';
import { Metrics } from './Metrics';
import { Quality } from './Quality';
import { Rectification } from './Rectification';
import { Signing } from './Signing';
import { C, type ClinicalContext, ContextSelector } from './shared';
import '../clinical/clinical.css';
import './documents.css';
export function DocumentModule(props: ClinicalContext & { menu: string }) {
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
      {props.menu === '01' && <Documents {...ctx} />} {props.menu === '02' && <Signing {...ctx} />}{' '}
      {props.menu === '03' && <Quality {...ctx} />} {props.menu === '04' && <Rectification {...ctx} />}{' '}
      {props.menu === '05' && <Metrics {...ctx} />}
    </>
  );
}
