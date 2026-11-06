import { BellOutlined } from '@ant-design/icons';
import { Alert, Badge, Drawer, List, Space, Tag } from 'antd';
import { useState } from 'react';
import type { Row } from '../services/types';
import { SafeButton as Button, call, Loading, stamp, useClinical, useRemote } from './shared';

export function PatientNotifications() {
  const c = useClinical();
  const [open, setOpen] = useState(false);
  const data = useRemote(() => call('my_notices'), [open]);
  return (
    <>
      <Badge count={data.data?.unread || 0} size="small">
        <Button
          aria-label="患者中心业务提醒"
          type="text"
          icon={<BellOutlined />}
          onClick={() => setOpen(true)}
        />
      </Badge>
      <Drawer title="患者中心业务提醒" open={open} onClose={() => setOpen(false)} width="min(600px, 100vw)">
        <Loading busy={data.busy} error={data.error}>
          <Alert showIcon title={data.data?.notice} />
          <List
            dataSource={data.data?.rows || []}
            renderItem={(row: Row) => (
              <List.Item
                actions={[
                  <Button
                    key="open"
                    type="link"
                    onClick={async () => {
                      await call('read_notice', { name: row.name });
                      data.reload();
                      setOpen(false);
                      c.go(
                        /^\/rehab\/(?:02|03|04|07)\/\d{2}(?:\?|$)/.test(row.link || '')
                          ? row.link.slice('/rehab'.length)
                          : '/02/01',
                      );
                    }}
                  >
                    查看原业务
                  </Button>,
                ]}
              >
                <List.Item.Meta
                  title={
                    <Space>
                      {row.title}
                      <Tag>{row.read ? '消息已阅' : '未读'}</Tag>
                    </Space>
                  }
                  description={stamp(row.creation)}
                />
              </List.Item>
            )}
          />
        </Loading>
      </Drawer>
    </>
  );
}
