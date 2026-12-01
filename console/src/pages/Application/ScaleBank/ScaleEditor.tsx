import { AuditOutlined, ReadOutlined } from '@ant-design/icons';
import {
  Alert,
  App,
  Button,
  Drawer,
  Flex,
  Form,
  Grid,
  Input,
  InputNumber,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import { useEffect, useRef, useState } from 'react';
import { errorMessage } from '../ChargeCatalog/feedback';
import { DataSection, DataTitle, dataStyles } from '../DataWorkspace';
import RuleEditor from './RuleEditor';
import styles from './ScaleForm.module.css';
import * as S from './service';
import Trial from './Trial';

type EditItem = Omit<S.Item, 'options'> & {
  key: string;
  options: (S.Item['options'][number] & { key: string })[];
};
type FieldIssue = {
  tab: 'details' | 'items';
  field: string;
  message: string;
  item?: string;
};

function firstIssue(
  values: S.Values,
  items: EditItem[],
  submit: boolean,
): FieldIssue | undefined {
  if (!values.title.trim())
    return { tab: 'details', field: 'title', message: '请输入量表名称。' };
  if (!submit) return;
  if (!values.source_reference.trim())
    return {
      tab: 'details',
      field: 'source',
      message: '提交审核前请填写评分依据及权属。',
    };
  if (!values.reviewer)
    return {
      tab: 'details',
      field: 'reviewer',
      message: '请选择指定临床审核人。',
    };
  if (!items.length)
    return {
      tab: 'items',
      field: 'add',
      message: '请至少添加一道题，再提交审核。',
    };
  for (const [index, item] of items.entries()) {
    const issue = (field: string, message: string): FieldIssue => ({
      tab: 'items',
      item: item.key,
      field: `${field}-${item.key}`,
      message: `第 ${index + 1} 题：${message}`,
    });
    if (!item.parameter.trim()) return issue('name', '请输入题目。');
    if (item.kind === 'Range') {
      if (item.minimum == null) return issue('min', '请填写最低分。');
      if (item.maximum == null || item.maximum < item.minimum)
        return issue('max', '最高分须填写且不小于最低分。');
    } else {
      if (!item.options.length)
        return issue('option-add', '请添加至少一个分值选项。');
      const scores = new Set<number>();
      for (const [position, option] of item.options.entries()) {
        if (option.score == null || scores.has(option.score))
          return issue(
            `score-${option.key}`,
            `选项 ${position + 1} 的分值须填写且不可重复。`,
          );
        if (!option.label.trim())
          return issue(
            `label-${option.key}`,
            `请填写选项 ${position + 1} 的分值说明。`,
          );
        scores.add(option.score);
      }
    }
  }
  return undefined;
}
const newItem = (): EditItem => ({
  key: crypto.randomUUID(),
  parameter: '',
  description: '',
  kind: 'Range',
  minimum: null,
  maximum: null,
  options: [],
});
const methodOptions = [
  { label: '整数区间', value: 'Range' },
  { label: '固定分值', value: 'Choices' },
];

export default function ScaleEditor({
  data,
  onClose,
  onSave,
  onSubmit,
}: {
  data: S.EditorData;
  onClose: () => void;
  onSave: () => void;
  onSubmit: (name: string) => void;
}) {
  const { modal, message } = App.useApp();
  const phone = Grid.useBreakpoint().sm === false;
  const [values, setValues] = useState(data.values);
  const [items, setItems] = useState<EditItem[]>(() =>
    data.values.items.map((item) => ({
      ...item,
      key: crypto.randomUUID(),
      options: item.options.map((option) => ({
        ...option,
        key: crypto.randomUUID(),
      })),
    })),
  );
  const [profile, setProfile] = useState(data.profile);
  const [request] = useState(() => crypto.randomUUID());
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [tab, setTab] = useState(
    data.template || data.profile ? 'items' : 'details',
  );
  const [expanded, setExpanded] = useState<React.Key[]>([]);
  const lastRules = useRef(data.values.rules);
  const [issue, setIssue] = useState<FieldIssue>();
  useEffect(() => {
    if (!issue) return;
    const frame = requestAnimationFrame(() => {
      document.getElementById(`scale-editor-${issue.field}`)?.focus();
    });
    return () => cancelAnimationFrame(frame);
  }, [issue]);
  const clearIssue = () => {
    setIssue(undefined);
    setError('');
  };
  const payload: S.Values = {
    ...values,
    items: items.map(({ key: _key, options, ...item }) => ({
      ...item,
      options: options.map(({ key: _optionKey, ...option }) => option),
    })),
  };
  const bounds = S.totalRange(items);
  const change = (patch: Partial<S.Values>) => {
    clearIssue();
    setValues((old) => ({ ...old, ...patch }));
    setDirty(true);
  };
  const updateItems = (next: EditItem[]) => {
    clearIssue();
    setItems(next);
    setDirty(true);
  };
  const updateItem = (key: string, patch: Partial<EditItem>) =>
    updateItems(
      items.map((item) => (item.key === key ? { ...item, ...patch } : item)),
    );
  const close = () => {
    if (!dirty) {
      onClose();
      return;
    }
    modal.confirm({
      title: '关闭修订并放弃未保存的修改？',
      okText: '放弃并关闭',
      cancelText: '继续编辑',
      onOk: onClose,
    });
  };
  const persist = async (submit: boolean) => {
    if (busy) return;
    const issue = firstIssue(values, items, submit);
    if (issue) {
      setTab(issue.tab);
      setIssue(issue);
      if (issue.item) setExpanded([issue.item]);
      setError(issue.message);
      return;
    }
    setBusy(true);
    setError('');
    try {
      const saved =
        dirty || !profile
          ? await S.save({
              name: profile?.name,
              modified: profile?.modified,
              template: data.template,
              stamp: data.stamp,
              values: payload,
              request_id: request,
            })
          : null;
      const current = saved?.profile ?? profile;
      if (!current) throw new Error('草稿保存结果为空，请重试。');
      setProfile(current);
      setDirty(false);
      onSave();
      if (submit) {
        const version = await S.submit({
          name: current.name,
          modified: current.modified,
        });
        message.success('已提交审核');
        onSubmit(version.profile.name);
      } else {
        message.success('量表草稿已保存');
      }
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const move = (index: number, offset: number) => {
    const next = [...items];
    [next[index], next[index + offset]] = [next[index + offset], next[index]];
    updateItems(next);
  };
  return (
    <Drawer
      open
      title={data.template ? '修订量表' : '新建量表'}
      size="min(900px, 100vw)"
      mask={{ closable: false }}
      keyboard={!busy}
      closable={{ disabled: busy }}
      onClose={close}
      footer={
        <Flex justify="flex-end" gap={8} wrap>
          <Button disabled={busy} onClick={close}>
            取消
          </Button>
          <Button
            disabled={busy || (!dirty && !!profile)}
            onClick={() => persist(false)}
          >
            保存草稿
          </Button>
          <Button type="primary" loading={busy} onClick={() => persist(true)}>
            提交审核
          </Button>
        </Flex>
      }
    >
      <Flex vertical gap={12}>
        <Space wrap>
          <DataTitle icon={<ReadOutlined />} count={items.length}>
            {values.title || '新建量表'}
          </DataTitle>
          <Tag>{profile ? `V${profile.version} 草稿` : '未保存'}</Tag>
        </Space>
        {error && <Alert type="error" showIcon title={error} />}
        <Tabs
          activeKey={tab}
          onChange={setTab}
          destroyOnHidden
          items={[
            {
              key: 'items',
              label: '题目与评分',
              children: (
                <Flex vertical gap={12}>
                  <Flex justify="space-between" align="center" gap={8} wrap>
                    <Button
                      id="scale-editor-add"
                      disabled={busy || items.length >= 500}
                      onClick={() => {
                        const item = newItem();
                        updateItems([...items, item]);
                        setExpanded([item.key]);
                      }}
                    >
                      新增题目
                    </Button>
                    <Typography.Text type="secondary">
                      {items.length} 道题
                      {bounds ? ` · 总分范围 ${bounds.join('–')} 分` : ''}
                    </Typography.Text>
                  </Flex>
                  <Table<EditItem>
                    className={styles.questions}
                    size="small"
                    rowKey="key"
                    dataSource={items}
                    pagination={false}
                    scroll={phone ? undefined : { x: 625 }}
                    locale={{ emptyText: '点击新增题目开始编制' }}
                    expandable={{
                      expandedRowKeys: expanded,
                      onExpandedRowsChange: (keys) => setExpanded([...keys]),
                      expandedRowRender: (item, index) => (
                        <Flex vertical gap={8}>
                          <Input.TextArea
                            aria-label={`第 ${index + 1} 题评分说明`}
                            placeholder="评分说明"
                            value={item.description}
                            maxLength={3000}
                            disabled={busy}
                            onChange={(event) =>
                              updateItem(item.key, {
                                description: event.target.value,
                              })
                            }
                          />
                          {item.kind === 'Range' ? (
                            <Space wrap>
                              <InputNumber
                                id={`scale-editor-min-${item.key}`}
                                aria-label="最低分"
                                placeholder="最低分"
                                precision={0}
                                min={-100000}
                                max={100000}
                                value={item.minimum}
                                disabled={busy}
                                onChange={(minimum) =>
                                  updateItem(item.key, { minimum })
                                }
                              />
                              <InputNumber
                                id={`scale-editor-max-${item.key}`}
                                aria-label="最高分"
                                placeholder="最高分"
                                precision={0}
                                min={-100000}
                                max={100000}
                                value={item.maximum}
                                disabled={busy}
                                onChange={(maximum) =>
                                  updateItem(item.key, { maximum })
                                }
                              />
                            </Space>
                          ) : (
                            <>
                              {item.options.map((option, optionIndex) => (
                                <Space key={option.key} wrap>
                                  <InputNumber
                                    id={`scale-editor-score-${option.key}-${item.key}`}
                                    aria-label={`选项 ${optionIndex + 1} 分值`}
                                    placeholder="分值"
                                    precision={0}
                                    min={-100000}
                                    max={100000}
                                    value={option.score}
                                    disabled={busy}
                                    onChange={(score) =>
                                      updateItem(item.key, {
                                        options: item.options.map(
                                          (row, index) =>
                                            index === optionIndex
                                              ? { ...row, score }
                                              : row,
                                        ),
                                      })
                                    }
                                  />
                                  <Input
                                    id={`scale-editor-label-${option.key}-${item.key}`}
                                    aria-label={`选项 ${optionIndex + 1} 说明`}
                                    placeholder="分值说明"
                                    maxLength={500}
                                    disabled={busy}
                                    value={option.label}
                                    onChange={(event) =>
                                      updateItem(item.key, {
                                        options: item.options.map(
                                          (row, index) =>
                                            index === optionIndex
                                              ? {
                                                  ...row,
                                                  label: event.target.value,
                                                }
                                              : row,
                                        ),
                                      })
                                    }
                                  />
                                  <Button
                                    type="link"
                                    danger
                                    disabled={busy}
                                    onClick={() =>
                                      updateItem(item.key, {
                                        options: item.options.filter(
                                          (_, index) => index !== optionIndex,
                                        ),
                                      })
                                    }
                                  >
                                    删除选项
                                  </Button>
                                </Space>
                              ))}
                              <Button
                                type="dashed"
                                id={`scale-editor-option-add-${item.key}`}
                                disabled={busy || item.options.length >= 30}
                                onClick={() =>
                                  updateItem(item.key, {
                                    options: [
                                      ...item.options,
                                      {
                                        key: crypto.randomUUID(),
                                        score: null,
                                        label: '',
                                      },
                                    ],
                                  })
                                }
                              >
                                新增分值选项
                              </Button>
                            </>
                          )}
                        </Flex>
                      ),
                    }}
                    columns={[
                      {
                        title: '顺序',
                        width: 56,
                        render: (_, __, index) => index + 1,
                      },
                      {
                        title: '题目',
                        render: (_, item, index) => (
                          <Input
                            id={`scale-editor-name-${item.key}`}
                            aria-label={`第 ${index + 1} 题题目`}
                            placeholder="输入题目"
                            maxLength={140}
                            value={item.parameter}
                            disabled={busy}
                            onChange={(event) =>
                              updateItem(item.key, {
                                parameter: event.target.value,
                              })
                            }
                          />
                        ),
                      },
                      {
                        title: '计分方式',
                        width: 124,
                        render: (_, item) => (
                          <Select
                            aria-label={`${item.parameter || '此题'}计分方式`}
                            value={item.kind}
                            options={methodOptions}
                            disabled={busy}
                            style={{ width: '100%' }}
                            onChange={(kind) => {
                              updateItem(item.key, { kind });
                              setExpanded((keys) => [
                                ...new Set([...keys, item.key]),
                              ]);
                            }}
                          />
                        ),
                      },
                      {
                        title: '分值',
                        width: 74,
                        render: (_, item) =>
                          S.itemRange(item)?.join('–') || '—',
                      },
                      {
                        title: '操作',
                        width: 152,
                        render: (_, item, index) => (
                          <Space size={0}>
                            <Button
                              type="link"
                              size="small"
                              disabled={busy || index === 0}
                              onClick={() => move(index, -1)}
                            >
                              上移
                            </Button>
                            <Button
                              type="link"
                              size="small"
                              disabled={busy || index === items.length - 1}
                              onClick={() => move(index, 1)}
                            >
                              下移
                            </Button>
                            <Button
                              type="link"
                              danger
                              size="small"
                              disabled={busy}
                              onClick={() =>
                                updateItems(
                                  items.filter((row) => row.key !== item.key),
                                )
                              }
                            >
                              删除
                            </Button>
                          </Space>
                        ),
                      },
                    ]}
                  />
                </Flex>
              ),
            },
            {
              key: 'details',
              label: '量表信息',
              children: (
                <Form layout="vertical" disabled={busy}>
                  <DataSection title="量表定义" icon={<ReadOutlined />}>
                    <Form.Item label="量表名称" required>
                      <Input
                        id="scale-editor-title"
                        aria-label="量表名称"
                        maxLength={140}
                        value={values.title}
                        onChange={(event) =>
                          change({ title: event.target.value })
                        }
                      />
                    </Form.Item>
                    <Form.Item label="量表说明与适用范围">
                      <Input.TextArea
                        aria-label="量表说明与适用范围"
                        rows={3}
                        maxLength={4000}
                        value={values.description}
                        onChange={(event) =>
                          change({ description: event.target.value })
                        }
                      />
                    </Form.Item>
                  </DataSection>
                  <DataSection title="编制与审核" icon={<AuditOutlined />}>
                    <Typography.Paragraph type="secondary">
                      评分依据与审核人可在草稿阶段补充，提交审核时须填写。
                    </Typography.Paragraph>
                    <div className={dataStyles.fields}>
                      <Form.Item label="评分依据及权属" required>
                        <Input.TextArea
                          id="scale-editor-source"
                          aria-label="评分依据及权属"
                          rows={3}
                          maxLength={4000}
                          value={values.source_reference}
                          onChange={(event) =>
                            change({ source_reference: event.target.value })
                          }
                        />
                      </Form.Item>
                      <Form.Item label="指定临床审核人" required>
                        <Select
                          id="scale-editor-reviewer"
                          aria-label="指定临床审核人"
                          showSearch={{ optionFilterProp: 'label' }}
                          value={values.reviewer || undefined}
                          options={data.reviewers.map(({ name, label }) => ({
                            value: name,
                            label,
                          }))}
                          onChange={(reviewer) => change({ reviewer })}
                        />
                      </Form.Item>
                    </div>
                  </DataSection>
                </Form>
              ),
            },
            {
              key: 'advanced',
              label: '规则配置',
              children: (
                <RuleEditor
                  items={items}
                  value={values.rules}
                  disabled={busy}
                  previousRules={lastRules.current}
                  onChange={(rules) => {
                    if (rules) lastRules.current = rules;
                    change({ rules });
                  }}
                />
              ),
            },
            {
              key: 'trial',
              label: '预览试算',
              children: (
                <Trial
                  items={items}
                  rules={values.rules}
                  source={{ template: data.template, values: payload }}
                />
              ),
            },
          ]}
        />
      </Flex>
    </Drawer>
  );
}
