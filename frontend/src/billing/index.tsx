import { ReloadOutlined } from '@ant-design/icons';
import { useLocation } from '@umijs/max';
import { Button, Empty, Select, Space, Tabs, Tag, Typography } from 'antd';
import { useEffect, useState } from 'react';
import { Billing } from './Billing';
import { Catalog } from './Catalog';
import Insurance from './Insurance';
import { Readiness } from './Readiness';
import { Reconciliation } from './Reconciliation';
import { C, Loading, useBilling, useRemote } from './shared';

export function BillingModule({
  menu,
}: {
  menu: string;
  patient?: string;
  encounter?: string;
  episode?: string;
}) {
  const location = useLocation();
  const query = new URLSearchParams(location.search);
  const businessContext = ['record', 'therapy_type', 'state'].some((key) => !!query.get(key));
  const requestedCompany = query.get('company');
  const options = useRemote(() => C('options'), []);
  const [company, setCompany] = useState('');
  const [refresh, setRefresh] = useState(0);
  const ui = useBilling();
  const companies = options.data?.companies || [];
  const nativeList = true;
  const service = useRemote(
    () => (company ? C('options', { company }) : Promise.resolve(undefined)),
    [company, refresh],
  );
  const records = useRemote(
    () => (company && !nativeList ? C('queue', { menu, filters: { company } }) : Promise.resolve(undefined)),
    [menu, company, refresh],
  );
  const context = `${menu}:${company}`;
  const [selection, setSelection] = useState<{ context: string; tab: string }>();
  const tab = selection?.context === context ? selection.tab : undefined;
  useEffect(() => {
    if (!company) {
      const requested = requestedCompany;
      if (requested && companies.some((row: any) => (row.value || row.name) === requested))
        setCompany(requested);
      else if (companies.length === 1) setCompany(companies[0].value || companies[0].name);
    }
  }, [companies, company, requestedCompany]);
  return (
    <Space orientation="vertical" size="middle" style={{ width: '100%' }}>
      <Loading busy={options.busy} error={options.error} retry={options.reload}>
        <Space wrap>
          <Typography.Text>授权机构</Typography.Text>
          <Select
            aria-label="授权机构"
            value={company || undefined}
            placeholder="请选择业务机构"
            style={{ minWidth: 220 }}
            options={companies.map((r: any) => ({
              value: r.value || r.name,
              label: r.label || r.company_name || r.name,
            }))}
            disabled={ui.dirty || ui.writing || !!ui.pending}
            onChange={(v) => {
              setCompany(v);
              setRefresh((x) => x + 1);
            }}
          />
          <Space>
            {company && (
              <Tag
                color={service.data?.connected ? 'success' : 'warning'}
                title={service.data?.connection_message}
              >
                {service.data?.connection_scope === 'Demonstration'
                  ? '【演示】本地沙盒'
                  : service.data?.connected
                    ? '医院接口已连接'
                    : '医院接口待接入'}
              </Tag>
            )}
            <Button
              icon={<ReloadOutlined />}
              disabled={ui.dirty || ui.writing || !!ui.pending}
              onClick={() => {
                options.reload();
                setRefresh((x) => x + 1);
              }}
            >
              刷新
            </Button>
          </Space>
        </Space>
        {!company && <Empty description="请选择授权机构后查询费用与医保业务" />}
        {company && (
          <div key={`${company}:${menu}`}>
            <Loading
              busy={!nativeList && records.busy}
              error={nativeList ? undefined : records.error}
              retry={records.reload}
            >
              {(nativeList || records.data) && (
                <Tabs
                  activeKey={
                    tab || (nativeList || businessContext || records.data?.total ? 'records' : 'readiness')
                  }
                  onChange={(value) => setSelection({ context, tab: value })}
                  items={[
                    {
                      key: 'readiness',
                      label: '业务前置核对',
                      children: <Readiness menu={menu} company={company} />,
                    },
                    {
                      key: 'records',
                      label: (
                        {
                          '01': '费用流水与核对',
                          '02': '对账与退费记录',
                          '03': '收费目录与映射',
                          '04': '医保编码与规则',
                        } as Record<string, string>
                      )[menu],
                      children: (
                        <>
                          {menu === '01' && <Billing company={company} refresh={refresh} />}
                          {menu === '02' && <Reconciliation company={company} refresh={refresh} />}
                          {menu === '03' && (
                            <Catalog key={`${company}:${refresh}`} company={company} refresh={refresh} />
                          )}
                          {menu === '04' && (
                            <Insurance key={`${company}:${refresh}`} company={company} refresh={refresh} />
                          )}
                        </>
                      ),
                    },
                  ]}
                />
              )}
            </Loading>
          </div>
        )}
      </Loading>
    </Space>
  );
}
