import {
  ProDescriptions,
  ProFormDependency,
  ProFormDigit,
  ProFormSelect,
  ProFormSwitch,
  ProFormText,
  ProFormTextArea,
} from '@ant-design/pro-components';
import { Alert, Button, Space } from 'antd';
import type { Row } from '../services/types';

export const questionKinds = {
  Text: '填空',
  Choice: '单选',
  MultiChoice: '多选',
  Scale: '评分量表',
  YesNo: '是 / 否',
};
const required = [{ required: true, message: '请填写或选择' }];

export const questionForForm = (q: Row) => ({
  ...q,
  choice_text: (q.choices || []).join('\n'),
  source_json: q.source ? JSON.stringify(q.source) : undefined,
});
export function questionForAPI(q: Row, withKey = true) {
  return {
    ...(withKey ? { key: q.key } : {}),
    label: q.label,
    kind: q.kind,
    required: Boolean(q.required),
    choices: ['Choice', 'MultiChoice'].includes(q.kind)
      ? String(q.choice_text || '')
          .split('\n')
          .map((v) => v.trim())
          .filter(Boolean)
      : [],
    ...(q.kind === 'Scale' ? { scale: q.scale } : {}),
    ...(q.source_json ? { source: JSON.parse(q.source_json) } : q.source ? { source: q.source } : {}),
  };
}

export function answerText(q: Row, value: unknown) {
  if (value === null || value === undefined || value === '') return '未答';
  if (q.kind === 'YesNo') return value === true ? '是' : value === false ? '否' : '无效值';
  if (q.kind === 'MultiChoice') return Array.isArray(value) && value.length ? value.join('、') : '未答';
  return q.kind === 'Scale' ? `${value} ${q.scale.unit}` : String(value);
}

export function QuestionFields({ onDetach }: { onDetach?: (key: string) => void }) {
  return (
    <>
      <ProFormText name="source_json" hidden />
      <ProFormDependency name={['kind', 'source_json', 'key']}>
        {({ kind, source_json: source, key }) => (
          <>
            {source && (
              <Alert
                type="info"
                title="已冻结题库版本"
                description="保留原题及问卷来源；个别调整前请先转为自定义问题。"
                action={onDetach && <Button onClick={() => onDetach(key)}>转为自定义问题</Button>}
              />
            )}
            <ProFormText
              name="label"
              label="问题内容"
              rules={required}
              width="xl"
              disabled={Boolean(source)}
              fieldProps={{ maxLength: 200 }}
            />
            <ProFormSelect
              name="kind"
              label="题型"
              valueEnum={questionKinds}
              rules={required}
              disabled={Boolean(source)}
            />
            <ProFormSwitch name="required" label="必答" disabled={Boolean(source)} />
            {['Choice', 'MultiChoice'].includes(kind) && (
              <ProFormTextArea
                name="choice_text"
                label="选项（每行一项）"
                rules={required}
                width="xl"
                disabled={Boolean(source)}
              />
            )}
            {kind === 'Scale' && (
              <>
                <Space wrap>
                  <ProFormDigit
                    name={['scale', 'minimum']}
                    label="最低分"
                    min={-100000}
                    max={100000}
                    fieldProps={{ precision: 3 }}
                    rules={required}
                    disabled={Boolean(source)}
                  />
                  <ProFormDigit
                    name={['scale', 'maximum']}
                    label="最高分"
                    min={-100000}
                    max={100000}
                    fieldProps={{ precision: 3 }}
                    rules={required}
                    disabled={Boolean(source)}
                  />
                  <ProFormDigit
                    name={['scale', 'step']}
                    label="评分步长"
                    min={0.001}
                    max={100000}
                    fieldProps={{ precision: 3 }}
                    rules={required}
                    disabled={Boolean(source)}
                  />
                </Space>
                <ProFormText
                  name={['scale', 'unit']}
                  label="评分单位"
                  rules={required}
                  disabled={Boolean(source)}
                />
                <ProFormText
                  name={['scale', 'lower_label']}
                  label="最低分含义"
                  width="xl"
                  rules={required}
                  disabled={Boolean(source)}
                />
                <ProFormText
                  name={['scale', 'upper_label']}
                  label="最高分含义"
                  width="xl"
                  rules={required}
                  disabled={Boolean(source)}
                />
              </>
            )}
          </>
        )}
      </ProFormDependency>
    </>
  );
}

export function QuestionAnswer({ question: q }: { question: Row }) {
  const name = ['values', 'answers', q.key];
  if (q.kind === 'Text') return <ProFormTextArea name={name} label={q.label} />;
  if (q.kind === 'Scale')
    return (
      <>
        <ProDescriptions
          size="small"
          column={2}
          dataSource={q.scale}
          columns={[
            { title: '最低分含义', dataIndex: 'lower_label' },
            { title: '最高分含义', dataIndex: 'upper_label' },
          ]}
        />
        <ProFormDigit
          name={name}
          label={`${q.label}（${q.scale.unit}）`}
          min={q.scale.minimum}
          max={q.scale.maximum}
          fieldProps={{ step: q.scale.step, precision: 3 }}
          tooltip={`${q.scale.minimum} 至 ${q.scale.maximum}，步长 ${q.scale.step}；未填写不等于0分。`}
        />
      </>
    );
  return (
    <ProFormSelect
      name={name}
      label={q.label}
      mode={q.kind === 'MultiChoice' ? 'multiple' : undefined}
      options={
        q.kind === 'YesNo'
          ? [
              { label: '是', value: 'Yes' },
              { label: '否', value: 'No' },
            ]
          : q.choices.map((v: string) => ({ label: v, value: v }))
      }
    />
  );
}
