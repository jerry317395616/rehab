import { useEffect } from 'react';
import { useRemote } from '../patient/shared';
import type { Row } from '../services/types';
import { Documents } from './Documents';
import { Metrics } from './Metrics';
import { Quality } from './Quality';
import { Rectification } from './Rectification';
import { Signing } from './Signing';
import { C, type ClinicalContext, ContextSelector } from './shared';
import '../clinical/clinical.css';
import './documents.css';
import './document-center-shell.css';
export function DocumentModule(
  props: ClinicalContext & { menu: string; onScopeChange?: (key: string, options?: Row) => void },
) {
  const options = useRemote(
    () =>
      C('options', {
        patient: props.patient,
        encounter: props.encounter === 'current' ? '' : props.encounter,
        episode: props.episode,
      }),
    [props.patient, props.encounter, props.episode],
  );
  const scopeKey = `${props.patient}:${props.encounter}:${props.episode}`;
  useEffect(() => {
    props.onScopeChange?.(scopeKey, options.busy || options.error ? undefined : options.data);
  }, [props.onScopeChange, scopeKey, options.busy, options.error, options.data]);
  const ctx = { ...props, options: options.data };
  return (
    <>
      {props.menu !== '01' && <ContextSelector {...props} />}
      {props.menu === '01' && <Documents {...ctx} />} {props.menu === '02' && <Signing {...ctx} />}{' '}
      {props.menu === '03' && <Quality {...ctx} />} {props.menu === '04' && <Rectification {...ctx} />}{' '}
      {props.menu === '05' && <Metrics {...ctx} />}
    </>
  );
}
