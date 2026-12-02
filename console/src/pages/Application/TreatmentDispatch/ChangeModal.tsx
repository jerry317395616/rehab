import {
  ModalForm,
  ProCard,
  ProDescriptions,
  ProFormDateTimePicker,
  ProFormSelect,
  ProFormTextArea,
} from '@ant-design/pro-components';
import { Alert, App, Button, Flex, Form, Tag, Typography } from 'antd';
import dayjs from 'dayjs';
import { useEffect, useRef, useState } from 'react';
import { OpsReview, OpsReviewSteps, OpsSection } from '../OpsWorkspace';
import styles from './dispatch.module.css';
import {
  type Action,
  actions,
  api,
  type Choice,
  errorMessage,
  mutate,
  type Options,
  type Preview,
  type Row,
} from './service';

export default function ChangeModal({
  row,
  action,
  options,
  onClose,
  onSaved,
}: {
  row: Row;
  action: Action;
  options: Options;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [form] = Form.useForm();
  const choose = action === 'assign' || action === 'adjust';
  const [loadingTime, setLoadingTime] = useState(choose);
  const [clockAttempt, setClockAttempt] = useState(0);
  const [clockError, setClockError] = useState<string>();
  const [lookupError, setLookupError] = useState<string>();
  const [lookupAttempt, setLookupAttempt] = useState(0);
  const team = Form.useWatch('team', form),
    effective = Form.useWatch('effective_from', form);
  const at =
    effective && !loadingTime
      ? dayjs(effective).format('YYYY-MM-DD HH:mm:00')
      : undefined;
  const [preview, setPreview] = useState<Preview>(),
    [error, setError] = useState<string>(),
    [working, setWorking] = useState(false);
  const [candidate, setCandidate] = useState<Choice>();
  const busy = useRef(false);
  const lookup = useRef(0);
  const { message } = App.useApp();
  const close = () => {
    if (!busy.current) onClose();
  };
  useEffect(() => {
    if (!choose) return;
    let active = true;
    api<Options>('get_options')
      .then(({ site_now }) => {
        if (!active) return;
        const earliest = dayjs(site_now).add(5, 'minute');
        form.setFieldValue(
          'effective_from',
          dayjs(row.starts_on).isAfter(earliest)
            ? `${row.starts_on} 00:00:00`
            : earliest.format('YYYY-MM-DD HH:mm:00'),
        );
      })
      .catch((reason) => active && setClockError(errorMessage(reason)))
      .finally(() => active && setLoadingTime(false));
    return () => {
      active = false;
    };
  }, [choose, clockAttempt, form, row.starts_on]);
  return (
    <ModalForm
      scrollToFirstError={{ block: 'center', focus: true }}
      name="treatment-dispatch-change"
      title={actions[action]}
      open
      form={form}
      width="min(760px, calc(100vw - 24px))"
      initialValues={{ team: row.team }}
      modalProps={{
        destroyOnHidden: true,
        closable: !working,
        keyboard: !working,
        mask: { closable: false },
      }}
      onOpenChange={(open) => {
        if (!open) close();
      }}
      onValuesChange={(changed) => {
        setPreview(undefined);
        setError(undefined);
        if ('team' in changed || 'effective_from' in changed) {
          lookup.current += 1;
          setLookupError(undefined);
          form.setFieldValue('therapist', undefined);
          setCandidate(undefined);
        }
      }}
      submitter={{
        render: (props) => [
          <Button key="close" disabled={working} onClick={close}>
            关闭
          </Button>,
          <Button
            key="preview"
            type={preview ? 'default' : 'primary'}
            disabled={working || loadingTime}
            loading={working && !preview}
            onClick={() => props.form?.submit()}
          >
            {preview ? '重新预览' : '预览变更'}
          </Button>,
          <Button
            key="confirm"
            type="primary"
            disabled={!preview?.can_confirm || working}
            danger={action === 'clear' || action === 'withdraw'}
            loading={working && Boolean(preview)}
            onClick={async () => {
              if (!preview?.can_confirm || busy.current) return;
              busy.current = true;
              setWorking(true);
              setError(undefined);
              try {
                await mutate('confirm_change', { token: preview.token });
                message.success(`${actions[action]}已完成，已有预约保持原安排`);
                onSaved();
                onClose();
              } catch (reason) {
                setError(errorMessage(reason));
                setPreview(undefined);
              } finally {
                busy.current = false;
                setWorking(false);
              }
            }}
          >
            确认变更
          </Button>,
        ],
      }}
      onFinish={async (values) => {
        if (busy.current) return false;
        busy.current = true;
        setWorking(true);
        setError(undefined);
        setPreview(undefined);
        const data: Record<string, unknown> = {
          name: row.name,
          modified: row.modified,
          assignment_token: row.assignment_token,
          action,
          reason: values.reason,
        };
        if (choose || action === 'enqueue') data.team = values.team;
        if (choose) {
          data.therapist = values.therapist;
          data.effective_from = dayjs(values.effective_from).format(
            'YYYY-MM-DD HH:mm:00',
          );
        }
        try {
          setPreview(await mutate<Preview>('preview_change', data));
        } catch (reason) {
          setError(errorMessage(reason));
        } finally {
          busy.current = false;
          setWorking(false);
        }
        return false;
      }}
    >
      <ProCard size="small" variant="outlined" className={styles.changeSummary}>
        <Flex vertical gap={5}>
          <Flex justify="space-between" align="center" wrap gap={6}>
            <h3>{row.patient_name || row.patient}</h3>
            <Tag>{row.name}</Tag>
          </Flex>
          <Typography.Text strong>{row.therapy_type}</Typography.Text>
          <Typography.Text type="secondary">
            {[row.company, row.clinical_department].filter(Boolean).join(' · ')}
          </Typography.Text>
        </Flex>
      </ProCard>
      <OpsReviewSteps preview={Boolean(preview)} />
      {error && <Alert type="error" showIcon title={error} />}
      {clockError && (
        <Alert
          type="warning"
          showIcon
          title="未能读取站点时间"
          description={clockError}
          action={
            <Button
              size="small"
              disabled={working || loadingTime}
              onClick={() => {
                lookup.current += 1;
                setClockError(undefined);
                setLoadingTime(true);
                setPreview(undefined);
                setCandidate(undefined);
                form.setFieldsValue({
                  effective_from: undefined,
                  therapist: undefined,
                });
                setClockAttempt((attempt) => attempt + 1);
              }}
            >
              刷新生效时间
            </Button>
          }
        />
      )}
      {(choose || action === 'enqueue') && (
        <OpsSection title="分派设置" columns={2}>
          {(choose || action === 'enqueue') && (
            <ProFormSelect
              name="team"
              label="治疗组"
              rules={[{ required: true }]}
              params={{ name: row.name }}
              request={({ keyWords }) =>
                api<Choice[]>('teams', {
                  name: row.name,
                  keyword: keyWords || '',
                })
              }
              fieldProps={{
                showSearch: true,
                filterOption: false,
                notFoundContent:
                  '没有匹配的治疗组，请核对机构、科室和治疗组状态。',
              }}
              disabled={working}
            />
          )}
          {choose && (
            <>
              <ProFormDateTimePicker
                name="effective_from"
                label="分派生效时间"
                extra={`站点时区 ${options.timezone}`}
                rules={[{ required: true }]}
                fieldProps={{
                  format: 'YYYY-MM-DD HH:mm',
                  placeholder: loadingTime
                    ? '正在读取站点时间'
                    : '请选择生效时间',
                }}
                disabled={working || loadingTime}
              />
              <ProFormSelect
                name="therapist"
                label="责任治疗师"
                rules={[{ required: true }]}
                params={{ team, at, lookupAttempt }}
                extra={
                  !team || !at
                    ? '选择治疗组和生效时间后查询候选人。'
                    : undefined
                }
                request={async ({ keyWords }) => {
                  if (!team || !at) return [];
                  const requestId = ++lookup.current;
                  setLookupError(undefined);
                  try {
                    return await api<Choice[]>('people', {
                      name: row.name,
                      team,
                      effective_from: at,
                      keyword: keyWords || '',
                    });
                  } catch (reason) {
                    if (requestId === lookup.current)
                      setLookupError(errorMessage(reason));
                    return [];
                  }
                }}
                fieldProps={{
                  showSearch: true,
                  filterOption: false,
                  notFoundContent: lookupError
                    ? '候选人查询失败'
                    : '无匹配的治疗师。请核对治疗组成员有效期、人员项目对照及本次生效时间。',
                  placeholder: '搜索治疗师姓名',
                  onChange: (_, option) =>
                    setCandidate(
                      option && !Array.isArray(option)
                        ? (option as Choice)
                        : undefined,
                    ),
                }}
                disabled={working || loadingTime || !team || !at}
              />
              {lookupError && (
                <Alert
                  type="warning"
                  showIcon
                  title="无法查询责任治疗师"
                  description={lookupError}
                  action={
                    <Button
                      size="small"
                      disabled={working}
                      onClick={() => setLookupAttempt((value) => value + 1)}
                    >
                      重试
                    </Button>
                  }
                />
              )}
              {candidate && (
                <Alert
                  type="info"
                  showIcon
                  title={
                    candidate.has_shift === true
                      ? '未来7天可读取到该项目班次，具体预约时段仍须校验。'
                      : '未来7天尚未核实可预约班次，本次可以先确定责任人。'
                  }
                  description={
                    candidate.visible_booked_minutes == null
                      ? '当前权限下未核实预约工作量。'
                      : `未来7天可见的主责预约工作量：${candidate.visible_booked_minutes} 分钟；协作占用和其他冲突在具体预约时再次校验。`
                  }
                />
              )}
            </>
          )}
        </OpsSection>
      )}
      <OpsSection title="办理说明">
        <ProFormTextArea
          name="reason"
          rules={[
            { required: true, whitespace: true, message: '请填写办理原因' },
            { max: 1000 },
          ]}
          fieldProps={{
            placeholder: '填写本次分派变更的原因',
            'aria-label': '办理说明',
            rows: 3,
            maxLength: 1000,
          }}
          disabled={working}
        />
      </OpsSection>
      {preview && (
        <OpsReview>
          <div className={styles.reviewStack}>
            <div className={styles.previewGrid}>
              <ProCard size="small" variant="outlined" title="当前责任">
                <ProDescriptions
                  column={1}
                  columns={[
                    {
                      title: '责任治疗师',
                      render: () => preview.before.responsibility,
                    },
                    {
                      title: '治疗组',
                      render: () => preview.before.team_label,
                    },
                    {
                      title: '生效时间',
                      render: () => preview.before.effective_from || '—',
                    },
                  ]}
                />
              </ProCard>
              <ProCard size="small" variant="outlined" title="确认后">
                <ProDescriptions
                  column={1}
                  columns={[
                    {
                      title: '责任治疗师',
                      render: () => preview.after.responsibility || '撤回待办',
                    },
                    {
                      title: '治疗组',
                      render: () => preview.after.team_label || '—',
                    },
                    {
                      title: '生效时间',
                      render: () =>
                        preview.after.effective_from || '确认后生效',
                    },
                  ]}
                />
              </ProCard>
            </div>
            {preview.warnings.map((warning) => (
              <Alert key={warning} type="warning" showIcon title={warning} />
            ))}
          </div>
        </OpsReview>
      )}
    </ModalForm>
  );
}
