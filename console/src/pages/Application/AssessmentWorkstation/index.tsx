import { Alert, Button, Input, Select, Space, Table } from 'antd';
import { useEffect, useState } from 'react';
import { errorMessage } from '../ChargeCatalog/feedback';
import * as S from './service';
import TaskDrawer from './TaskDrawer';

export default function AssessmentWorkstation() {
  const [filters, setFilters] = useState<S.QueueFilters>({
    search: '',
    scope: 'mine',
    view: 'pending',
    page: 1,
  });
  const [revision, refresh] = useState(0);
  const [result, setResult] = useState<{
    tasks: S.Task[];
    has_more: boolean;
  }>();
  const [selected, open] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let current = true;
    setLoading(true);
    setError('');
    setResult(undefined);
    S.listTasks(filters)
      .then((value) => {
        if (!current) return;
        if (!value.tasks.length && filters.page > 1) {
          setFilters((previous) => ({ ...previous, page: previous.page - 1 }));
        } else setResult(value);
      })
      .catch((reason) => {
        if (current) setError(errorMessage(reason));
      })
      .finally(() => {
        if (current) setLoading(false);
      });
    return () => {
      current = false;
    };
  }, [filters, revision]);
  const filter = (change: Partial<S.QueueFilters>) =>
    setFilters((previous) => ({ ...previous, page: 1, ...change }));
  return (
    <Space orientation="vertical" size="middle" style={{ width: '100%' }}>
      <Space wrap>
        <Input.Search
          aria-label="搜索评估任务"
          placeholder="患者、量表或任务编号"
          allowClear
          maxLength={100}
          onSearch={(search) => filter({ search: search.trim() })}
        />
        <Select
          aria-label="任务范围"
          value={filters.scope}
          options={[
            { value: 'mine', label: '分配给我' },
            { value: 'visible', label: '授权范围' },
          ]}
          onChange={(scope) => filter({ scope })}
        />
        <Select
          aria-label="任务状态"
          value={filters.view}
          options={[
            { value: 'pending', label: '待处理' },
            { value: 'today', label: '今日到期' },
            { value: 'progress', label: '填写中' },
            { value: 'results', label: '已完成' },
            { value: 'all', label: '全部状态' },
          ]}
          onChange={(view) => filter({ view })}
        />
        <Button onClick={() => refresh((value) => value + 1)}>刷新</Button>
      </Space>
      {error && <Alert showIcon type="error" title={error} />}
      <Table<S.Task>
        rowKey="name"
        loading={loading}
        dataSource={result?.tasks || []}
        pagination={false}
        scroll={{ x: 850 }}
        columns={[
          {
            title: '患者',
            dataIndex: 'patient_name',
            render: (v, row) => (
              <>
                {v || row.patient}
                <br />
                {v && row.patient}
              </>
            ),
          },
          { title: '评估量表', dataIndex: 'assessment_template' },
          {
            title: '阶段',
            dataIndex: 'stage',
            render: (v) => S.stages[v] || v,
          },
          { title: '截止日期', dataIndex: 'due_date' },
          { title: '执行人', dataIndex: 'assigned_to' },
          {
            title: '状态',
            dataIndex: 'status',
            render: (v) => S.statuses[v] || v,
          },
          {
            title: '操作',
            render: (_, row) => (
              <Button type="link" onClick={() => open(row.name)}>
                打开评估
              </Button>
            ),
          },
        ]}
      />
      <Space>
        <Button
          disabled={loading || filters.page === 1}
          onClick={() => filter({ page: filters.page - 1 })}
        >
          上一页
        </Button>
        第 {filters.page} 页
        <Button
          disabled={loading || !result?.has_more}
          onClick={() => filter({ page: filters.page + 1 })}
        >
          下一页
        </Button>
      </Space>
      {selected && (
        <TaskDrawer
          key={selected}
          name={selected}
          close={() => open('')}
          saved={() => refresh((value) => value + 1)}
        />
      )}
    </Space>
  );
}
