import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import {
  Alert,
  Button,
  Col,
  DatePicker,
  Form,
  Row as GridRow,
  Input,
  Select,
  Space,
  Table,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import type { Row } from '../services/types';

const required = (label: string) => [{ required: true, message: `请填写${label}。` }];

/** A plan specifies checks only; an unperformed check never acquires a result. */
export function InspectionPlan({
  value,
  onChange,
  disabled,
}: {
  value?: Row[];
  onChange?: (value: Row[]) => void;
  disabled: boolean;
}) {
  const rows = Array.isArray(value) ? value : [];
  const change = (index: number, key: string, val: string) =>
    onChange?.(rows.map((row, at) => (at === index ? { ...row, [key]: val } : row)));
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Table
        size="small"
        rowKey={(_row, index) => String(index)}
        pagination={false}
        dataSource={rows}
        columns={[
          {
            key: 'key',
            title: '检查项标识',
            width: 170,
            render: (_value, row, index) => (
              <Input
                aria-label={`检查项标识 ${index + 1}`}
                value={row.key}
                disabled={disabled}
                onChange={(e) => change(index, 'key', e.target.value)}
              />
            ),
          },
          {
            key: 'name',
            title: '检查内容',
            render: (_value, row, index) => (
              <Input
                aria-label={`检查内容 ${index + 1}`}
                value={row.name}
                disabled={disabled}
                onChange={(e) => change(index, 'name', e.target.value)}
              />
            ),
          },
          ...(!disabled
            ? [
                {
                  key: 'remove',
                  title: '操作',
                  width: 60,
                  render: (_value: unknown, _row: Row, index: number) => (
                    <Button
                      aria-label={`删除检查项 ${index + 1}`}
                      icon={<DeleteOutlined />}
                      type="text"
                      danger
                      onClick={() => onChange?.(rows.filter((_r, at) => at !== index))}
                    />
                  ),
                },
              ]
            : []),
        ]}
        locale={{ emptyText: '请添加本次计划检查的项目，实际结果在开始办理后逐项填写。' }}
      />
      {!disabled && (
        <Button
          type="dashed"
          block
          icon={<PlusOutlined />}
          onClick={() => onChange?.([...rows, { key: crypto.randomUUID(), name: '' }])}
        >
          添加计划检查项
        </Button>
      )}
      <Typography.Text type="secondary">
        标识用于对应同一检查项的历次结果；计划审批后不能换项代替原检查。
      </Typography.Text>
    </Space>
  );
}

export function InspectionFeedback({
  record,
  form,
  options,
  draft,
}: {
  record?: Row;
  form: any;
  options: Row;
  draft: boolean;
}) {
  const checks: Row[] = record?.data?.checks || [];
  const current = Form.useWatch('inspection_checks', form) || [];
  const requiredFor = (condition: boolean, label: string) => (!draft && condition ? required(label) : []);
  if (!checks.length)
    return (
      <Alert
        type="warning"
        showIcon
        message="原计划没有有效的检查项目，请先完善计划，不能将空结果提交为正常。"
      />
    );
  return (
    <Form.List name="inspection_checks">
      {(fields) => (
        <Space direction="vertical" size={16} style={{ width: '100%' }}>
          {fields.map((field, index) => {
            const item = checks[index];
            if (!item) return null;
            const state = current[index]?.state;
            const failure = state === 'Fail';
            return (
              <div className="admin-action-check" key={field.key}>
                <Typography.Title level={5}>
                  {index + 1}. {item.name}
                </Typography.Title>
                <Form.Item name={[field.name, 'key']} hidden>
                  <Input />
                </Form.Item>
                <GridRow gutter={16}>
                  <Col xs={24} md={12}>
                    <Form.Item
                      name={[field.name, 'state']}
                      label="实际检查结论"
                      rules={
                        draft
                          ? []
                          : [
                              {
                                validator: (_rule, val) =>
                                  val && val !== 'NotChecked'
                                    ? Promise.resolve()
                                    : Promise.reject(new Error('尚未检查的项目不能正式提交。')),
                              },
                            ]
                      }
                    >
                      <Select
                        options={[
                          { value: 'NotChecked', label: '尚未检查' },
                          { value: 'Pass', label: '正常' },
                          { value: 'Fail', label: '异常' },
                          { value: 'NotApplicable', label: '不适用' },
                        ]}
                      />
                    </Form.Item>
                  </Col>
                  <Col xs={24} md={12}>
                    <Form.Item
                      name={[field.name, 'occurred_at']}
                      label="实际检查时间"
                      rules={[
                        ...requiredFor(failure, '异常发现时间'),
                        {
                          validator: (_rule, val) =>
                            !val || (dayjs(val).isValid() && !dayjs(val).isAfter(dayjs()))
                              ? Promise.resolve()
                              : Promise.reject(new Error('检查时间必须已经实际发生。')),
                        },
                      ]}
                    >
                      <DatePicker showTime format="YYYY-MM-DD HH:mm:ss" style={{ width: '100%' }} />
                    </Form.Item>
                  </Col>
                  <Col span={24}>
                    <Form.Item
                      name={[field.name, 'evidence']}
                      label="本项实际证据"
                      rules={requiredFor(['Pass', 'Fail'].includes(state), '本项证据')}
                    >
                      <Input.TextArea rows={2} maxLength={1500} />
                    </Form.Item>
                  </Col>
                  <Col span={24}>
                    <Form.Item
                      name={[field.name, 'reason']}
                      label={state === 'NotApplicable' ? '不适用原因' : '处理说明'}
                      rules={requiredFor(state === 'NotApplicable', '不适用原因')}
                    >
                      <Input.TextArea rows={2} maxLength={1500} />
                    </Form.Item>
                  </Col>
                  {failure && (
                    <>
                      <Col xs={24} md={12}>
                        <Form.Item
                          name={[field.name, 'problem_key']}
                          label="同一故障标识"
                          rules={requiredFor(true, '故障标识')}
                        >
                          <Input maxLength={140} placeholder="同一故障沿用同一标识，避免重复建工单" />
                        </Form.Item>
                      </Col>
                      <Col xs={24} md={12}>
                        <Form.Item name={[field.name, 'existing_issue']} label="已有工单（可选）">
                          <Input maxLength={140} placeholder="填写本机构真实工单号" />
                        </Form.Item>
                      </Col>
                      <Col xs={24} md={12}>
                        <Form.Item
                          name={[field.name, 'severity']}
                          label="异常级别"
                          rules={requiredFor(true, '异常级别')}
                        >
                          <Select
                            options={['Low', 'Medium', 'High', 'Critical'].map((value) => ({
                              value,
                              label: ({ Low: '低', Medium: '中', High: '高', Critical: '紧急' } as Row)[
                                value
                              ],
                            }))}
                          />
                        </Form.Item>
                      </Col>
                      <Col xs={24} md={12}>
                        <Form.Item
                          name={[field.name, 'responsible']}
                          label="处理责任人"
                          rules={requiredFor(true, '处理责任人')}
                        >
                          <Select showSearch optionFilterProp="label" options={options.users || []} />
                        </Form.Item>
                      </Col>
                    </>
                  )}
                </GridRow>
              </div>
            );
          })}
        </Space>
      )}
    </Form.List>
  );
}

export function SecurityFeedback({ record, form, draft }: { record?: Row; form: any; draft: boolean }) {
  const files = (record?.result?.attachments || []).map((file: Row) => ({
    value: file.name,
    label: file.file_name || file.name,
  }));
  const stages = [
    { key: 'change_approval', title: '变更审批' },
    { key: 'implementation', title: '实施记录' },
    { key: 'selftest', title: '自测记录' },
  ];
  return (
    <>
      <Alert
        type="info"
        showIcon
        message="分别选择当前整改记录已上传的三类独立 PDF 材料；填写编号不会代替实际附件。"
      />
      {stages.map((stage) => (
        <GridRow gutter={16} key={stage.key}>
          <Col xs={24} md={12}>
            <Form.Item
              name={`${stage.key}_reference`}
              label={`${stage.title}编号`}
              rules={draft ? [] : required(`${stage.title}编号`)}
            >
              <Input maxLength={300} />
            </Form.Item>
          </Col>
          <Col xs={24} md={12}>
            <Form.Item
              name={['classified_evidence', stage.key]}
              label={`${stage.title}材料`}
              rules={[
                ...(draft ? [] : required(`${stage.title}材料`)),
                {
                  validator: (_rule, value) =>
                    !value ||
                    stages.filter((s) => form.getFieldValue(['classified_evidence', s.key]) === value)
                      .length <= 1
                      ? Promise.resolve()
                      : Promise.reject(new Error('三类材料须分别对应独立 PDF，不能重复选择同一附件。')),
                },
              ]}
            >
              <Select
                options={files}
                allowClear
                showSearch
                optionFilterProp="label"
                placeholder="请先上传对应材料"
              />
            </Form.Item>
          </Col>
        </GridRow>
      ))}
    </>
  );
}
