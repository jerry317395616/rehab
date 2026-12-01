import { EditOutlined, UserAddOutlined } from '@ant-design/icons';
import {
  DrawerForm,
  ProFormDatePicker,
  ProFormSelect,
  ProFormText,
  ProFormTextArea,
} from '@ant-design/pro-components';
import {
  Alert,
  App,
  Button,
  Checkbox,
  Col,
  Form,
  Grid,
  Space,
  Table,
} from 'antd';
import { useRef, useState } from 'react';
import { errorMessage } from '../ChargeCatalog/feedback';
import {
  ClinicalFormGroup,
  ClinicalPreview,
  ClinicalTitle,
} from '../PatientIntake/ClinicalSection';
import { columns, labels } from './fields';
import * as S from './service';

export type RegistrationEditContext = Awaited<ReturnType<typeof S.editContext>>;
type Props = {
  options: S.Options;
  context?: RegistrationEditContext;
  initialSearch?: string;
  allowContinue?: boolean;
  onSaved: (
    patient: { value: string; label: string },
    continueVisit: boolean,
  ) => void;
  onClose: () => void;
  onViewPatient?: (name: string) => void;
};

function patientSearchDefaults(search = '') {
  const text = search.trim();
  if (/^1[3-9]\d{9}$/.test(text)) return { mobile: text };
  if (/^[\p{Script=Han}]{2,4}$/u.test(text)) return { first_name: text };
  return {};
}

export default function PatientEditor({
  options,
  context,
  initialSearch,
  allowContinue = false,
  onSaved,
  onClose,
  onViewPatient,
}: Props) {
  const { message } = App.useApp();
  const screens = Grid.useBreakpoint();
  const [form] = Form.useForm();
  const [requestId] = useState(() => crypto.randomUUID());
  const [preview, setPreview] = useState<S.Preview>();
  const [ack, setAck] = useState(false);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const editing = context?.row;
  const allowed = context?.write_fields ?? options.write_fields;
  const saved = context?.saved_sensitive ?? {};
  const cannotSave =
    !preview?.can_confirm ||
    preview.blocked ||
    (preview.has_possible_duplicates && !ack);
  async function check(values: Record<string, unknown>) {
    if (busyRef.current) return false;
    busyRef.current = true;
    setBusy(true);
    try {
      const clear = (values.clear_fields || []) as string[];
      const patch = Object.fromEntries(
        allowed
          .filter((k) =>
            !editing ? values[k] !== undefined : form.isFieldTouched(k),
          )
          .map((k) => [k, values[k] ?? null]),
      );
      for (const key of clear) patch[key] = null;
      const result = await S.preview({
        name: editing?.name,
        modified: editing?.modified,
        values: patch,
        reason: values.reason,
        request_id: requestId,
      });
      setPreview(result);
      setAck(false);
    } catch (e) {
      message.error(errorMessage(e));
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
    return false;
  }
  async function save(continueVisit: boolean) {
    if (!preview || cannotSave || busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    try {
      let name: string;
      let label = '';
      try {
        const result = await S.confirm(preview.token, ack);
        name = result.name;
        if (!result.replayed)
          label = ['first_name', 'middle_name', 'last_name']
            .map((field) => form.getFieldValue(field))
            .filter(Boolean)
            .join(' ');
      } catch (e) {
        // Recover an acknowledged server receipt after an uncertain connection.
        const result = await S.receipt(requestId).catch(() => undefined);
        if (!result?.name) throw e;
        name = result.name;
      }
      setPreview(undefined);
      message.success(editing ? '患者资料已保存' : '患者档案已保存');
      onSaved({ value: name, label: label || name }, continueVisit);
    } catch (e) {
      message.error(errorMessage(e));
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }
  const input = (key: string) => allowed.includes(key);

  if (editing ? !editing.can_edit : !options.can_create) return null;
  return (
    <DrawerForm
      scrollToFirstError={{ focus: true, block: 'center' }}
      title={
        <ClinicalTitle icon={editing ? <EditOutlined /> : <UserAddOutlined />}>
          {editing ? '修改患者资料' : '新增患者'}
        </ClinicalTitle>
      }
      form={form}
      open
      disabled={busy}
      initialValues={
        context?.values ?? {
          ...patientSearchDefaults(initialSearch),
          rehab_registration_source: '人工登记',
          reason: '患者首次建档',
        }
      }
      onOpenChange={(v) => {
        if (!v && !busyRef.current) onClose();
      }}
      grid
      width={screens.md ? 760 : '100%'}
      rowProps={{ gutter: 16 }}
      onValuesChange={() => {
        setPreview(undefined);
        setAck(false);
      }}
      onFinish={check}
      drawerProps={{
        destroyOnHidden: true,
        maskClosable: !busy,
        closable: !busy,
      }}
      submitter={{
        searchConfig: { submitText: '查重并预览', resetText: '取消' },
        submitButtonProps: { loading: busy, disabled: busy },
        resetButtonProps: { disabled: busy },
      }}
    >
      <Col span={24}>
        <Alert
          type="info"
          title={
            editing
              ? '敏感字段留空表示保留原值；填写新值表示替换，清空请使用下方选项。'
              : '先查重并核对资料，再确认建档。出生日期未知可留空。'
          }
        />
      </Col>
      {['first_name', 'middle_name', 'last_name', 'sex', 'dob'].some(input) && (
        <ClinicalFormGroup title="身份资料">
          {['first_name', 'middle_name', 'last_name'].filter(input).map((k) => (
            <ProFormText
              key={k}
              name={k}
              label={labels[k]}
              colProps={{ xs: 24, md: 8 }}
              rules={k === 'first_name' ? [{ required: true }] : []}
              fieldProps={{ maxLength: 140 }}
            />
          ))}
          {input('sex') && (
            <ProFormSelect
              name="sex"
              label="性别"
              colProps={{ xs: 24, md: 12 }}
              options={options.genders}
              rules={[{ required: true }]}
            />
          )}
          {input('dob') && (
            <ProFormDatePicker
              name="dob"
              label="出生日期"
              colProps={{ xs: 24, md: 12 }}
            />
          )}
        </ClinicalFormGroup>
      )}
      {[
        'uid',
        'rehab_id_type',
        'rehab_id_country',
        'mobile',
        'phone',
        'email',
        'rehab_contact_name',
        'rehab_contact_relation',
        'rehab_contact_phone',
        'rehab_registration_address',
      ].some(input) && (
        <ClinicalFormGroup title="证件与联系信息">
          {input('rehab_id_type') && (
            <ProFormSelect
              name="rehab_id_type"
              label={labels.rehab_id_type}
              colProps={{ xs: 24, md: 12 }}
              options={options.identity_types}
            />
          )}
          {input('rehab_id_country') && (
            <ProFormSelect
              name="rehab_id_country"
              label={labels.rehab_id_country}
              colProps={{ xs: 24, md: 12 }}
              options={options.countries}
              showSearch
            />
          )}
          {[
            'uid',
            'mobile',
            'phone',
            'email',
            'rehab_contact_name',
            'rehab_contact_relation',
            'rehab_contact_phone',
          ]
            .filter(input)
            .map((k) => (
              <ProFormText
                key={k}
                name={k}
                label={labels[k]}
                colProps={{ xs: 24, md: k === 'uid' ? 24 : 12 }}
                placeholder={
                  saved[k] ? `已保存：${saved[k]}；填写以替换` : undefined
                }
                fieldProps={{ maxLength: 140 }}
              />
            ))}
          {input('rehab_registration_address') && (
            <ProFormTextArea
              name="rehab_registration_address"
              label={labels.rehab_registration_address}
              placeholder={
                saved.rehab_registration_address
                  ? '已登记；填写以替换'
                  : undefined
              }
              fieldProps={{ maxLength: 1000, rows: 2 }}
            />
          )}
        </ClinicalFormGroup>
      )}
      <ClinicalFormGroup title="登记记录">
        {input('rehab_registration_source') && (
          <ProFormSelect
            name="rehab_registration_source"
            label={labels.rehab_registration_source}
            options={options.sources}
          />
        )}
        {input('rehab_registration_note') && (
          <ProFormTextArea
            name="rehab_registration_note"
            label={labels.rehab_registration_note}
            fieldProps={{ maxLength: 1000, rows: 2 }}
          />
        )}
        {editing && (
          <ProFormSelect
            name="clear_fields"
            label="明确清空以下已保存资料"
            mode="multiple"
            options={allowed
              .filter((k) => !['first_name', 'sex'].includes(k))
              .map((k) => ({ value: k, label: labels[k] }))}
          />
        )}
        <ProFormTextArea
          name="reason"
          label={editing ? '修改原因' : '登记说明'}
          rules={[{ required: true, whitespace: true }]}
          fieldProps={{ maxLength: 1000, rows: 2 }}
        />
      </ClinicalFormGroup>
      {preview && (
        <Col span={24}>
          <ClinicalPreview title="查重结果与资料核对">
            <Space
              orientation="vertical"
              size="middle"
              style={{ width: '100%' }}
            >
              <Alert
                type={
                  preview.blocked
                    ? 'error'
                    : preview.has_possible_duplicates
                      ? 'warning'
                      : 'success'
                }
                title={preview.notice}
              />
              {!!preview.candidates.length && (
                <Table
                  size="small"
                  rowKey="name"
                  pagination={false}
                  scroll={{ x: 600 }}
                  dataSource={preview.candidates}
                  columns={[
                    { title: '患者编号', dataIndex: 'name' },
                    { title: '姓名', dataIndex: 'patient_name' },
                    { title: '匹配原因', dataIndex: 'match' },
                    { title: '电话', dataIndex: 'mobile' },
                    {
                      title: '核实',
                      render: (_, r) => (
                        <Space>
                          {onViewPatient && (
                            <Button
                              type="link"
                              disabled={busy}
                              onClick={() => onViewPatient(r.name)}
                            >
                              查看已有档案
                            </Button>
                          )}
                          {allowContinue && (
                            <Button
                              type="link"
                              disabled={busy}
                              onClick={() =>
                                onSaved(
                                  { value: r.name, label: r.patient_name },
                                  true,
                                )
                              }
                            >
                              选用此档案接诊
                            </Button>
                          )}
                        </Space>
                      ),
                    },
                  ]}
                />
              )}
              <Table
                size="small"
                rowKey="field"
                dataSource={preview.changes}
                columns={columns}
                pagination={false}
                scroll={{ x: 500 }}
              />
              {preview.has_possible_duplicates && !preview.blocked && (
                <Checkbox
                  checked={ack}
                  onChange={(e) => setAck(e.target.checked)}
                >
                  已核实候选档案，确认本次登记属于另一位患者或本次资料修改正确
                </Checkbox>
              )}
              <Space wrap>
                <Button
                  type={allowContinue ? 'default' : 'primary'}
                  loading={busy}
                  disabled={cannotSave}
                  onClick={() => save(false)}
                >
                  {allowContinue ? '仅保存档案' : `确认${preview.action}`}
                </Button>
                {allowContinue && (
                  <Button
                    type="primary"
                    loading={busy}
                    disabled={cannotSave}
                    onClick={() => save(true)}
                  >
                    保存并继续登记
                  </Button>
                )}
              </Space>
            </Space>
          </ClinicalPreview>
        </Col>
      )}
    </DrawerForm>
  );
}
