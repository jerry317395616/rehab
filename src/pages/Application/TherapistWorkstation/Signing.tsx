import {
  ProForm,
  ProFormCheckbox,
  ProFormSelect,
  ProFormText,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import { Alert, Button, Modal, Space, Typography } from 'antd';
import { useRef, useState } from 'react';
import { errorMessage } from '../ChargeCatalog/feedback';
import { call, type TaskDetail } from './service';

type Template = {
  template: { name: string; title: string; status: string };
  content: { purpose: string; parties: string[]; body: string };
};
type SignOptions = {
  templates: Template[];
  grants: { name: string }[];
  users: { name: string; full_name: string; parties: string[] }[];
};
type SignCase = {
  case: { name: string; snapshot_digest: string };
  snapshot: { body: string; title: string };
  can_capture: boolean;
};
const labels: Record<string, string> = {
  Physician: '康复医师',
  Therapist: '治疗师',
  Nurse: '护士',
};
const required = [{ required: true }];

export default function Signing({
  content,
  reload,
}: {
  content: TaskDetail;
  reload: () => void;
}) {
  const info = content.documents;
  const document = info?.document;
  const [mode, setMode] = useState<'issue' | 'read'>();
  const [options, setOptions] = useState<SignOptions>();
  const [chosen, setChosen] = useState<Template>();
  const [current, setCurrent] = useState<SignCase>();
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const request = useRef<{ key: string; id: string }>(undefined);
  async function run(operation: () => Promise<void>) {
    setBusy(true);
    setError(undefined);
    try {
      await operation();
      return true;
    } catch (reason) {
      setError(errorMessage(reason));
      return false;
    } finally {
      setBusy(false);
    }
  }

  return (
    <Space orientation="vertical" style={{ width: '100%' }}>
      <Alert
        type={info?.can_result ? 'success' : 'info'}
        showIcon
        title="执行文书与签署"
        description={info?.reason || '本次执行文书等待核对。'}
      />
      {error && !mode && <Alert type="error" showIcon title={error} />}
      {document?.parties && document.parties.length > 0 && (
        <ProTable
          rowKey="party"
          search={false}
          options={false}
          pagination={false}
          dataSource={document.parties}
          columns={[
            { title: '签署方', dataIndex: 'role' },
            { title: '姓名', dataIndex: 'name' },
            { title: '签署状态', dataIndex: 'status' },
          ]}
        />
      )}
      <Space wrap>
        {info?.can_create && (
          <Button
            loading={busy}
            onClick={() =>
              run(async () => {
                const result = await call<SignOptions>(
                  'therapist_console',
                  'signing_options',
                  { name: content.task.name },
                );
                setOptions(result);
                setChosen(undefined);
                setMode('issue');
              })
            }
          >
            发出执行文书
          </Button>
        )}
        {document?.name && (
          <Button
            loading={busy}
            onClick={() =>
              run(async () => {
                setCurrent(
                  await call<SignCase>('consent_api', 'get_case', {
                    name: document.name,
                  }),
                );
                setMode('read');
              })
            }
          >
            查看文书／本人签署
          </Button>
        )}
        {document?.name && !document.verified && (
          <Button
            loading={busy}
            onClick={() =>
              run(async () => {
                await call('consent_api', 'request_verification', {
                  name: document.name,
                });
                reload();
              })
            }
          >
            核对验签结果
          </Button>
        )}
      </Space>
      <Modal
        title={
          mode === 'issue'
            ? '发出执行文书'
            : current?.snapshot.title || '执行文书'
        }
        open={Boolean(mode)}
        width={680}
        footer={null}
        destroyOnHidden
        onCancel={() => {
          if (!busy) setMode(undefined);
        }}
      >
        {error && <Alert type="error" showIcon title={error} />}
        {mode === 'issue' && options && (
          <ProForm<Record<string, unknown>>
            onFinish={(values) =>
              run(async () => {
                if (!chosen || !content.run.execution) return;
                const parties = chosen.content.parties.filter(
                  (party) => party !== 'Patient',
                );
                const payload = {
                  template_name: chosen.template.name,
                  source_doctype: 'Rehab Treatment Execution',
                  source_name: content.run.execution.name,
                  access_name: values.access_name,
                  participants: Object.fromEntries(
                    parties.map((party) => [party, values[party]]),
                  ),
                };
                const key = JSON.stringify(payload);
                if (request.current?.key !== key)
                  request.current = { key, id: crypto.randomUUID() };
                await call('consent_api', 'issue', {
                  ...payload,
                  issue_key: request.current.id,
                });
                request.current = undefined;
                setMode(undefined);
                reload();
              })
            }
            submitter={{
              searchConfig: { submitText: '确认发出' },
              resetButtonProps: false,
              submitButtonProps: {
                loading: busy,
                disabled: !chosen || !options.grants.length,
              },
            }}
          >
            <ProFormSelect
              name="template"
              label="已发布的执行文书模板"
              rules={required}
              options={options.templates.map((item) => ({
                value: item.template.name,
                label: item.template.title,
              }))}
              fieldProps={{
                onChange: (value) =>
                  setChosen(
                    options.templates.find(
                      (item) => item.template.name === value,
                    ),
                  ),
              }}
            />
            {!options.templates.length && (
              <Alert
                type="warning"
                showIcon
                title="本机构暂无已发布的执行文书模板"
              />
            )}
            {!options.grants.length && (
              <Alert
                type="warning"
                showIcon
                title="患者暂无可用的本人签署授权"
              />
            )}
            <ProFormSelect
              name="access_name"
              label="患者本人签署授权"
              rules={required}
              options={options.grants.map((row) => ({
                value: row.name,
                label: row.name,
              }))}
            />
            {chosen && (
              <>
                <Typography.Paragraph style={{ whiteSpace: 'pre-wrap' }}>
                  {chosen.content.body}
                </Typography.Paragraph>
                {chosen.content.parties
                  .filter((party) => party !== 'Patient')
                  .map((party) => (
                    <ProFormSelect
                      key={party}
                      name={party}
                      label={labels[party] || party}
                      rules={required}
                      showSearch
                      options={options.users
                        .filter((user) => user.parties.includes(party))
                        .map((user) => ({
                          label: user.full_name,
                          value: user.name,
                        }))}
                    />
                  ))}
              </>
            )}
          </ProForm>
        )}
        {mode === 'read' && current && (
          <>
            <Typography.Paragraph style={{ whiteSpace: 'pre-wrap' }}>
              {current.snapshot.body}
            </Typography.Paragraph>
            {current.can_capture && (
              <ProForm<Record<string, unknown>>
                onFinish={(values) =>
                  run(async () => {
                    await call('consent_api', 'capture_signature', {
                      name: current.case.name,
                      expected_digest: current.case.snapshot_digest,
                      content: {
                        ...values,
                        method: 'Typed',
                        strokes: [],
                        reason: values.reason || '',
                      },
                    });
                    setMode(undefined);
                    reload();
                  })
                }
                initialValues={{ decision: 'Confirm' }}
                submitter={{
                  resetButtonProps: false,
                  searchConfig: { submitText: '保存本人签署选择' },
                  submitButtonProps: { loading: busy },
                }}
              >
                <ProFormSelect
                  name="decision"
                  label="本人签署选择"
                  rules={required}
                  options={[
                    { value: 'Confirm', label: '确认签署' },
                    { value: 'Decline', label: '拒绝签署' },
                  ]}
                />
                <ProFormText
                  name="typed_name"
                  label="本人姓名"
                  rules={required}
                />
                <ProFormTextArea name="reason" label="说明（拒绝签署时必填）" />
                <ProFormCheckbox
                  name="confirmed"
                  rules={[
                    {
                      validator: (_, value) =>
                        value === true
                          ? Promise.resolve()
                          : Promise.reject(new Error('请确认本人操作')),
                    },
                  ]}
                >
                  已阅读本次文书并确认本人操作
                </ProFormCheckbox>
              </ProForm>
            )}
          </>
        )}
      </Modal>
    </Space>
  );
}
