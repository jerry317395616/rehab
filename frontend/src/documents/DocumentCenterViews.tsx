import { Card, Checkbox, Input, Timeline } from 'antd';
import dayjs from 'dayjs';
import { useState } from 'react';
import type { Row } from '../services/types';
import {
  CenterColumns,
  CenterFooter,
  CenterInfo,
  CenterNotice,
  CenterPaper,
  CenterSourceRows,
  CenterState,
  CenterTable,
  CenterTools,
} from './DocumentCenterParts';
import { Button, stamp, t, useClinical } from './shared';

type Navigate = (name?: string, view?: string, menu?: string) => void;
export function CenterPreview({
  current,
  kind,
  navigate,
  go,
  sign,
  openEditor,
}: {
  current: Row;
  kind: string;
  navigate: Navigate;
  go: (changes: Row, menu?: string) => void;
  sign: () => void;
  openEditor: (kind: string, name?: string) => void;
}) {
  const c = useClinical();
  const summary = current.summary || {};
  const range = summary.range || {};
  const sourceAvailable = !!(current.source?.url || current.source_url);
  const nativeConsent = current.consent;
  const consentContent = nativeConsent || current.content || {};
  const patientStatus = nativeConsent
    ? (
        {
          Pending: '原来源待确认',
          Captured: '原来源已确认',
          Declined: '原来源已拒绝',
          Withdrawn: '原来源已撤回',
          Unavailable: '原来源不可用',
        } as Row
      )[nativeConsent.patient_status] || '原来源待核验'
    : current.captures?.length
      ? '已采集'
      : '待签署';
  return (
    <>
      <CenterNotice warning={current.fresh === false}>
        {current.fresh === false
          ? current.message || '原业务来源已更新，请重新核对。'
          : kind === 'Consent'
            ? '当前为告知正文预览，患者确认与医护签署分别保留证据。'
            : kind === 'Summary'
              ? '引用同一源小结；末期评估与真实执行可追溯，小结签署和结束疗程分别核验。'
              : '正文只读；修改回到唯一源记录，版本改变后重新预览。'}
      </CenterNotice>
      <CenterColumns
        preview
        left={
          <CenterPaper
            record={current}
            onPrint={
              current.permissions?.print
                ? () => go({ record: current.name, docView: '', documentAction: 'print' }, '02')
                : undefined
            }
          />
        }
        right={
          <>
            <CenterInfo
              title="文书信息与来源"
              items={
                kind === 'Consent'
                  ? [
                      {
                        label: '模板版本',
                        value: `${consentContent.template || '—'} ${consentContent.template_version ? `V${consentContent.template_version}` : ''}`,
                      },
                      { label: '签署主体', value: '患者本人；代理须单独核验' },
                    ]
                  : kind === 'Summary'
                    ? [
                        {
                          label: '疗程范围',
                          value: range.starts_on
                            ? `${range.starts_on} 至 ${range.ends_on || '当前'}`
                            : current.patient_episode,
                        },
                        { label: '签署状态', value: <CenterState record={current} /> },
                        { label: '结束核对', value: '签署完成后另行办理' },
                      ]
                    : [
                        {
                          label: '文书版本',
                          value: current.document_name
                            ? `${current.document_name} V${current.document_revision || current.revision || 1}`
                            : current.name.includes('|')
                              ? '待从唯一来源生成'
                              : `${current.name} V${current.revision || 1}`,
                        },
                        {
                          label: '评估阶段',
                          value: t(current.stage || current.source?.stage || current.content?.stage),
                        },
                        { label: '医师签署', value: t(current.signature_status) },
                        { label: '归档状态', value: t(current.archive_status || 'Not Archived') },
                      ]
              }
            />
            {kind === 'Consent' ? (
              <Card title="告知核对">
                <CenterTable
                  rows={[
                    {
                      name: 'activity',
                      item: '具体活动',
                      content:
                        consentContent.activity_source?.name || consentContent.activity || '依原始来源核验',
                      status: consentContent.activity_source ? '已关联' : '待核对',
                    },
                    {
                      name: 'disclosure',
                      item: '实际告知',
                      content: consentContent.occurred_at
                        ? `${stamp(consentContent.occurred_at)} · ${consentContent.author_name || current.author_name || ''}`
                        : '原来源未记录实际告知时间',
                      status:
                        consentContent.read_confirmed === true
                          ? '已填写'
                          : nativeConsent
                            ? '原来源核验'
                            : '待核对',
                    },
                    {
                      name: 'capture',
                      item: nativeConsent ? '患者确认（原来源）' : '患者确认',
                      content: nativeConsent
                        ? nativeConsent.captures?.length
                          ? '已保留原来源确认凭据'
                          : nativeConsent.patient_status === 'Unavailable'
                            ? '原来源不可用'
                            : '原来源无确认凭据'
                        : current.captures?.length
                          ? '已保存确认凭据'
                          : '尚未采集',
                      status: patientStatus,
                    },
                  ]}
                  columns={[
                    { title: '项目', dataIndex: 'item' },
                    { title: '内容', dataIndex: 'content' },
                    { title: '状态', dataIndex: 'status' },
                  ]}
                />
              </Card>
            ) : kind === 'Summary' && summary.checks?.length ? (
              <Card title="引用来源">
                <CenterTable
                  rows={summary.checks}
                  columns={[
                    { title: '项目', dataIndex: 'item' },
                    { title: '来源', dataIndex: 'source' },
                    { title: '当前结果', render: (_: any, r: Row) => t(r.source_status || r.status) },
                  ]}
                />
              </Card>
            ) : (
              <CenterSourceRows record={current} onOpen={() => go({ docView: 'source' })} />
            )}
          </>
        }
      />
      <CenterFooter>
        {kind === 'Summary' ? (
          <>
            <Button type="primary" onClick={() => go({ docView: 'summary-source' })}>
              核对小结来源
            </Button>
            <Button onClick={sign}>进入签署</Button>
            <Button
              disabled={!summary.followup_url}
              onClick={() => c.go(summary.followup_url.replace(/^\/rehab/, ''))}
            >
              随访计划
            </Button>
          </>
        ) : kind === 'Consent' ? (
          <>
            <Button type="primary" disabled={current.fresh === false} onClick={sign}>
              预览并签署
            </Button>
            <Button disabled={!current.permissions?.edit} onClick={() => openEditor('Consent', current.name)}>
              返回填写
            </Button>
          </>
        ) : (
          <>
            <Button type="primary" disabled={current.fresh === false} onClick={sign}>
              进入签署
            </Button>
            <Button
              disabled={!sourceAvailable && !current.permissions?.edit}
              onClick={() =>
                current.permissions?.edit && kind === 'Communication'
                  ? openEditor('Communication', current.name)
                  : go({ docView: 'source' })
              }
            >
              {['Assessment', 'AssessmentRevision'].includes(kind)
                ? '编辑源评估'
                : kind === 'Communication'
                  ? '编辑沟通记录'
                  : '编辑唯一来源'}
            </Button>
            <Button onClick={() => go({ docView: 'versions' })}>文书版本</Button>
            <Button onClick={() => navigate()}>返回清单</Button>
          </>
        )}
      </CenterFooter>
    </>
  );
}
export function CenterVersions({
  current,
  navigate,
  reload,
}: {
  current: Row;
  navigate: Navigate;
  reload: () => void;
}) {
  return (
    <>
      <CenterNotice>仅显示已经形成的版本及签署事实；各版本正文、签名及归档回执独立保留。</CenterNotice>
      <CenterColumns
        left={
          <Card title="版本链" extra={<CenterTools reload={reload} />}>
            <Timeline
              className="document-center-timeline"
              items={[...(current.versions || [])].reverse().map((r: Row) => ({
                key: r.name,
                children: (
                  <>
                    <time>
                      {r.creation || r.modified ? dayjs(r.creation || r.modified).format('MM-DD HH:mm') : '—'}
                    </time>
                    <div>
                      <Button type="link" onClick={() => navigate(r.name)}>
                        V{r.revision} {t(r.status)}
                      </Button>
                      <small>{r.reason || r.content?.revision_reason || '正文与独立签署记录保留'}</small>
                    </div>
                    <span>{r.name === current.name ? '当前查看' : '原版保留'}</span>
                  </>
                ),
              }))}
            />
          </Card>
        }
        right={
          <CenterInfo
            title="当前对象与办理条件"
            items={[
              {
                label: '所选版本',
                value: `${current.name} ${current.revision ? `V${current.revision}` : '待生成文书'}`,
              },
              {
                label: '本次权限',
                value: current.permissions?.revise ? '可申请新的修订版本' : '版本与证据只读调阅',
              },
              { label: '原版本', value: '正文、签名及归档回执保留' },
            ]}
          />
        }
      />
      <CenterFooter>
        <Button disabled={!current.permissions?.revise} onClick={() => navigate(current.name, '', '02')}>
          申请修订
        </Button>
        <Button type="primary" onClick={() => navigate(current.name, '', '02')}>
          查看签名证据
        </Button>
        <Button onClick={() => navigate()}>返回清单</Button>
      </CenterFooter>
    </>
  );
}
export function CenterSummary({
  current,
  source,
  sign,
  reload,
}: {
  current: Row;
  source: () => void;
  sign: () => void;
  reload: () => void;
}) {
  const c = useClinical();
  const [confirmation, setConfirmation] = useState('');
  const confirmationKey = `${current.name}:${current.source?.digest || current.modified}`;
  const confirmed = confirmation === confirmationKey;
  const summary = current.summary || {};
  return (
    <>
      <CenterNotice>引用同一源小结；末期评估与真实执行可追溯，小结签署和结束疗程分别核验。</CenterNotice>
      <CenterColumns
        left={
          <Card title="本次填写">
            <div className="document-center-info">
              <div>
                <span>引用范围</span>仅当前 {current.patient_episode}
              </div>
            </div>
            <label htmlFor="document-center-unfinished">
              未完成事项安排
              <Input.TextArea
                id="document-center-unfinished"
                readOnly
                value={summary.unfinished || '请在唯一源小结中记录各未完成事项原因与后续安排。'}
                rows={3}
              />
            </label>
            <div className="document-center-form-check">
              <span>本人核对</span>
              <Checkbox
                checked={confirmed}
                onChange={(e) => setConfirmation(e.target.checked ? confirmationKey : '')}
              >
                已核对末期评价、执行汇总和后续事项
              </Checkbox>
            </div>
            <div className="document-center-info">
              <div>
                <span>小结源记录</span>
                {summary.source_name || current.source?.name}{' '}
                {summary.source_revision ? `V${summary.source_revision}` : ''}
              </div>
            </div>
          </Card>
        }
        right={
          <Card title="结束前核对" extra={<CenterTools reload={reload} />}>
            <CenterTable
              rows={summary.checks || current.source_rows || []}
              columns={[
                { title: '核对项目', render: (_: any, r: Row) => r.item || r.title || r.section },
                { title: '来源 / 数量', render: (_: any, r: Row) => r.source || r.name },
                { title: '状态', render: (_: any, r: Row) => t(r.source_status || r.status) },
              ]}
            />
          </Card>
        }
      />
      <CenterFooter>
        <Button type="primary" disabled={!(current.source?.url || current.source_url)} onClick={source}>
          核对小结来源
        </Button>
        <Button disabled={!confirmed || current.fresh === false} onClick={sign}>
          进入签署
        </Button>
        <Button
          disabled={!summary.followup_url}
          onClick={() => c.go(summary.followup_url.replace(/^\/rehab/, ''))}
        >
          随访计划
        </Button>
      </CenterFooter>
    </>
  );
}
