import { AuditOutlined, ReloadOutlined } from '@ant-design/icons';
import { ProTable } from '@ant-design/pro-components';
import { Alert, Button, Empty, Grid, Input, Select, Tabs, Tag } from 'antd';
import { useEffect, useState } from 'react';
import { errorMessage } from '../ChargeCatalog/feedback';
import { ClinicalSection } from '../PatientIntake/ClinicalSection';
import styles from '../PatientIntake/clinical.module.css';
import * as S from './service';
import TaskDrawer from './TaskDrawer';

export default function AssessmentWorkstation() {
  const screens = Grid.useBreakpoint();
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
    <div className={styles.workspace}>
      <ClinicalSection icon={<AuditOutlined />} title="评估任务队列">
        <div className={styles.tools}>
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
          <Button
            className={styles.end}
            icon={<ReloadOutlined aria-hidden="true" />}
            onClick={() => refresh((value) => value + 1)}
          >
            刷新
          </Button>
        </div>
        <Tabs
          aria-label="任务状态"
          activeKey={filters.view}
          onChange={(view) => filter({ view })}
          items={[
            { key: 'pending', label: '待处理' },
            { key: 'today', label: '今日到期' },
            { key: 'progress', label: '填写中' },
            { key: 'results', label: '已完成' },
            { key: 'all', label: '全部状态' },
          ]}
        />
        {error && <Alert showIcon type="error" title={error} />}
        <ProTable<S.Task>
          cardBordered={false}
          cardProps={false}
          search={false}
          options={false}
          toolBarRender={false}
          size="middle"
          locale={{
            emptyText: (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description={
                  error ? '任务暂时无法加载' : '当前范围和状态下暂无评估任务'
                }
              />
            ),
          }}
          rowKey="name"
          loading={loading}
          dataSource={result?.tasks || []}
          pagination={false}
          scroll={screens.md ? { x: 850 } : undefined}
          showHeader={!!screens.md}
          columns={
            !screens.md
              ? [
                  {
                    title: '评估任务',
                    key: 'mobile-assessment',
                    render: (_, task) => (
                      <div className={styles.mobileTask}>
                        <div className={styles.taskLine}>
                          <strong>{task.patient_name || task.patient}</strong>
                          <Tag>{S.statuses[task.status] || task.status}</Tag>
                        </div>
                        <span>
                          {task.assessment_template} ·{' '}
                          {S.stages[task.stage] || task.stage}
                        </span>
                        <span className={styles.taskTime}>
                          截止 {task.due_date || '未指定'} ·{' '}
                          {task.assigned_to || '未分配'}
                        </span>
                        <small>{task.patient}</small>
                        <Button
                          className={styles.taskAction}
                          size="small"
                          onClick={() => open(task.name)}
                        >
                          打开评估
                        </Button>
                      </div>
                    ),
                  },
                ]
              : [
                  {
                    title: '患者',
                    dataIndex: 'patient_name',
                    render: (_, row) => (
                      <span className={styles.rowIdentity}>
                        <Button
                          type="link"
                          className={styles.patientLink}
                          onClick={() => open(row.name)}
                        >
                          {row.patient_name || row.patient}
                        </Button>
                        {row.patient_name && <small>{row.patient}</small>}
                      </span>
                    ),
                  },
                  { title: '评估量表', dataIndex: 'assessment_template' },
                  {
                    title: '阶段',
                    dataIndex: 'stage',
                    render: (_, row) => S.stages[row.stage] || row.stage,
                  },
                  { title: '截止日期', dataIndex: 'due_date' },
                  { title: '执行人', dataIndex: 'assigned_to' },
                  {
                    title: '状态',
                    dataIndex: 'status',
                    render: (_, row) => (
                      <Tag
                        color={
                          row.status === 'Completed'
                            ? 'success'
                            : row.status === 'In Progress'
                              ? 'processing'
                              : 'default'
                        }
                      >
                        {S.statuses[row.status] || row.status}
                      </Tag>
                    ),
                  },
                  {
                    title: '操作',
                    render: (_, row) => (
                      <Button type="link" onClick={() => open(row.name)}>
                        打开评估
                      </Button>
                    ),
                  },
                ]
          }
        />
        <div className={styles.pager}>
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
        </div>
      </ClinicalSection>
      {selected && (
        <TaskDrawer
          key={selected}
          name={selected}
          close={() => open('')}
          saved={() => refresh((value) => value + 1)}
        />
      )}
    </div>
  );
}
