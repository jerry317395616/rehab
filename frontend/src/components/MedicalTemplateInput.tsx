import { Alert, App, Button, Form, type FormInstance, Select } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { useRemote } from '../patient/shared';
import { api } from '../services/api';
import type { Row } from '../services/types';

export type MedicalTemplateKind = 'Communication' | 'Plan' | 'Consent' | 'Treatment';
export const medicalTemplateKinds: Record<MedicalTemplateKind, string> = {
  Communication: '医患沟通',
  Plan: '诊疗计划',
  Consent: '知情告知',
  Treatment: '治疗记录',
};

export function medicalTemplateForSave(form: FormInstance, field: string) {
  const selected = form.getFieldValue('medical_template');
  if (selected && form.getFieldValue(field) && selected !== form.getFieldValue('medical_template_applied'))
    throw new Error('所选模板尚未填入，请点击「填入模板正文」后保存。');
  return selected || undefined;
}

export function MedicalTemplateInput({
  form,
  context,
  task,
  kind,
  field,
  frozen,
  canChoose,
  disabled,
  changed,
}: {
  form: FormInstance;
  context: { patient: string; encounter: string; episode: string };
  task?: string;
  kind: MedicalTemplateKind;
  field: string;
  frozen?: Row;
  canChoose: boolean;
  disabled?: boolean;
  changed: () => void;
}) {
  const { message } = App.useApp();
  const { patient, encounter, episode } = context;
  const ready =
    canChoose &&
    (kind === 'Treatment' ? !!task : !!patient && !!encounter && encounter !== 'current' && !!episode);
  const key = JSON.stringify([patient, encounter, episode, kind, task, ready]);
  const selected = Form.useWatch('medical_template', form);
  const active = useRef({ key, sequence: 0 });
  const [applying, setApplying] = useState(false);
  useEffect(() => {
    active.current = { key, sequence: active.current.sequence + 1 };
    setApplying(false);
    return () => {
      active.current.sequence++;
    };
  }, [key]);
  const service =
    kind === 'Treatment' ? 'medical_templates.treatment_options' : 'medical_templates.document_options';
  const args = kind === 'Treatment' ? { name: task } : { patient, encounter, episode, kind };
  const choices = useRemote(
    async () => ({
      key,
      rows: ready ? await api<{ value: string; label: string }[]>(service, args) : [],
    }),
    [key],
  );
  const apply = async () => {
    const template = form.getFieldValue('medical_template');
    if (!ready || !template) return;
    const request = ++active.current.sequence;
    setApplying(true);
    try {
      const result = await api<{ rendered: string }>(service, {
        ...args,
        template,
      });
      if (
        active.current.key === key &&
        active.current.sequence === request &&
        form.getFieldValue('medical_template') === template
      ) {
        form.setFieldValue(field, result.rendered);
        form.setFieldValue('medical_template_applied', template);
        changed();
      }
    } catch (error) {
      if (active.current.sequence === request) message.error((error as Error).message);
    } finally {
      if (active.current.sequence === request) setApplying(false);
    }
  };
  return (
    <>
      {frozen && <Alert type="info" title={`生成模板 ${frozen.title} V${frozen.revision}`} />}
      {canChoose && (
        <>
          <Form.Item name="medical_template" label="病历模板">
            <Select
              aria-label="病历模板"
              allowClear
              showSearch={{ optionFilterProp: 'label' }}
              loading={choices.busy}
              disabled={disabled || !ready}
              options={choices.data?.key === key ? choices.data.rows : []}
              placeholder="可选个人模板或已审核科室模板"
            />
          </Form.Item>
          <Button disabled={!selected || !ready || disabled} loading={applying} onClick={apply}>
            填入模板正文
          </Button>
          {choices.error && <Alert type="error" title={choices.error} />}
        </>
      )}
    </>
  );
}
