import {
  ProFormDependency,
  ProFormDigit,
  ProFormList,
  ProFormSelect,
  ProFormText,
} from '@ant-design/pro-components';
import { App, Form } from 'antd';
import type { Row } from '../services/types';
import { BankPicker } from './BankPicker';
import { QuestionFields, questionForAPI, questionForForm } from './QuestionFields';

const required = [{ required: true, message: '请填写或选择' }];
const id = (prefix: string) => prefix + crypto.randomUUID().replaceAll('-', '').slice(0, 16);

export function rulesForForm(rules?: Row) {
  return rules
    ? { ...rules, questions: rules.questions.map(questionForForm) }
    : { schema: 'rehab-followup-v1', nodes: [], questions: [] };
}
export function rulesForAPI(rules: Row) {
  return {
    schema:
      rules.schema === 'rehab-followup-v2' ||
      rules.questions?.some(
        (q: Row) => q.source || q.source_json || ['MultiChoice', 'Scale'].includes(q.kind),
      )
        ? 'rehab-followup-v2'
        : 'rehab-followup-v1',
    mode: rules.mode,
    interval_days: rules.mode === 'Nodes' ? null : rules.interval_days,
    repeat_count: rules.mode === 'Nodes' ? null : rules.repeat_count,
    nodes:
      rules.mode === 'Fixed'
        ? []
        : (rules.nodes || []).map((r: Row) => ({ key: r.key, offset_days: r.offset_days, label: r.label })),
    questions: (rules.questions || []).map((q: Row) => questionForAPI(q)),
  };
}

export function FollowupRules({ onRulesChange }: { onRulesChange?: () => void }) {
  const form = Form.useFormInstance();
  const { message } = App.useApp();
  return (
    <>
      <ProFormText name={['rules', 'schema']} hidden />
      <ProFormSelect
        name={['rules', 'mode']}
        label="节点模式"
        tooltip="固定模式从起始日计第1次；组合模式的同日节点合并为一次联系。"
        rules={required}
        valueEnum={{ Fixed: '固定间隔', Nodes: '指定节点', Combined: '组合模式' }}
      />
      <ProFormDependency name={['rules']}>
        {({ rules }) => (
          <>
            {['Fixed', 'Combined'].includes(rules?.mode) && (
              <>
                <ProFormDigit
                  name={['rules', 'interval_days']}
                  label="固定间隔天数"
                  min={1}
                  max={3660}
                  fieldProps={{ precision: 0 }}
                  rules={required}
                />
                <ProFormDigit
                  name={['rules', 'repeat_count']}
                  label="固定节点次数"
                  min={1}
                  max={100}
                  fieldProps={{ precision: 0 }}
                  rules={required}
                />
              </>
            )}
            {['Nodes', 'Combined'].includes(rules?.mode) && (
              <ProFormList
                name={['rules', 'nodes']}
                label="指定节点"
                creatorRecord={() => ({ key: id('n') })}
                min={1}
                max={100}
                creatorButtonProps={{ creatorButtonText: '增加节点' }}
              >
                <ProFormText name="key" hidden />
                <ProFormText name="label" label="节点名称" rules={required} />
                <ProFormDigit
                  name="offset_days"
                  label="距起始日天数"
                  min={0}
                  max={3660}
                  fieldProps={{ precision: 0 }}
                  rules={required}
                />
              </ProFormList>
            )}
          </>
        )}
      </ProFormDependency>
      <BankPicker onApplied={onRulesChange} />
      <ProFormList
        name={['rules', 'questions']}
        label="本版随访问题"
        min={1}
        max={40}
        creatorRecord={() => ({ key: id('q'), required: false })}
        creatorButtonProps={{ creatorButtonText: '增加问题' }}
      >
        <ProFormText name="key" hidden />
        <QuestionFields
          onDetach={(key) => {
            const rows: Row[] = form.getFieldValue(['rules', 'questions']) || [];
            form.setFieldValue(
              ['rules', 'questions'],
              rows.map((q) => {
                if (q.key !== key) return q;
                const { source: _source, source_json: _sourceJson, ...rest } = q;
                return { ...rest, key: id('q') };
              }),
            );
            onRulesChange?.();
            message.info('已在当前表单转为自定义问题，原题库与既有记录不受影响；保存后入库。');
          }}
        />
      </ProFormList>
    </>
  );
}
