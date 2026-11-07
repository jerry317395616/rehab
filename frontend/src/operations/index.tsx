import { Button, Empty, Input, Select, Space } from 'antd';
import { useLocation } from '@umijs/max';
import { useEffect, useState } from 'react';
import { useClinical } from '../patient/shared';
import { Analytics, Reports, Workload } from './Operations';
import { Equipment } from './Equipment';
import { Discipline } from './Discipline';
import { Loading, useRemote, V13 } from './shared';
import type { Context, Row } from './shared';
import './operations.css';

export function OperationsModule({ section }: { section: string }) {
  const location = useLocation();
  const input = new URLSearchParams(location.search);
  const clinic = useClinical();
  const [refresh, setRefresh] = useState(0);
  const options = useRemote(() => V13('options', { section }), [section, section === '10/01' ? refresh : 0]);
  const [company, setCompany] = useState(input.get('company') || '');
  const [department, setDepartment] = useState(input.get('department') || '');
  const [search, setSearch] = useState('');
  const [start, setStart] = useState(input.get('start') || '');
  const [end, setEnd] = useState(input.get('end') || '');
  const [filter, apply] = useState({
    start: input.get('start') || '',
    end: input.get('end') || '',
    search: '',
  });
  const now = options.data?.now || '';
  const today = now.slice(0, 10);
  const monthStart = today.slice(0, 8) + '01';
  const defaultStart = section === '09/02' || section === '09/03' ? monthStart : today;
  const companies: string[] = options.data?.companies || [];
  const departments: string[] = options.data?.departments || [];
  useEffect(() => {
    if (!company && companies.length === 1) setCompany(companies[0] || '');
    if (!department && departments.length === 1) setDepartment(departments[0] || '');
  }, [companies, departments, company, department]);
  const scope = { section, company, department };
  const ctx: Context = {
    ...scope,
    scope,
    now,
    start: filter.start || defaultStart,
    end: filter.end || today,
    search: filter.search,
    refresh,
    user: options.data?.user,
    canWrite: options.data?.write,
    equipmentCategories: options.data?.equipment_categories,
    canCreateEquipmentCategory: options.data?.create_equipment_category,
    deviceIdentityReady: options.data?.device_identity_ready,
    devicePacketsReady: options.data?.device_packets_ready,
    reload: () => setRefresh((v) => v + 1),
    navigate: (path, extra: Row = {}) => {
      const params = new URLSearchParams();
      const carry =
        path.startsWith('/09/') || path.startsWith('/10/')
          ? { company, department, start: ctx.start, end: ctx.end, ...extra }
          : extra;
      for (const [key, val] of Object.entries(carry)) if (val) params.set(key, String(val));
      clinic.go(path + (params.size ? '?' + params.toString() : ''));
    },
  };
  const choices = (v: string[]) => v.map((value) => ({ value, label: value }));
  return (
    <div className="v13-workspace">
      <Loading busy={options.busy} error={options.error} retry={options.reload}>
        <div className="v13-filter v13-global-filter">
          <Input
            aria-label="查询关键词"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="搜索名称 / 原记录编号"
            allowClear
          />
          <Select
            showSearch
            aria-label="业务机构"
            placeholder="选择业务机构"
            value={company || undefined}
            options={choices(companies)}
            disabled={clinic.dirty}
            onChange={(v) => {
              setCompany(v);
              setDepartment('');
            }}
          />
          <Select
            showSearch
            aria-label="业务科室"
            placeholder="当前授权科室"
            value={department || undefined}
            allowClear
            options={choices(departments)}
            disabled={clinic.dirty}
            onChange={(v) => setDepartment(v || '')}
          />
          {section.startsWith('09/') && section !== '09/04' && (
            <Space wrap>
              <Input
                type="date"
                aria-label="开始日期"
                value={start || defaultStart}
                onChange={(e) => setStart(e.target.value)}
              />
              <Input
                type="date"
                aria-label="结束日期"
                value={end || today}
                onChange={(e) => setEnd(e.target.value)}
              />
            </Space>
          )}
          <Button
            type="primary"
            disabled={!company || clinic.dirty}
            onClick={() => {
              apply({ start: start || defaultStart, end: end || today, search });
              ctx.reload();
            }}
          >
            查询
          </Button>
          <Button
            disabled={clinic.dirty}
            onClick={() => {
              setStart('');
              setEnd('');
              setSearch('');
              apply({ start: '', end: '', search: '' });
              ctx.reload();
            }}
          >
            重置
          </Button>
        </div>
        {!company && <Empty description="请选择业务机构后查询该机构的数据" />}
        {company && today && (
          <section className="v13-view" key={section + ':' + company + ':' + department}>
            {section === '09/01' && <Analytics ctx={ctx} />}
            {section === '09/02' && <Workload ctx={ctx} initialPerson={input.get('person') || ''} />}
            {section === '09/03' && (
              <Reports ctx={ctx} initialCategory={input.get('category') || undefined} />
            )}
            {section === '09/04' && <Discipline ctx={ctx} />}
            {section.startsWith('10/') && (
              <Equipment
                ctx={ctx}
                initialDevice={input.get('device') || ''}
                initialView={input.get('view') || ''}
                initialRecord={input.get('record') || ''}
              />
            )}
          </section>
        )}
      </Loading>
    </div>
  );
}
