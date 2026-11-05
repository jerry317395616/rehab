import { Alert, Avatar, Card, Radio, Space, Typography } from 'antd';
import { useState } from 'react';
import type { Row } from '../services/types';
import {
  SafeButton as Button,
  ClinicalDrawer,
  CompactTable,
  call,
  Loading,
  patientURL,
  Status,
  stamp,
  text,
  useClinical,
  useRemote,
} from './shared';

export function PatientHeader({ workspace, menu }: { workspace: Row; menu: string }) {
  const c = useClinical();
  const [switching, setSwitching] = useState(false);
  const [visit, setVisit] = useState<string>();
  const [episode, setEpisode] = useState('');
  const episodes = useRemote(
    () =>
      switching && visit
        ? call('episodes', { patient: workspace.patient.name, encounter: visit })
        : Promise.resolve(undefined),
    [switching, visit],
  );
  const patient = workspace.patient;
  const encounter = workspace.encounter;
  const current = workspace.episode;
  const bed =
    encounter?.bed?.bed_name ||
    encounter?.bed?.unit?.label ||
    encounter?.bed?.unit_name ||
    encounter?.bed?.bed ||
    encounter?.bed?.label;
  return (
    <>
      <div className="patient-identity-bar" data-testid="patient-context">
        <Avatar shape="square" size={52}>
          {patient.patient_name?.slice(0, 1)}
        </Avatar>
        <div className="patient-identity-main">
          <Typography.Text strong>{patient.patient_name}</Typography.Text>
          <span>
            {text(patient.sex)} ·{' '}
            {patient.age === null || patient.age === undefined ? '年龄待核实' : `${patient.age} 岁`}
          </span>
          <div className="patient-subtext">
            患者号 {patient.name}　{encounter?.department} {bed || ''}
          </div>
        </div>
        <div className="patient-identity-piece">
          <span>当前就诊</span>
          <strong>{encounter?.name || '未限定就诊'}</strong>
        </div>
        <div className="patient-identity-piece">
          <span>康复疗程</span>
          <strong>{current?.name || '本次就诊范围'}</strong>
        </div>
        <div className="patient-identity-piece">
          <span>责任团队</span>
          <strong>{current?.responsible_team_name || encounter?.practitioner_name || '未登记'}</strong>
        </div>
        <div className="patient-identity-actions">
          <Space>
            <Status
              value={
                workspace.historical
                  ? 'Discharged'
                  : encounter?.kind === 'Patient Encounter'
                    ? 'Outpatient'
                    : current?.status || 'Admitted'
              }
            />
            <Button
              type="link"
              onClick={() => {
                setVisit(encounter?.key);
                setEpisode(current?.name || '');
                setSwitching(true);
              }}
            >
              切换就诊
            </Button>
          </Space>
          <Button
            type="link"
            size="small"
            onClick={() =>
              c.go(
                `${patientURL('02', patient.name, encounter?.key || 'all', current?.name || '')}&tab=risks`,
              )
            }
          >
            风险与来源记录
          </Button>
        </div>
      </div>
      <ClinicalDrawer
        title="切换就诊与疗程上下文"
        open={switching}
        onClose={() => setSwitching(false)}
        footer={
          <Button
            type="primary"
            disabled={!visit}
            onClick={() => c.go(patientURL(menu, patient.name, visit, episode))}
          >
            进入所选就诊
          </Button>
        }
      >
        <Alert type="info" showIcon title="每次切换将重新核对患者、就诊及疗程，历史资料以只读方式调阅。" />
        <div className="patient-section-gap">
          <CompactTable
            rows={workspace.encounters}
            rowKey="key"
            rowSelection={{
              type: 'radio',
              getCheckboxProps: (row: Row) => ({ disabled: row.source_access === false }),
              selectedRowKeys: visit ? [visit] : [],
              onChange: (keys: string[]) => {
                setVisit(String(keys[0]));
                setEpisode('');
              },
            }}
            columns={[
              { title: '就诊号', dataIndex: 'name' },
              { title: '发生时间', render: (_: any, r: Row) => stamp(r.starts_at) },
              { title: '来源科室', dataIndex: 'department' },
              { title: '状态', render: (_: any, r: Row) => <Status value={r.status || 'Outpatient'} /> },
            ]}
          />
        </div>
        <Card title="对应康复疗程" size="small" className="patient-section-gap">
          <Loading busy={episodes.busy} error={episodes.error}>
            <Radio.Group value={episode} onChange={(e) => setEpisode(e.target.value)}>
              <Space direction="vertical">
                <Radio value="">本次就诊全部授权记录（未限定疗程）</Radio>
                {episodes.data?.episodes.map((r: Row) => (
                  <Radio value={r.name} key={r.name}>
                    {r.title} · {r.name} <Status value={r.status} />
                  </Radio>
                ))}
              </Space>
            </Radio.Group>
          </Loading>
        </Card>
      </ClinicalDrawer>
    </>
  );
}
