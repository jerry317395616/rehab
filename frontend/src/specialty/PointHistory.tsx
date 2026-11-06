import { ProTable } from '@ant-design/pro-components';
import { App, Button, Descriptions, Drawer, Select } from 'antd';
import { useState } from 'react';
import { api } from '../services/api';

type HistoryRow = { name: string; actual_start: string; submitted_at: string };
type Point = { entry_name: string; standard_code: string; entry_kind: string; source_version: string };
type Detail = {
  record: HistoryRow & { actual_end: string; outcome: string };
  points: Record<string, Point>;
  point_sides?: { point: string; side: string }[];
};
const sides: Record<string, string> = { Left: '左侧', Right: '右侧', Midline: '中线' };

export default function PointHistory({ task }: { task: string }) {
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [scope, setScope] = useState('episode');
  const [detail, setDetail] = useState<Detail>();
  const [reading, setReading] = useState(false);

  async function read(name: string) {
    setReading(true);
    try {
      setDetail(await api<Detail>('specialty_v14_api.tcm_history_record', { task, name, scope }, true));
    } catch (error) {
      message.error((error as Error).message);
    } finally {
      setReading(false);
    }
  }

  return (
    <>
      <Button onClick={() => setOpen(true)}>历史治疗与选穴</Button>
      <Drawer
        title={detail ? '本次治疗选穴快照' : '历史治疗与选穴'}
        open={open}
        destroyOnHidden
        size={840}
        onClose={() => {
          if (reading) return;
          setOpen(false);
          setDetail(undefined);
        }}
        extra={detail && <Button onClick={() => setDetail(undefined)}>返回历史记录</Button>}
      >
        {detail ? (
          <>
            <Descriptions
              size="small"
              column={1}
              items={[
                { key: 'start', label: '实际开始', children: detail.record.actual_start },
                { key: 'end', label: '实际结束', children: detail.record.actual_end },
                { key: 'outcome', label: '本次执行与疗效', children: detail.record.outcome },
              ]}
            />
            <ProTable
              rowKey="name"
              search={false}
              options={false}
              dataSource={Object.entries(detail.points).map(([name, point]) => ({
                ...point,
                name,
                side: detail.point_sides
                  ?.filter((item) => item.point === name)
                  .map((item) => sides[item.side])
                  .join('／'),
              }))}
              pagination={{ defaultPageSize: 20, hideOnSinglePage: true }}
              columns={[
                { title: '编码', dataIndex: 'standard_code' },
                { title: '穴位名称', dataIndex: 'entry_name' },
                { title: '类别', dataIndex: 'entry_kind', valueEnum: { Body: '体穴', Ear: '耳穴' } },
                { title: '侧别', dataIndex: 'side' },
                { title: '来源版本', dataIndex: 'source_version' },
              ]}
            />
          </>
        ) : (
          <ProTable<HistoryRow>
            rowKey="name"
            search={false}
            options={false}
            params={{ scope, task }}
            request={async ({ current }) => {
              const result = await api<{ records: HistoryRow[]; total: number }>(
                'care_workbench_api.get_history',
                { treatment_task: task, scope, page: current },
              );
              return { data: result.records, total: result.total, success: true };
            }}
            onRequestError={(error) => message.error(error.message)}
            pagination={{ pageSize: 10, showSizeChanger: false }}
            toolBarRender={() => [
              <Select
                key="scope"
                aria-label="历史查询范围"
                value={scope}
                disabled={reading}
                onChange={setScope}
                options={[
                  { value: 'episode', label: '本次就诊' },
                  { value: 'patient', label: '同机构全部就诊' },
                ]}
              />,
            ]}
            columns={[
              { title: '治疗记录', dataIndex: 'name' },
              { title: '实际开始', dataIndex: 'actual_start' },
              { title: '提交时间', dataIndex: 'submitted_at' },
              {
                title: '操作',
                valueType: 'option',
                render: (_, row) => (
                  <Button type="link" disabled={reading} onClick={() => read(row.name)}>
                    查看选穴
                  </Button>
                ),
              },
            ]}
          />
        )}
      </Drawer>
    </>
  );
}
