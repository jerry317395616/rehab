import {
  DrawerForm,
  ProDescriptions,
  ProFormCheckbox,
  ProFormDatePicker,
  ProFormSelect,
} from '@ant-design/pro-components';
import { Alert, App, Button, Flex, Form, Radio, Spin, Typography } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { useEffect, useRef, useState } from 'react';
import type { Draft, NewSlot, Order, OrderPlanning, Slot } from './service';
import { create, errorMessage, read, slots } from './service';

export default function BookingDrawer({
  draft,
  date,
  calendar,
  pickedSlot,
  onClose,
  onSlots,
  onBooked,
  onReschedule,
}: {
  draft: Draft;
  date: string;
  calendar: boolean;
  pickedSlot?: string;
  onClose: () => void;
  onSlots: (slots: Slot[]) => void;
  onBooked: (name: string, date: string) => void;
  onReschedule: (slot: NewSlot) => void;
}) {
  const [form] = Form.useForm();
  const orderName = Form.useWatch<string>('order', form);
  const [planning, setPlanning] = useState<OrderPlanning>();
  const [error, setError] = useState<string>();
  const [failure, setFailure] = useState<string>();
  const [loading, setLoading] = useState(false);
  const [choices, setChoices] = useState<Slot[]>([]);
  const [selection, setSelection] = useState<Slot>();
  const [reasons, setReasons] = useState<string[]>();
  const [target, setTarget] = useState(draft.at);
  const request = useRef<{ body: string; uuid: string }>(undefined);
  const lookup = useRef(0);
  const { message } = App.useApp();
  const task = draft.task;
  const title = task ? '选择改约时段' : '新建治疗预约';

  useEffect(() => {
    if (!orderName) return;
    let active = true;
    read<OrderPlanning>('planning', { name: orderName })
      .then((value) => {
        if (active) setPlanning(value);
      })
      .catch((reason) => {
        if (active) setFailure(errorMessage(reason));
      });
    return () => {
      active = false;
    };
  }, [orderName]);
  useEffect(
    () => () => {
      lookup.current += 1;
    },
    [],
  );
  useEffect(() => {
    const chosen = choices.find((item) => item.starts_at === pickedSlot);
    if (chosen) setSelection(chosen);
  }, [pickedSlot, choices]);

  function clearSlots() {
    lookup.current += 1;
    setLoading(false);
    setError(undefined);
    setSelection(undefined);
    setChoices([]);
    setReasons(undefined);
    onSlots([]);
  }

  async function findSlots(wholeDay = false) {
    setError(undefined);
    try {
      await form.validateFields(['order', 'date', 'room']);
    } catch {
      return;
    }
    const fields = form.getFieldsValue();
    const id = ++lookup.current;
    setLoading(true);
    setSelection(undefined);
    setChoices([]);
    setReasons(undefined);
    onSlots([]);
    try {
      const result = await slots({
        name: fields.order,
        date: dayjs(fields.date).format('YYYY-MM-DD'),
        room: fields.room,
        equipment: fields.equipment || [],
        collaborators: fields.collaborators || [],
        at: wholeDay ? undefined : target,
        therapist: task?.assigned_to || draft.therapist,
        task: task?.name,
      });
      if (id !== lookup.current) return;
      setChoices(result.slots);
      setSelection(result.slots.length === 1 ? result.slots[0] : undefined);
      setReasons(result.reasons);
      onSlots(result.slots);
    } catch (reason) {
      if (id === lookup.current) setError(errorMessage(reason));
    } finally {
      if (id === lookup.current) setLoading(false);
    }
  }

  return (
    <DrawerForm
      title={title}
      open
      form={form}
      width="min(640px, 100vw)"
      drawerProps={{ destroyOnHidden: true, mask: !calendar }}
      initialValues={{
        order: task?.rehab_order || draft.order,
        date: dayjs(draft.at ? draft.at.slice(0, 10) : date),
        room: task?.room,
        equipment:
          task?.rehab_equipments?.map((item) => item.equipment) ||
          (task?.equipment ? [task.equipment] : []),
        collaborators:
          task?.rehab_collaborators?.map((item) => item.therapist) || [],
      }}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      onValuesChange={(changed) => {
        if (!('risk' in changed)) clearSlots();
        if ('date' in changed) setTarget(undefined);
        if ('order' in changed) {
          setPlanning(undefined);
          setFailure(undefined);
          form.setFieldsValue({
            room: undefined,
            equipment: [],
            collaborators: [],
            risk: false,
          });
        }
      }}
      submitter={{
        submitButtonProps: { disabled: !selection || loading },
        searchConfig: { submitText: task ? '预览改约影响' : '确认预约' },
      }}
      onFinish={async (fields) => {
        if (!selection) return false;
        const proposed: NewSlot = {
          ...selection,
          room: fields.room,
          equipment_list: fields.equipment || [],
          collaborators: fields.collaborators || [],
        };
        if (task) {
          onReschedule(proposed);
          return true;
        }
        const { therapist_label, ...booking } = proposed;
        const data = {
          ...booking,
          rehab_order: fields.order,
          risk_acknowledged: fields.risk,
        };
        const body = JSON.stringify(data);
        if (request.current?.body !== body)
          request.current = { body, uuid: crypto.randomUUID() };
        try {
          const saved = await create({
            ...data,
            request_id: request.current.uuid,
          });
          message.success('治疗预约已确认');
          onBooked(saved.task.name, selection.starts_at.slice(0, 10));
          return true;
        } catch (reason) {
          setError(errorMessage(reason));
          setSelection(undefined);
          setChoices([]);
          onSlots([]);
          return false;
        }
      }}
    >
      <ProFormSelect
        name="order"
        label="康复医嘱"
        showSearch
        disabled={Boolean(draft.order || task)}
        params={{ date }}
        request={async ({ keyWords }) => {
          if (draft.order || task) return [];
          try {
            const result = await read<{ data: Order[] }>('orders', {
              date,
              keyword: keyWords,
              therapist: draft.therapist,
              at: draft.at,
              page_size: 30,
            });
            return result.data.map((row) => ({
              value: row.name,
              label: `${row.patient_name} · ${row.therapy_type} · ${row.name}`,
            }));
          } catch (reason) {
            setError(errorMessage(reason));
            return [];
          }
        }}
        fieldProps={{ filterOption: false }}
        rules={[{ required: true }]}
      />
      {failure && <Alert showIcon type="error" title={failure} />}
      {orderName && !planning && !failure && <Spin />}
      {planning && (
        <>
          {planning.booking_error ? (
            <Alert showIcon type="warning" title={planning.booking_error} />
          ) : planning.booking_confirmed ? (
            <Alert showIcon type="info" title="CA 待签章 · 已确认可预约" />
          ) : null}
          {!planning.resources.some(
            (resource) => resource.resource_type === 'Room',
          ) && (
            <Alert
              type="warning"
              showIcon
              title="当前机构和科室没有可选治疗场地"
              description="请在「基础数据 → 治疗资源档案」核对该科室的场地是否已启用。"
            />
          )}
          <ProDescriptions
            size="small"
            column={2}
            dataSource={planning.order}
            columns={[
              { title: '患者', dataIndex: 'patient_name' },
              { title: '治疗项目', dataIndex: 'therapy_type' },
              {
                title: '剩余可约',
                render: () => `${planning.counts.remaining} 次`,
              },
              {
                title: '项目时长',
                render: () => `${planning.duration || '—'} 分钟`,
              },
            ]}
          />
          {planning.order.clinical_notes && (
            <Alert
              type="info"
              showIcon
              title="医嘱注意事项"
              description={planning.order.clinical_notes}
            />
          )}
          <ProFormDatePicker
            name="date"
            label={`治疗日期（${planning.timezone}）`}
            rules={[{ required: true }]}
            fieldProps={{
              disabledDate: (value: Dayjs) =>
                value.isBefore(planning.date, 'day'),
            }}
          />
          <ProFormSelect
            name="room"
            label="治疗场地"
            rules={[{ required: true }]}
            options={planning.resources
              .filter((item) => item.resource_type === 'Room')
              .map((item) => ({ label: item.resource_name, value: item.name }))}
          />
          <ProFormSelect
            name="equipment"
            mode="multiple"
            label="治疗设备"
            options={planning.resources
              .filter((item) => item.resource_type === 'Equipment')
              .map((item) => ({ label: item.resource_name, value: item.name }))}
          />
          {(planning.rules.therapist_count > 1 ||
            Boolean(task?.rehab_collaborators?.length)) && (
            <ProFormSelect
              name="collaborators"
              mode="multiple"
              label="协作治疗师"
              options={planning.therapists.map((item) => ({
                label: item.full_name || item.name,
                value: item.name,
              }))}
            />
          )}
          <Flex gap={8} align="center" wrap>
            <Button
              loading={loading}
              disabled={Boolean(planning.booking_error)}
              onClick={() => void findSlots()}
            >
              {target ? `核验 ${target.slice(11, 16)} 时段` : '查询可约时段'}
            </Button>
            {target && (
              <Button
                disabled={loading || Boolean(planning.booking_error)}
                onClick={() => {
                  setTarget(undefined);
                  void findSlots(true);
                }}
              >
                查当天其他时段
              </Button>
            )}
          </Flex>
          {reasons && !choices.length && (
            <Alert
              type="warning"
              showIcon
              title="所选条件下没有可预约时段"
              description={
                reasons.length
                  ? reasons.join(' ')
                  : '请核对日期、责任分派和选择的开始时间。'
              }
            />
          )}
          {choices.length > 0 && (
            <Radio.Group
              style={{ marginBlock: 12 }}
              value={selection?.starts_at}
              onChange={(event) =>
                setSelection(
                  choices.find((item) => item.starts_at === event.target.value),
                )
              }
            >
              <Flex vertical gap={6}>
                {choices.map((item) => (
                  <Radio key={item.starts_at} value={item.starts_at}>
                    {item.starts_at.slice(11, 16)}–{item.ends_at.slice(11, 16)}{' '}
                    · {item.therapist_label}
                  </Radio>
                ))}
              </Flex>
            </Radio.Group>
          )}
          {selection && !task && (
            <Typography.Paragraph>
              确认后剩余可约 {Math.max(0, planning.counts.remaining - 1)} 次
            </Typography.Paragraph>
          )}
          {!task && (
            <ProFormCheckbox
              name="risk"
              rules={[
                {
                  validator: async (_, value) => {
                    if (!value)
                      throw new Error('请核对本次预约及医嘱注意事项。');
                  },
                },
              ]}
            >
              已核对本次预约及医嘱注意事项
            </ProFormCheckbox>
          )}
        </>
      )}
      {error && <Alert showIcon type="error" title={error} />}
    </DrawerForm>
  );
}
