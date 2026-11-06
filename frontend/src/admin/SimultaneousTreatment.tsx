import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import {
  Alert,
  App,
  Button,
  Checkbox,
  Input,
  Modal,
  Select,
  Space,
  Spin,
  Table,
  Tag,
  Typography,
} from 'antd';
import { useState } from 'react';
import { useRemote } from '../patient/shared';
import { api } from '../services/api';
import type { ProjectChoice, TherapyOptions } from './TherapyProjectFields';

type Group = { label: string; enabled: boolean; projects: string[] };
type Data = { groups: Group[]; version?: string; can_edit: boolean };

function CombinationEditor({
  data,
  choices,
  onClose,
}: {
  data: Data;
  choices: ProjectChoice[];
  onClose: () => void;
}) {
  const { message } = App.useApp();
  const [groups, setGroups] = useState(data.groups);
  const [selected, setSelected] = useState(0);
  const [saving, setSaving] = useState(false);
  const active = groups[selected];
  const update = (index: number, change: Partial<Group>) =>
    setGroups((prior) => prior.map((group, row) => (row === index ? { ...group, ...change } : group)));
  const rows = (active?.projects || []).map((value, index) => ({ value, index }));
  const readOnly = !data.can_edit;
  return (
    <Modal
      open
      title="设置同时执行"
      width={850}
      okText="保存"
      cancelText={readOnly ? '关闭' : '取消'}
      okButtonProps={{ style: readOnly ? { display: 'none' } : undefined }}
      confirmLoading={saving}
      onCancel={() => !saving && onClose()}
      onOk={async () => {
        setSaving(true);
        try {
          await api('admin_project_api.save_combinations', { groups, expected_version: data.version }, true);
          message.success('同时执行组合已保存');
          onClose();
        } catch (error) {
          message.error((error as Error).message);
        } finally {
          setSaving(false);
        }
      }}
    >
      <Space orientation="vertical" className="admin11-combinations">
        <Alert
          type="info"
          showIcon
          title="在此登记同一患者可考虑同时执行的治疗项目组合。预约仍按当前的患者、人员、场地和设备冲突规则核验。"
        />
        {!readOnly && (
          <Button
            icon={<PlusOutlined />}
            disabled={groups.length >= 50}
            onClick={() => {
              setSelected(groups.length);
              setGroups([...groups, { label: '', enabled: true, projects: [] }]);
            }}
          >
            新增组合
          </Button>
        )}
        <Table
          size="small"
          pagination={false}
          rowKey="index"
          dataSource={groups.map((group, index) => ({ ...group, index }))}
          rowSelection={{
            type: 'radio',
            selectedRowKeys: active ? [selected] : [],
            onChange: (keys) => setSelected(Number(keys[0])),
          }}
          columns={[
            { title: '序号', dataIndex: 'index', width: 60, render: (index: number) => index + 1 },
            {
              title: '组合名称',
              render: (_, row) => (
                <Input
                  aria-label="组合名称"
                  maxLength={80}
                  value={row.label}
                  readOnly={readOnly}
                  onChange={(event) => update(row.index, { label: event.target.value })}
                />
              ),
            },
            {
              title: '是否启用',
              width: 100,
              render: (_, row) => (
                <Space>
                  <Checkbox
                    aria-label="启用组合"
                    checked={row.enabled}
                    disabled={readOnly}
                    onChange={(event) => update(row.index, { enabled: event.target.checked })}
                  />
                  {row.enabled &&
                    row.projects.some((name) =>
                      choices.some((choice) => choice.value === name && choice.disabled),
                    ) && <Tag color="warning">含停用项目</Tag>}
                </Space>
              ),
            },
            {
              title: '操作',
              width: 95,
              render: (_, row) =>
                !readOnly && (
                  <Button
                    type="link"
                    danger
                    icon={<DeleteOutlined />}
                    onClick={() => {
                      const next = groups.filter((_, index) => index !== row.index);
                      setGroups(next);
                      setSelected(Math.max(0, Math.min(row.index, next.length - 1)));
                    }}
                  >
                    删除
                  </Button>
                ),
            },
          ]}
        />
        {active && (
          <>
            <Space>
              <Typography.Text strong>{active.label || '当前组合'} · 治疗项目</Typography.Text>
              {!readOnly && (
                <Button
                  icon={<PlusOutlined />}
                  disabled={rows.length >= 30}
                  onClick={() => update(selected, { projects: [...active.projects, ''] })}
                >
                  新增项目
                </Button>
              )}
            </Space>
            <Table
              size="small"
              pagination={false}
              rowKey="index"
              dataSource={rows}
              columns={[
                {
                  title: '治疗类型',
                  width: 150,
                  render: (_, row) => choices.find((item) => item.value === row.value)?.category || '—',
                },
                {
                  title: '治疗项目',
                  render: (_, row) => (
                    <Select
                      aria-label="组合治疗项目"
                      showSearch={{ optionFilterProp: 'label' }}
                      style={{ width: '100%', minWidth: 240 }}
                      value={row.value || undefined}
                      disabled={readOnly}
                      options={[
                        ...(row.value && !choices.some((choice) => choice.value === row.value)
                          ? [{ value: row.value, label: row.value }]
                          : []),
                        ...choices
                          .filter((item) => !item.disabled || item.value === row.value)
                          .map((item) => ({
                            value: item.value,
                            label: `${item.category} / ${item.label}${item.disabled ? '（已停用）' : ''}`,
                            disabled:
                              !!item.disabled ||
                              rows.some((other) => other.index !== row.index && other.value === item.value),
                          })),
                      ]}
                      onChange={(value) =>
                        update(selected, {
                          projects: active.projects.map((project, index) =>
                            index === row.index ? value : project,
                          ),
                        })
                      }
                    />
                  ),
                },
                {
                  title: '默认时长（分钟）',
                  width: 140,
                  render: (_, row) => choices.find((item) => item.value === row.value)?.duration ?? '—',
                },
                {
                  title: '操作',
                  width: 95,
                  render: (_, row) =>
                    !readOnly && (
                      <Button
                        type="link"
                        danger
                        icon={<DeleteOutlined />}
                        onClick={() =>
                          update(selected, {
                            projects: active.projects.filter((_, index) => index !== row.index),
                          })
                        }
                      >
                        移除
                      </Button>
                    ),
                },
              ]}
            />
          </>
        )}
      </Space>
    </Modal>
  );
}

export default function SimultaneousTreatment({ onClose }: { onClose: () => void }) {
  const remote = useRemote(
    () =>
      Promise.all([
        api<Data>('admin_project_api.combinations'),
        api<TherapyOptions>('admin_project_api.therapy_options'),
      ]),
    [],
  );
  if (remote.data)
    return <CombinationEditor data={remote.data[0]} choices={remote.data[1].projects} onClose={onClose} />;
  return (
    <Modal title="设置同时执行" open footer={null} onCancel={onClose}>
      {remote.error ? <Alert title={remote.error} type="error" /> : <Spin />}
    </Modal>
  );
}
