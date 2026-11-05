import { Button, Card, Descriptions, Empty, Pagination, Space, Spin, Tag, Typography } from 'antd';
import { useEffect, useState } from 'react';
import type { PageResult, Row } from '../services/types';
import { statusNames } from '../spec/forms';

export default function MobileRecords({
  load,
  columns,
  onOpen,
}: {
  load: (p: Row) => Promise<{ data: Row[]; total: number; success: boolean }>;
  columns: PageResult['columns'];
  onOpen: (row: Row) => void;
}) {
  const [page, setPage] = useState(1);
  const [rows, setRows] = useState<Row[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    let live = true;
    setLoading(true);
    setRows([]);
    load({ current: page, pageSize: 10 })
      .then((result) => {
        if (live) {
          setRows(result.data);
          setTotal(result.total);
          setLoading(false);
        }
      })
      .catch(() => {
        if (live) setLoading(false);
      });
    return () => {
      live = false;
    };
  }, [load, page]);
  return (
    <Spin spinning={loading}>
      <div className="mobile-records">
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          {!loading && !rows.length && <Empty description="当前筛选范围内暂无记录" />}
          {rows.map((row) => (
            <Card
              key={row.name}
              size="small"
              className="mobile-record-card"
              title={
                <Typography.Text ellipsis>
                  {row.title || row.practitioner_name || row.entry_name || row.name}
                </Typography.Text>
              }
              extra={
                row.status ? (
                  <Tag
                    color={['Active', 'Completed', 'Published'].includes(row.status) ? 'success' : 'default'}
                  >
                    {row.status_display || statusNames[row.status] || row.status}
                  </Tag>
                ) : undefined
              }
            >
              <Descriptions
                size="small"
                column={1}
                items={columns
                  .filter((c) => !['title', 'practitioner_name', 'entry_name', 'status'].includes(c.key))
                  .slice(0, 5)
                  .map((c) => ({
                    key: c.key,
                    label: c.title,
                    children: String(row[`${c.key}_name`] || row[c.key] || '—'),
                  }))}
              />
              <Button block onClick={() => onOpen(row)}>
                查看详情
              </Button>
            </Card>
          ))}
        </Space>
        <Pagination
          simple
          current={page}
          total={total}
          pageSize={10}
          onChange={setPage}
          hideOnSinglePage={false}
          showSizeChanger={false}
        />
      </div>
    </Spin>
  );
}
