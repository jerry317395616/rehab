import { ModalForm, ProFormDependency, ProFormSelect } from '@ant-design/pro-components';
import { Alert, App, Button, Form } from 'antd';
import { useState } from 'react';
import { api } from '../services/api';
import type { Row } from '../services/types';
import { questionForForm } from './QuestionFields';

export function BankPicker({ onApplied }: { onApplied?: () => void }) {
  const form = Form.useFormInstance();
  const { message } = App.useApp();
  const [company, setCompany] = useState<string>();
  const [options, setOptions] = useState<Row>();
  const [busy, setBusy] = useState(false);
  return (
    <>
      <Button
        loading={busy}
        onClick={async () => {
          const selected = form.getFieldValue('company');
          if (!selected) {
            message.warning('请先选择机构。');
            return;
          }
          setBusy(true);
          try {
            setOptions(await api<Row>('followup_workspace_api.bank_options', { company: selected }));
            setCompany(selected);
          } catch (e) {
            message.error(e instanceof Error ? e.message : '题库读取失败');
          } finally {
            setBusy(false);
          }
        }}
      >
        从题库或问卷加入
      </Button>
      <ModalForm<Row>
        key={company || 'closed'}
        name="followupBankPicker"
        title="选择题目与组合问卷"
        width={850}
        open={Boolean(company)}
        onOpenChange={(open) => {
          if (!open) setCompany(undefined);
        }}
        modalProps={{ destroyOnHidden: true, maskClosable: false }}
        onFinish={async (values) => {
          try {
            if (company !== form.getFieldValue('company'))
              throw new Error('机构已变化，请重新选择题库来源。');
            const value = await api<Row>(
              'followup_bank_api.compose',
              {
                company,
                question_names: values.question_names || [],
                questionnaire_names: values.questionnaire_names || [],
              },
              true,
            );
            const current = form.getFieldValue(['rules', 'questions']) || [];
            const merged = new Map<string, Row>(current.map((q: Row) => [q.key, q]));
            for (const q of value.questions) {
              const existing = merged.get(q.key);
              if (existing) {
                const oldSource =
                  existing.source || (existing.source_json ? JSON.parse(existing.source_json) : undefined);
                if (oldSource?.digest !== q.source.digest)
                  throw new Error('已有同名题目内容不一致，请先移除或转为自定义。');
                const references = new Map<string, Row>(
                  [...oldSource.questionnaires, ...q.source.questionnaires].map((r: Row) => [r.name, r]),
                );
                q.required = existing.required || q.required;
                q.source.direct ||= oldSource.direct;
                q.source.questionnaires = [...references.values()].sort((a, b) =>
                  a.name.localeCompare(b.name),
                );
              }
              merged.set(q.key, questionForForm(q));
            }
            if (merged.size > 40) throw new Error('本版问卷最多40个题目，请先精简后组合。');
            form.setFieldsValue({
              rules: {
                ...form.getFieldValue('rules'),
                schema: 'rehab-followup-v2',
                questions: [...merged.values()],
              },
            });
            onApplied?.();
            message.info('已加入当前表单，保存后才会入库。');
            return true;
          } catch (e) {
            message.error(e instanceof Error ? e.message : '题库组合失败');
            return false;
          }
        }}
      >
        <Alert
          type="info"
          title="选择已发布版本"
          description="同一题目版本合并一次；任一来源为必答，合并后即为必答。原题与问卷版本会随计划保存。"
        />
        <ProFormSelect
          name="department"
          label="维护科室筛选"
          options={(options?.departments || []).map((r: Row) => ({ label: r.name, value: r.name }))}
        />
        <ProFormSelect
          name="diagnosis"
          label="关联病种筛选"
          disabled={!options?.diagnosis_available}
          debounceTime={300}
          fieldProps={{ showSearch: true, filterOption: false }}
          request={async ({ keyWords }) =>
            (
              await api<Row>('followup_workspace_api.bank_options', {
                entity: 'diagnosis',
                search: keyWords || '',
              })
            ).options
          }
        />
        <ProFormDependency name={['department', 'diagnosis']}>
          {({ department, diagnosis }) => (
            <>
              <ProFormSelect
                name="question_names"
                label="题库题目"
                mode="multiple"
                debounceTime={300}
                params={{ company, department, diagnosis }}
                fieldProps={{ showSearch: true, filterOption: false }}
                request={async ({ keyWords }) =>
                  (
                    await api<Row>('followup_workspace_api.bank_options', {
                      company,
                      department,
                      diagnosis,
                      entity: 'question',
                      search: keyWords || '',
                    })
                  ).options
                }
              />
              <ProFormSelect
                name="questionnaire_names"
                label="组合问卷"
                mode="multiple"
                debounceTime={300}
                params={{ company, department, diagnosis }}
                fieldProps={{ showSearch: true, filterOption: false }}
                request={async ({ keyWords }) =>
                  (
                    await api<Row>('followup_workspace_api.bank_options', {
                      company,
                      department,
                      diagnosis,
                      entity: 'questionnaire',
                      search: keyWords || '',
                    })
                  ).options
                }
              />
            </>
          )}
        </ProFormDependency>
      </ModalForm>
    </>
  );
}
