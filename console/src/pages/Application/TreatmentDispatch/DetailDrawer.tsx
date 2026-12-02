import { CalendarOutlined } from '@ant-design/icons';
import { ProCard, ProDescriptions } from '@ant-design/pro-components';
import { history } from '@umijs/max';
import {
  Alert,
  Button,
  Drawer,
  Flex,
  Result,
  Spin,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import { useEffect, useState } from 'react';
import { OpsDetailTable, OpsSection } from '../OpsWorkspace';
import TreatmentTasks from '../TherapyCatalog/TreatmentTasks';
import styles from './dispatch.module.css';
import {
  api,
  type Detail,
  errorMessage,
  orderStates,
  settings,
  states,
} from './service';

export default function DetailDrawer({
  name,
  bookingRoute,
  onClose,
}: {
  name: string;
  bookingRoute?: string;
  onClose: () => void;
}) {
  const [detail, setDetail] = useState<Detail>(),
    [error, setError] = useState<string>(),
    [booking, setBooking] = useState(false),
    [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setError(undefined);
    api<Detail>('get_detail', { name })
      .then((v) => active && setDetail(v))
      .catch((e) => active && setError(errorMessage(e)));
    return () => {
      active = false;
    };
  }, [name, attempt]);
  const row = detail?.row;
  const openBooking = () => {
    if (!row) return;
    if (!bookingRoute) {
      setBooking(true);
      return;
    }
    const [pathname, query] = bookingRoute.split('?');
    const params = new URLSearchParams(query);
    params.set('order', row.name);
    params.set('date', row.starts_on);
    history.push(`${pathname}?${params}`);
  };
  return (
    <Drawer
      title="治疗分派详情"
      open
      onClose={onClose}
      size="min(920px, 100vw)"
      destroyOnHidden
      footer={
        <Flex justify="end" gap={8} wrap>
          <Button onClick={onClose}>关闭</Button>
          {row?.can_book && (
            <Button
              type="primary"
              icon={<CalendarOutlined />}
              onClick={openBooking}
            >
              进入本医嘱预约
            </Button>
          )}
        </Flex>
      }
    >
      {error ? (
        <Result
          status="warning"
          title="无法读取治疗分派"
          subTitle={error}
          extra={
            <Button onClick={() => setAttempt((value) => value + 1)}>
              重试
            </Button>
          }
        />
      ) : !detail || !row ? (
        <Spin />
      ) : (
        <Flex vertical gap={12} className={styles.drawerBody}>
          <ProCard
            size="small"
            variant="outlined"
            className={styles.detailSummary}
          >
            <Flex vertical gap={6}>
              <Flex wrap align="center" justify="space-between" gap={6}>
                <h3>{row.patient_name || row.patient}</h3>
                <Tag
                  color={
                    row.dispatch_status === 'Assigned'
                      ? 'green'
                      : row.dispatch_status === 'Returned'
                        ? 'volcano'
                        : 'blue'
                  }
                >
                  {states[row.dispatch_status as keyof typeof states] ||
                    row.dispatch_status}
                </Tag>
              </Flex>
              <Typography.Text strong>{row.therapy_type}</Typography.Text>
              <Typography.Text type="secondary">
                {row.name} · {row.company} · {row.clinical_department}
              </Typography.Text>
            </Flex>
          </ProCard>
          {row.notice && <Alert type="warning" showIcon title={row.notice} />}
          <Tabs
            tabBarGutter={14}
            items={[
              {
                key: 'order',
                label: '医嘱与责任',
                children: (
                  <OpsSection title="医嘱与责任">
                    <ProDescriptions
                      column={{ xs: 1, sm: 2 }}
                      dataSource={row}
                      columns={[
                        {
                          title: '就诊场景',
                          dataIndex: 'care_setting',
                          valueEnum: settings,
                        },
                        {
                          title: '医嘱状态',
                          dataIndex: 'status',
                          valueEnum: orderStates,
                        },
                        { title: '开始日期', dataIndex: 'starts_on' },
                        { title: '结束日期', dataIndex: 'ends_on' },
                        { title: '频次', dataIndex: 'frequency' },
                        { title: '计划次数', render: () => row.counts.planned },
                        {
                          title: '已完成次数',
                          render: () => row.counts.completed ?? '待核对',
                        },
                        {
                          title: '已预约次数',
                          render: () => row.counts.reserved ?? '待核对',
                        },
                        {
                          title: '剩余可预约次数',
                          render: () => row.counts.remaining ?? '待核对',
                        },
                        { title: '责任治疗师', dataIndex: 'responsibility' },
                        {
                          title: '开立建议接收组',
                          dataIndex: 'requested_team_label',
                          tooltip:
                            '来自医生原开立记录，仅供分派核对；实际责任以分派记录为准。',
                        },
                        { title: '治疗组', dataIndex: 'team_label' },
                        { title: '责任生效时间', dataIndex: 'effective_from' },
                        {
                          title: '治疗要求与注意事项',
                          span: 'filled',
                          render: () =>
                            detail.clinical_notes ? (
                              <span className={styles.reason}>
                                {detail.clinical_notes}
                              </span>
                            ) : (
                              '—'
                            ),
                        },
                      ]}
                    />
                    {row.status !== 'Authorized' && (
                      <Alert
                        type="warning"
                        showIcon
                        title="按医嘱状态及业务条件办理，医嘱授权后可核对预约资格。"
                      />
                    )}
                  </OpsSection>
                ),
              },
              {
                key: 'tasks',
                label: '预约与任务',
                children: (
                  <Flex vertical gap={12}>
                    <Alert
                      type="info"
                      showIcon
                      title="显示最近100条有权读取的治疗任务。本页分派不会改动这些记录；任务改派须另行确认影响和交接。"
                    />
                    <OpsDetailTable
                      rowKey="name"
                      dataSource={detail.tasks}
                      search={false}
                      options={false}
                      pagination={false}
                      scroll={{ x: 750 }}
                      columns={[
                        { title: '任务编号', dataIndex: 'name' },
                        { title: '责任人', dataIndex: 'person' },
                        {
                          title: '开始时间',
                          dataIndex: 'starts_at',
                          valueType: 'dateTime',
                        },
                        {
                          title: '结束时间',
                          dataIndex: 'ends_at',
                          valueType: 'dateTime',
                        },
                        { title: '状态', dataIndex: 'status' },
                      ]}
                    />
                  </Flex>
                ),
              },
              {
                key: 'history',
                label: '分派历史',
                children: (
                  <OpsDetailTable
                    rowKey="name"
                    dataSource={detail.history}
                    search={false}
                    options={false}
                    pagination={false}
                    scroll={{ x: 1000 }}
                    columns={[
                      { title: '版本', dataIndex: 'revision' },
                      { title: '操作', dataIndex: 'action' },
                      { title: '责任治疗师', dataIndex: 'person' },
                      { title: '治疗组', dataIndex: 'team' },
                      {
                        title: '适用开始时间',
                        dataIndex: 'effective_from',
                        valueType: 'dateTime',
                      },
                      {
                        title: '办理时间',
                        dataIndex: 'event_time',
                        valueType: 'dateTime',
                      },
                      { title: '办理人', dataIndex: 'actor' },
                      {
                        title: '说明',
                        dataIndex: 'reason',
                        render: (_, record) => (
                          <span className={styles.reason}>{record.reason}</span>
                        ),
                      },
                    ]}
                  />
                ),
              },
              {
                key: 'queue',
                label: '组内待办',
                children: (
                  <OpsDetailTable
                    rowKey="name"
                    dataSource={detail.queue}
                    search={false}
                    options={false}
                    pagination={false}
                    columns={[
                      {
                        title: '状态',
                        dataIndex: 'status',
                        valueEnum: {
                          Pending: '待分派',
                          Returned: '已退回',
                          Dispatched: '已办理',
                          Withdrawn: '已撤回',
                        },
                      },
                      {
                        title: '更新时间',
                        dataIndex: 'modified',
                        valueType: 'dateTime',
                      },
                      { title: '说明', dataIndex: 'reason' },
                    ]}
                  />
                ),
              },
            ]}
          />
          {booking && (
            <Drawer
              title="本医嘅读取与预约"
              open
              size="min(1200px, 100vw)"
              onClose={() => setBooking(false)}
              destroyOnHidden
              footer={<Button onClick={() => setBooking(false)}>关闭</Button>}
            >
              <TreatmentTasks
                therapy={detail.therapy}
                initialOrder={{
                  name: row.name,
                  patient_name: row.patient_name,
                  assigned_to: row.assigned_to,
                  therapy_team: row.team,
                }}
              />
            </Drawer>
          )}
        </Flex>
      )}
    </Drawer>
  );
}
