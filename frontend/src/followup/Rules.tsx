import {
  ProFormDependency,
  ProFormDigit,
  ProFormList,
  ProFormSelect,
  ProFormSwitch,
  ProFormText,
  ProFormTextArea,
} from '@ant-design/pro-components';
import type { Row } from '../services/types';

const required = [{ required: true, message: '请填写或选择' }];
const id = (prefix: string) => prefix + crypto.randomUUID().replaceAll('-', '').slice(0, 16);

export function rulesForForm(rules?: Row) {
  return rules
    ? { ...rules, questions: rules.questions.map((q: Row) => ({ ...q, choice_text: q.choices.join('\n') })) }
    : { schema: 'rehab-followup-v1', nodes: [], questions: [] };
}
export function rulesForAPI(rules: Row) {
  return {
    schema: 'rehab-followup-v1',
    mode: rules.mode,
    interval_days: rules.mode === 'Nodes' ? null : rules.interval_days,
    repeat_count: rules.mode === 'Nodes' ? null : rules.repeat_count,
    nodes:
      rules.mode === 'Fixed'
        ? []
        : (rules.nodes || []).map((r: Row) => ({ key: r.key, offset_days: r.offset_days, label: r.label })),
    questions: (rules.questions || []).map((q: Row) => ({
      key: q.key,
      label: q.label,
      kind: q.kind,
      required: Boolean(q.required),
      choices:
        q.kind === 'Choice'
          ? String(q.choice_text || '')
              .split('\n')
              .map((v) => v.trim())
              .filter(Boolean)
          : [],
    })),
  };
}

export function FollowupRules() {
  return (
    <>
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
      <ProFormList
        name={['rules', 'questions']}
        label="本版随访问题"
        min={1}
        max={40}
        creatorRecord={() => ({ key: id('q'), required: false })}
        creatorButtonProps={{ creatorButtonText: '增加问题' }}
      >
        <ProFormText name="key" hidden />
        <ProFormText name="label" label="问题内容" rules={required} />
        <ProFormSelect
          name="kind"
          label="题型"
          rules={required}
          valueEnum={{ Text: '填空', Choice: '单选', YesNo: '是 / 否' }}
        />
        <ProFormSwitch name="required" label="必答" />
        <ProFormDependency name={['kind']}>
          {({ kind }) =>
            kind === 'Choice' ? (
              <ProFormTextArea name="choice_text" label="选项（每行一项）" rules={required} />
            ) : null
          }
        </ProFormDependency>
      </ProFormList>
    </>
  );
}
