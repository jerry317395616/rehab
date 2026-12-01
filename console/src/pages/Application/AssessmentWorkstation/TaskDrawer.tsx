import {
  AuditOutlined,
  FormOutlined,
  ProfileOutlined,
  ReadOutlined,
} from '@ant-design/icons';
import {
  Alert,
  Button,
  Drawer,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Progress,
  Select,
  Space,
  Spin,
  Tag,
  Typography,
} from 'antd';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { errorMessage } from '../ChargeCatalog/feedback';
import {
  ClinicalSection,
  ClinicalTitle,
} from '../PatientIntake/ClinicalSection';
import styles from '../PatientIntake/clinical.module.css';
import * as S from './service';

export default function TaskDrawer({
  name,
  close,
  saved,
}: {
  name: string;
  close: () => void;
  saved: () => void;
}) {
  const [data, setData] = useState<S.Workspace>();
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [revision, reload] = useState(0);
  const [modal, holder] = Modal.useModal();
  useEffect(() => {
    let current = true;
    setError('');
    setNotice('');
    setData(undefined);
    S.workspace(name)
      .then((value) => {
        if (!current) return;
        try {
          value.task.responses.forEach(S.scoreOptions);
          setData(value);
        } catch {
          setError('冻结的量表选项无法读取，请核对量表版本。');
        }
      })
      .catch((reason) => {
        if (current) setError(errorMessage(reason));
      });
    return () => {
      current = false;
    };
  }, [name, revision]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);
  const leave = (action: () => void) => {
    if (busy) return;
    if (!dirty) {
      action();
      return;
    }
    modal.confirm({
      title: '放弃未保存的评估内容？',
      okText: '放弃修改',
      cancelText: '继续填写',
      onOk: () => {
        setDirty(false);
        action();
      },
    });
  };
  return (
    <Drawer
      open
      size="min(820px, 100vw)"
      title={<ClinicalTitle icon={<AuditOutlined />}>患者评估</ClinicalTitle>}
      onClose={() => leave(close)}
      keyboard={!busy}
      extra={
        <Button
          disabled={busy}
          onClick={() => leave(() => reload((v) => v + 1))}
        >
          重新载入
        </Button>
      }
    >
      {holder}
      {error && <Alert showIcon type="error" title={error} />}
      {notice && !dirty && <Alert showIcon type="success" title={notice} />}
      {!error && !data && <Spin />}
      {data && (
        <AssessmentForm
          key={data.task.modified}
          data={data}
          busy={busy}
          setBusy={setBusy}
          dirty={dirty}
          setDirty={setDirty}
          completed={(result) => {
            setData({ ...data, ...result });
            setDirty(false);
            setNotice(
              result.task.status === 'Completed'
                ? '评估已提交'
                : '评估草稿已保存',
            );
            saved();
          }}
        />
      )}
    </Drawer>
  );
}

type FormProps = {
  data: S.Workspace;
  busy: boolean;
  setBusy: (v: boolean) => void;
  dirty: boolean;
  setDirty: (v: boolean) => void;
  completed: (result: S.TaskResult) => void;
};

function AssessmentForm({
  data,
  busy,
  setBusy,
  dirty,
  setDirty,
  completed,
}: FormProps) {
  const { task, capabilities, identity } = data;
  const fieldPrefix = useId();
  const [scores, setScores] = useState(() => S.initialScores(task.responses));
  const [assessed, setAssessed] = useState(task.assessed_at || '');
  const [conclusion, setConclusion] = useState(task.conclusion || '');
  const [recommendations, setRecommendations] = useState(
    task.recommendations || '',
  );
  const [error, setError] = useState('');
  const [ruleError, setRuleError] = useState('');
  const [preview, setPreview] = useState<{
    answers: S.Answer[];
    result: S.RuleResult;
  }>();
  const pending = useRef(false);
  const editable = capabilities.can_edit;
  const advanced = !!task.rule_context;
  const answers = useMemo(
    () => S.answerRows(task.responses, scores),
    [task.responses, scores],
  );
  useEffect(() => {
    if (!editable || !advanced) return;
    let current = true;
    setRuleError('');
    const timer = window.setTimeout(() => {
      S.previewRules(task.name, task.modified, answers)
        .then((result) => {
          if (!current) return;
          const cleared = S.answerRows(task.responses, scores, result);
          if (cleared.some((row, i) => row.score !== answers[i].score)) {
            setScores(
              Object.fromEntries(cleared.map((row) => [row.idx, row.score])),
            );
          } else setPreview({ answers, result });
        })
        .catch((reason) => {
          if (current) setRuleError(errorMessage(reason));
        });
    }, 200);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [
    editable,
    advanced,
    task.name,
    task.modified,
    task.responses,
    answers,
    scores,
  ]);
  const rule = editable
    ? preview?.answers === answers
      ? preview.result
      : undefined
    : task.rule_result;
  const score = !editable
    ? task.total_score
    : advanced
      ? rule?.total
      : answers.reduce((sum, row) => sum + (row.score ?? 0), 0);
  const ready = advanced
    ? rule?.ready
    : answers.length > 0 && answers.every((row) => row.answered);
  const activeCount = rule?.active ?? task.responses.length;
  const answeredCount =
    rule?.answered ?? answers.filter((row) => row.answered).length;
  const missing = advanced
    ? rule?.trace.find((row) => row.required && row.state === 'Unanswered')?.idx
    : answers.find((row) => !row.answered)?.idx;
  function focusField(field: string) {
    requestAnimationFrame(() => {
      const element = document.getElementById(`${fieldPrefix}-${field}`);
      element?.scrollIntoView({ block: 'center' });
      element?.focus({ preventScroll: true });
    });
  }
  const locked = !editable || busy;
  const mark = () => {
    setDirty(true);
    setError('');
  };
  const save = async (submit: boolean) => {
    if (pending.current || !editable || (advanced && !rule)) return;
    if (
      submit &&
      (!capabilities.can_submit || !ready || !assessed || !conclusion.trim())
    ) {
      setError('请完成量表要求的作答，并填写实际评估时间和评估结论。');
      if (missing != null) focusField(String(missing));
      else if (!assessed) focusField('time');
      else if (!conclusion.trim()) focusField('conclusion');
      return;
    }
    pending.current = true;
    setBusy(true);
    setError('');
    try {
      const result = await S.writeAssessment(submit, {
        name: task.name,
        expected_modified: task.modified,
        responses: S.answerRows(task.responses, scores, rule),
        assessed_at: assessed,
        conclusion: conclusion.trim(),
        recommendations: recommendations.trim(),
      });
      completed(result);
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  return (
    <div className={styles.workspace}>
      <ClinicalSection
        title={identity.patient_name}
        icon={<ProfileOutlined />}
        extra={
          <Tag color={editable ? 'processing' : 'default'}>
            {S.statuses[task.status] || task.status}
          </Tag>
        }
      >
        <Space wrap>
          <span>患者编号 {identity.name}</span>
          <span>
            {identity.scope_label} {identity.episode?.name}
          </span>
          <Tag>{S.stages[task.stage] || task.stage}</Tag>
        </Space>
      </ClinicalSection>
      {error && <Alert showIcon type="error" title={error} />}
      {ruleError && <Alert showIcon type="error" title={ruleError} />}
      <Form layout="vertical" disabled={locked} className={styles.workspace}>
        <ClinicalSection
          title={task.assessment_template}
          icon={<ReadOutlined />}
          extra={
            <Typography.Text type="secondary">
              {task.responses.length} 道题
            </Typography.Text>
          }
        >
          {editable && (!advanced || rule) && (
            <div className={styles.scoreProgress}>
              <div>
                <strong>
                  已作答 {answeredCount} / {activeCount}
                </strong>
                {missing != null && (
                  <Button
                    type="link"
                    size="small"
                    onClick={() => focusField(String(missing))}
                  >
                    定位未答必填题
                  </Button>
                )}
              </div>
              <Progress
                percent={
                  activeCount
                    ? Math.round((answeredCount / activeCount) * 100)
                    : 0
                }
                size="small"
                showInfo={false}
              />
            </div>
          )}
          {task.responses.map((question) => {
            const trace = rule?.trace.find((row) => row.idx === question.idx);
            const skipped = trace?.state === 'Skipped';
            const options = S.scoreOptions(question);
            const label = `${question.idx}. ${question.parameter}`;
            const update = (value: number | null | undefined) => {
              setScores((previous) => ({
                ...previous,
                [question.idx]: value ?? null,
              }));
              mark();
            };
            return (
              <div key={question.idx} className={styles.questionRow}>
                <Form.Item
                  htmlFor={`${fieldPrefix}-${question.idx}`}
                  label={label}
                  required={editable && (advanced ? trace?.required : true)}
                  extra={question.description}
                >
                  {skipped ? (
                    <Typography.Text type="secondary">
                      按量表规则跳过
                    </Typography.Text>
                  ) : options.length ? (
                    <Select
                      id={`${fieldPrefix}-${question.idx}`}
                      aria-label={label}
                      placeholder="选择评分"
                      value={scores[question.idx] ?? undefined}
                      options={options}
                      allowClear
                      onChange={update}
                    />
                  ) : (
                    <InputNumber
                      id={`${fieldPrefix}-${question.idx}`}
                      aria-label={label}
                      placeholder={`${question.minimum_score}～${question.maximum_score} 分`}
                      value={scores[question.idx]}
                      min={question.minimum_score}
                      max={question.maximum_score}
                      precision={0}
                      style={{ width: '100%' }}
                      onChange={update}
                    />
                  )}
                </Form.Item>
              </div>
            );
          })}
        </ClinicalSection>
        <ClinicalSection title="评估记录" icon={<FormOutlined />}>
          <Form.Item
            label={`实际评估时间（${data.timezone}）`}
            required={editable}
          >
            <Input
              id={`${fieldPrefix}-time`}
              aria-label="实际评估时间"
              type="datetime-local"
              step={1}
              value={assessed.slice(0, 19).replace(' ', 'T')}
              onChange={(e) => {
                setAssessed(e.target.value.replace('T', ' '));
                mark();
              }}
            />
          </Form.Item>
          <Form.Item label="评估结论" required={editable}>
            <Input.TextArea
              id={`${fieldPrefix}-conclusion`}
              aria-label="评估结论"
              autoSize={{ minRows: 3, maxRows: 9 }}
              value={conclusion}
              onChange={(e) => {
                setConclusion(e.target.value);
                mark();
              }}
            />
          </Form.Item>
          <Form.Item label="康复建议">
            <Input.TextArea
              aria-label="康复建议"
              autoSize
              value={recommendations}
              onChange={(e) => {
                setRecommendations(e.target.value);
                mark();
              }}
            />
          </Form.Item>
        </ClinicalSection>
      </Form>
      <div className={styles.footer}>
        <Space wrap>
          <strong>
            {editable ? '当前得分' : '评估得分'} {score ?? '—'}
          </strong>
          {rule?.grades?.total?.label}
          {rule?.norm?.status === 'Matched' && (
            <span>标准分 {rule.norm.value}</span>
          )}
          {rule?.dimensions.map((row) => (
            <span key={row.label}>
              {row.label} {row.score}
            </span>
          ))}
          {editable && advanced && !rule && !ruleError && <Spin size="small" />}
        </Space>
        {editable && (
          <Space>
            <Button
              disabled={!dirty || busy || (advanced && !rule)}
              onClick={() => save(false)}
            >
              保存草稿
            </Button>
            {capabilities.can_submit && (
              <Popconfirm
                title="提交并归档本次评估？"
                description="提交后评分与结论将锁定。"
                okText="确认提交"
                cancelText="继续填写"
                onConfirm={() => save(true)}
              >
                <Button
                  type="primary"
                  loading={busy}
                  disabled={advanced && !rule}
                >
                  提交评估
                </Button>
              </Popconfirm>
            )}
          </Space>
        )}
      </div>
    </div>
  );
}
