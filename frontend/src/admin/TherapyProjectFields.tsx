import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import type { FormInstance } from 'antd';
import {
  AutoComplete,
  Button,
  Checkbox,
  Form,
  InputNumber,
  Radio,
  Select,
  Space,
  Table,
  Tabs,
  Typography,
} from 'antd';

export type Choice = { value: string; label: string };
export type ProjectChoice = Choice & { category: string; duration?: number; disabled: number };
type OrderChoice = { name: string; label: string; code: string; reference_amount?: number };
export type TherapyOptions = {
  departments: Choice[];
  devices: (Choice & { company?: string; department?: string })[];
  equipment_categories?: string[];
  tcm_categories?: (Choice & { company: string; disabled: boolean })[];
  orders: OrderChoice[];
  projects: ProjectChoice[];
};

type LinkRow = { name: string; default?: boolean; ward_occupies?: boolean; quantity?: number };
export type TherapySettings = {
  category?: string;
  reference_amount?: number;
  gap_minutes?: number;
  assessment: boolean;
  requires_therapist: boolean;
  therapist_count?: number;
  full_participation: boolean;
  reservation_required: boolean;
  shared_reservation: boolean;
  reservation_limit?: number;
  departments: LinkRow[];
  devices: LinkRow[];
  equipment_categories?: string[];
  tcm_categories?: string[];
  orders: LinkRow[];
};

export const therapyDefaults: TherapySettings = {
  gap_minutes: 0,
  assessment: false,
  requires_therapist: true,
  therapist_count: 1,
  full_participation: true,
  reservation_required: true,
  shared_reservation: false,
  departments: [],
  devices: [],
  orders: [],
};
const defaultCategories = ['肌骨PT', '神经PT', 'OT', '针灸', '中医治疗', '未分类'];
const yesNo = [
  { label: '是', value: true },
  { label: '否', value: false },
];
const required = [{ required: true, message: '请填写或选择' }];

function Links({
  kind,
  form,
  choices,
  orders = [],
  readOnly,
}: {
  kind: 'departments' | 'devices' | 'orders';
  form: FormInstance;
  choices: Choice[];
  orders?: OrderChoice[];
  readOnly: boolean;
}) {
  const rows: LinkRow[] = Form.useWatch(['settings', kind], form) || [];
  const isOrders = kind === 'orders';
  const isDevice = kind === 'devices';
  const subject = isOrders ? '医嘱项目' : isDevice ? '设备' : '执行科室';
  const total = rows.reduce(
    (value, row) =>
      value + (row.quantity || 0) * (orders.find((order) => order.name === row.name)?.reference_amount || 0),
    0,
  );
  return (
    <Form.List name={['settings', kind]}>
      {(fields, { add, remove }) => (
        <Space orientation="vertical" style={{ display: 'flex' }}>
          {!readOnly && (
            <Space>
              <Button
                icon={<PlusOutlined />}
                disabled={fields.length >= 100}
                onClick={() => add(isOrders ? { quantity: 1 } : {})}
              >
                添加{subject}
              </Button>
              <Button disabled={!fields.length} onClick={() => remove(fields.map((field) => field.name))}>
                清空
              </Button>
            </Space>
          )}
          <Table
            size="small"
            rowKey="key"
            pagination={false}
            dataSource={fields}
            scroll={{ x: 'max-content' }}
            columns={[
              { title: '序号', width: 60, render: (_, __, index) => index + 1 },
              {
                title: subject,
                render: (_, field) => {
                  const name = rows[field.name]?.name;
                  const options =
                    name && !choices.some((choice) => choice.value === name)
                      ? [{ value: name, label: name }, ...choices]
                      : choices;
                  return (
                    <Form.Item name={[field.name, 'name']} rules={required} style={{ margin: 0 }}>
                      <Select
                        showSearch={{ optionFilterProp: 'label' }}
                        options={options.map((choice) => ({
                          ...choice,
                          disabled: rows.some(
                            (row, index) => index !== field.name && row.name === choice.value,
                          ),
                        }))}
                        placeholder={`请选择${subject}`}
                        style={{ width: 300 }}
                      />
                    </Form.Item>
                  );
                },
              },
              ...(isOrders
                ? [
                    {
                      title: '目录参考金额',
                      render: (_: unknown, field: (typeof fields)[number]) =>
                        orders
                          .find((order) => order.name === rows[field.name]?.name)
                          ?.reference_amount?.toFixed(2) ?? '—',
                    },
                    {
                      title: '数量',
                      render: (_: unknown, field: (typeof fields)[number]) => (
                        <Form.Item name={[field.name, 'quantity']} rules={required} style={{ margin: 0 }}>
                          <InputNumber min={1} max={10000} precision={0} aria-label="关联医嘱数量" />
                        </Form.Item>
                      ),
                    },
                  ]
                : [
                    {
                      title: isDevice ? '默认设备' : '默认执行科室',
                      render: (_: unknown, field: (typeof fields)[number]) => (
                        <Checkbox
                          aria-label={isDevice ? '设为默认设备' : '设为默认执行科室'}
                          disabled={readOnly}
                          checked={!!rows[field.name]?.default}
                          onChange={(event) =>
                            form.setFieldValue(
                              ['settings', kind],
                              rows.map((row, index) => ({
                                ...row,
                                default: index === field.name && event.target.checked,
                              })),
                            )
                          }
                        />
                      ),
                    },
                  ]),
              ...(isDevice
                ? [
                    {
                      title: '病区执行时占用设备',
                      render: (_: unknown, field: (typeof fields)[number]) => (
                        <Form.Item
                          name={[field.name, 'ward_occupies']}
                          valuePropName="checked"
                          style={{ margin: 0 }}
                        >
                          <Checkbox aria-label="病区执行时占用设备" />
                        </Form.Item>
                      ),
                    },
                  ]
                : []),
              ...(!readOnly
                ? [
                    {
                      title: '操作',
                      render: (_: unknown, field: (typeof fields)[number]) => (
                        <Button
                          type="link"
                          danger
                          icon={<DeleteOutlined />}
                          onClick={() => remove(field.name)}
                        >
                          移除
                        </Button>
                      ),
                    },
                  ]
                : []),
            ]}
          />
          {isOrders && (
            <Typography.Text type="secondary">目录参考金额合计 {total.toFixed(2)}</Typography.Text>
          )}
        </Space>
      )}
    </Form.List>
  );
}

export default function TherapyProjectFields({
  form,
  categories,
  references,
  readOnly,
}: {
  form: FormInstance;
  categories: string[];
  references?: TherapyOptions;
  readOnly: boolean;
}) {
  const requiresTherapist = Form.useWatch(['settings', 'requires_therapist'], form);
  const reservation = Form.useWatch(['settings', 'reservation_required'], form);
  const shared = Form.useWatch(['settings', 'shared_reservation'], form);
  const field = (key: keyof TherapySettings) => ['settings', key];
  return (
    <>
      <div className="admin11-project-fields">
        <Form.Item name={field('category')} label="治疗类型" rules={required}>
          <AutoComplete
            options={[...new Set([...categories, ...defaultCategories])].map((value) => ({ value }))}
            filterOption={(query, option) =>
              String(option?.value || '')
                .toLowerCase()
                .includes(query.toLowerCase())
            }
            placeholder="选择或输入治疗类型"
          />
        </Form.Item>
        <Form.Item name={field('tcm_categories')} label="中医分类标签" extra="每家机构可绑定一个分类。">
          <Select
            mode="multiple"
            allowClear
            popupMatchSelectWidth={440}
            showSearch={{ optionFilterProp: 'label' }}
            placeholder="选择机构及中医分类"
            options={references?.tcm_categories?.map(({ value, label, company, disabled }) => ({
              value,
              label: `${label}${disabled ? '（停用）' : ''} · ${company}`,
              disabled,
            }))}
          />
        </Form.Item>
        <Form.Item name={field('reference_amount')} label="收费金额（目录参考）">
          <InputNumber min={0} max={99999999} precision={2} style={{ width: '100%' }} />
        </Form.Item>
        <Form.Item name={field('gap_minutes')} label="间隔时长（分钟）">
          <InputNumber min={0} max={10080} precision={0} style={{ width: '100%' }} />
        </Form.Item>
        <Form.Item name={field('assessment')} label="是否评估项目" rules={required}>
          <Radio.Group options={yesNo} />
        </Form.Item>
        <Form.Item name={field('requires_therapist')} label="需要治疗师" rules={required}>
          <Radio.Group options={yesNo} />
        </Form.Item>
        <Form.Item
          name={field('therapist_count')}
          label="治疗师数量"
          rules={requiresTherapist ? required : []}
        >
          <InputNumber
            min={1}
            max={50}
            precision={0}
            disabled={requiresTherapist === false}
            style={{ width: '100%' }}
          />
        </Form.Item>
        <Form.Item name={field('full_participation')} label="是否全程参与" rules={required}>
          <Radio.Group options={yesNo} disabled={requiresTherapist === false} />
        </Form.Item>
        <Form.Item name={field('reservation_required')} label="需要预约" rules={required}>
          <Radio.Group options={yesNo} />
        </Form.Item>
        <Form.Item name={field('shared_reservation')} label="多患者同时段预约" rules={required}>
          <Radio.Group options={yesNo} disabled={reservation === false} />
        </Form.Item>
        <Form.Item
          name={field('reservation_limit')}
          label="同时段预约数量限制"
          rules={reservation && shared ? required : []}
        >
          <InputNumber
            min={1}
            max={500}
            precision={0}
            disabled={!reservation || !shared}
            style={{ width: '100%' }}
          />
        </Form.Item>
      </div>
      <Tabs
        items={[
          {
            key: 'department',
            label: '执行科室',
            forceRender: true,
            children: (
              <Links
                form={form}
                kind="departments"
                choices={references?.departments || []}
                readOnly={readOnly}
              />
            ),
          },
          {
            key: 'device',
            label: '关联设备',
            forceRender: true,
            children: (
              <>
                <Form.Item
                  name={field('equipment_categories')}
                  label="适用设备类型"
                  extra="已选类型用于手工和智能排程。清空后允许选择符合其他排程规则的设备。"
                >
                  <Select
                    mode="multiple"
                    allowClear
                    showSearch={{ optionFilterProp: 'label' }}
                    options={(references?.equipment_categories || []).map((value) => ({
                      value,
                      label: value,
                    }))}
                    placeholder="选择适用设备类型"
                  />
                </Form.Item>
                <Links
                  form={form}
                  kind="devices"
                  choices={(references?.devices || []).map((device) => ({
                    value: device.value,
                    label: [device.label, device.company, device.department].filter(Boolean).join(' / '),
                  }))}
                  readOnly={readOnly}
                />
              </>
            ),
          },
          {
            key: 'order',
            label: '关联医嘱',
            forceRender: true,
            children: (
              <Links
                form={form}
                kind="orders"
                choices={(references?.orders || []).map((order) => ({
                  value: order.name,
                  label: `${order.label} · ${order.code}`,
                }))}
                orders={references?.orders}
                readOnly={readOnly}
              />
            ),
          },
        ]}
      />
    </>
  );
}
