import { PlusOutlined } from '@ant-design/icons';
import {
  type ActionType,
  DrawerForm,
  ProFormDigit,
  ProFormSelect,
  ProFormSwitch,
  ProFormText,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import { Alert, App, Button, Form, Input, Result, Tabs } from 'antd';
import React, { useEffect, useRef, useState } from 'react';
import { errorMessage } from './feedback';
import SchemeList from './SchemeList';
import {
  get,
  getOrderItem,
  getOrderItems,
  type OrderItem,
  post,
  projectValues,
  searchTherapies,
} from './service';

type OrderOptions = {
  can_create: boolean;
  read_fields: string[];
  write_fields: string[];
  can_read_schemes: boolean;
};
type Editor =
  | { kind: 'create' }
  | { kind: 'view' | 'edit' | 'schemes'; name: string };
export default function OrderCatalog() {
  const actionRef = useRef<ActionType>(undefined);
  const [options, setOptions] = useState<OrderOptions>();
  const [editor, setEditor] = useState<Editor>();
  const [error, setError] = useState<string>();
  const [failed, setFailed] = useState(false);
  const [tab, setTab] = useState('basic');
  const [context, setContext] =
    useState<Awaited<ReturnType<typeof getOrderItem>>>();
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [form] = Form.useForm();
  const { message, modal } = App.useApp();
  const dirty = useRef(false);
  const working = useRef(false);
  useEffect(() => {
    let active = true;
    get<OrderOptions>('charge_order_item', 'get_options')
      .then((value) => {
        if (active) setOptions(value);
      })
      .catch((reason) => {
        if (active) {
          setError(errorMessage(reason));
          setFailed(true);
        }
      });
    return () => {
      active = false;
    };
  }, []);
  useEffect(() => {
    let active = true;
    form.resetFields();
    setContext(undefined);
    setError(undefined);
    dirty.current = false;
    setTab(editor?.kind === 'schemes' ? 'schemes' : 'basic');
    if (!editor) return;
    if (editor.kind === 'create') {
      form.setFieldsValue({ default_sessions: 1, disabled: false });
      return;
    }
    setLoading(true);
    getOrderItem(editor.name)
      .then((value) => {
        if (active) {
          setContext(value);
          form.setFieldsValue({
            ...value.item,
            disabled: Boolean(value.item.disabled),
          });
        }
      })
      .catch((reason) => {
        if (active) setError(errorMessage(reason));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [editor, attempt, form]);
  const creating = editor?.kind === 'create';
  const canSave = Boolean(
    creating
      ? options?.can_create
      : editor?.kind === 'edit' && context?.can_edit,
  );
  const fields = creating
    ? options?.write_fields || []
    : context?.write_fields || [];
  const readable = new Set(options?.read_fields || []);
  const visible = new Set(creating ? fields : context?.read_fields || []);
  const allowed = (field: string) => canSave && fields.includes(field);
  function close() {
    if (working.current) return;
    if (canSave && dirty.current)
      modal.confirm({
        title: '放弃尚未保存的医嘱项目资料？',
        okText: '放弃',
        cancelText: '继续编辑',
        onOk: () => setEditor(undefined),
      });
    else setEditor(undefined);
  }
  if (failed)
    return (
      <Result
        status="403"
        title={error || '当前账号没有康复医嘱项目查看权限'}
        extra={
          <Button
            onClick={() => {
              setFailed(false);
              setError(undefined);
              void actionRef.current?.reload();
            }}
          >
            重新加载
          </Button>
        }
      />
    );
  return (
    <>
      {!editor && error && <Alert showIcon type="error" title={error} />}
      <ProTable<OrderItem>
        rowKey="name"
        actionRef={actionRef}
        headerTitle="康复医嘱项目"
        request={getOrderItems}
        form={{ name: 'order-item-search' }}
        pagination={{ defaultPageSize: 20, showSizeChanger: true }}
        scroll={{ x: 1100 }}
        columns={[
          {
            title: '编码或名称',
            dataIndex: 'keyword',
            hideInTable: true,
            fieldProps: { placeholder: '医嘱项目编码或名称', maxLength: 120 },
          },
          { title: '编码', dataIndex: 'name', search: false, width: 170 },
          {
            title: '医嘱项目名称',
            dataIndex: 'item_name',
            search: false,
            hideInTable: !readable.has('item_name'),
            width: 220,
          },
          {
            title: '治疗项目',
            dataIndex: 'therapy_type',
            search: false,
            hideInTable: !readable.has('therapy_type'),
            width: 210,
          },
          {
            title: '默认期限',
            dataIndex: 'order_term',
            search: false,
            hideInTable: !readable.has('order_term'),
            valueEnum: { 'Long Term': '长期', Temporary: '临时' },
          },
          {
            title: '默认次数',
            dataIndex: 'default_sessions',
            search: false,
            hideInTable: !readable.has('default_sessions'),
          },
          {
            title: '状态',
            dataIndex: 'disabled',
            valueType: 'select',
            search: readable.has('disabled') ? undefined : false,
            hideInTable: !readable.has('disabled'),
            valueEnum: {
              0: { text: '启用', status: 'Success' },
              1: { text: '停用', status: 'Default' },
            },
          },
          {
            title: '操作',
            valueType: 'option',
            fixed: 'right',
            width: 230,
            render: (_, row) => [
              <Button
                key="view"
                type="link"
                onClick={() => setEditor({ kind: 'view', name: row.name })}
              >
                查看
              </Button>,
              row.can_edit && (
                <Button
                  key="edit"
                  type="link"
                  onClick={() => setEditor({ kind: 'edit', name: row.name })}
                >
                  编辑
                </Button>
              ),
              options?.can_read_schemes && (
                <Button
                  key="schemes"
                  type="link"
                  onClick={() => setEditor({ kind: 'schemes', name: row.name })}
                >
                  收费关联
                </Button>
              ),
            ],
          },
        ]}
        toolBarRender={() =>
          options?.can_create
            ? [
                <Button
                  key="create"
                  type="primary"
                  icon={<PlusOutlined />}
                  onClick={() => setEditor({ kind: 'create' })}
                >
                  新增医嘱项目
                </Button>,
              ]
            : []
        }
        onRequestError={(reason) => {
          setError(errorMessage(reason));
          setFailed(true);
        }}
      />
      <DrawerForm
        name="charge-order-item"
        title={creating ? '新增康复医嘱项目' : '康复医嘱项目详情'}
        form={form}
        open={Boolean(editor)}
        width="min(1000px, 100vw)"
        loading={loading}
        drawerProps={{
          destroyOnHidden: true,
          closable: !saving,
          keyboard: !saving,
          mask: { closable: !saving },
        }}
        onOpenChange={(open) => {
          if (!open) close();
        }}
        onValuesChange={() => {
          dirty.current = true;
          setError(undefined);
        }}
        submitter={
          canSave && tab === 'basic'
            ? {
                searchConfig: { submitText: '保存医嘱项目', resetText: '取消' },
                render: (_, buttons) => [
                  <Button key="cancel" disabled={saving} onClick={close}>
                    取消
                  </Button>,
                  buttons[1],
                ],
              }
            : { render: () => <Button onClick={close}>关闭</Button> }
        }
        onFinish={async (values) => {
          if (!canSave || working.current) return false;
          working.current = true;
          setSaving(true);
          setError(undefined);
          try {
            const data = projectValues(values, fields);
            if (context && data.disabled !== context.item.disabled) {
              const accepted = await new Promise<boolean>((resolve) => {
                const dialog = modal.confirm({
                  title: '确认医嘱项目状态变更',
                  content: (
                    <>
                      <p>请输入完整医嘱项目编码：{context.item.name}</p>
                      <Input
                        aria-label="确认医嘱项目编码"
                        onChange={(event) =>
                          dialog.update({
                            okButtonProps: {
                              disabled:
                                event.target.value !== context.item.name,
                            },
                          })
                        }
                      />
                    </>
                  ),
                  okButtonProps: { disabled: true },
                  okText: '确认变更',
                  cancelText: '继续编辑',
                  onOk: () => {
                    resolve(true);
                  },
                  onCancel: () => {
                    resolve(false);
                  },
                });
              });
              if (!accepted) return false;
            }
            await post('charge_order_item', 'save_order_item', {
              name: context?.item.name,
              modified: context?.item.modified,
              values: data,
              confirm_name: context?.item.name,
            });
            dirty.current = false;
            setEditor(undefined);
            void actionRef.current?.reload();
            void message.success('康复医嘱项目已保存。');
            return true;
          } catch (reason) {
            setError(errorMessage(reason));
            return false;
          } finally {
            working.current = false;
            setSaving(false);
          }
        }}
      >
        <Form.Item key="feedback" hidden={!error}>
          {error && (
            <Alert
              showIcon
              type="error"
              title={error}
              action={
                <Button
                  disabled={saving}
                  size="small"
                  onClick={() => {
                    if (dirty.current)
                      modal.confirm({
                        title: '重新加载会丢弃当前编辑，是否继续？',
                        okText: '重新加载',
                        cancelText: '继续编辑',
                        onOk: () => setAttempt((value) => value + 1),
                      });
                    else setAttempt((value) => value + 1);
                  }}
                >
                  重新加载
                </Button>
              }
            />
          )}
        </Form.Item>
        <Tabs
          activeKey={tab}
          onChange={setTab}
          items={[
            {
              key: 'basic',
              label: '医嘱项目资料',
              forceRender: true,
              children: (
                <>
                  {visible.has('code') && (
                    <ProFormText
                      name="code"
                      label="医嘱项目编码"
                      disabled={!creating || !allowed('code')}
                      rules={[
                        {
                          required: true,
                          whitespace: true,
                          message: '请输入编码',
                        },
                      ]}
                      fieldProps={{ maxLength: 40 }}
                    />
                  )}
                  {visible.has('item_name') && (
                    <ProFormText
                      name="item_name"
                      label="医嘱项目名称"
                      disabled={!allowed('item_name')}
                      rules={[
                        {
                          required: true,
                          whitespace: true,
                          message: '请输入名称',
                        },
                      ]}
                      fieldProps={{ maxLength: 140 }}
                    />
                  )}
                  {visible.has('therapy_type') && (
                    <ProFormSelect
                      name="therapy_type"
                      label="对应治疗项目"
                      disabled={!allowed('therapy_type')}
                      showSearch
                      debounceTime={300}
                      request={async ({ keyWords }) =>
                        searchTherapies(
                          keyWords || form.getFieldValue('therapy_type') || '',
                        )
                      }
                      fieldProps={{ filterOption: false }}
                      rules={[{ required: true, message: '请选择治疗项目' }]}
                    />
                  )}
                  {visible.has('order_term') && (
                    <ProFormSelect
                      name="order_term"
                      label="默认医嘱期限"
                      disabled={!allowed('order_term')}
                      options={[
                        { value: 'Long Term', label: '长期' },
                        { value: 'Temporary', label: '临时' },
                      ]}
                    />
                  )}
                  {visible.has('default_sessions') && (
                    <ProFormDigit
                      name="default_sessions"
                      label="默认治疗次数"
                      disabled={!allowed('default_sessions')}
                      min={1}
                      max={10000}
                      fieldProps={{ precision: 0 }}
                      rules={[{ required: true, message: '请填写次数' }]}
                    />
                  )}
                  {visible.has('description') && (
                    <ProFormTextArea
                      name="description"
                      label="项目说明"
                      disabled={!allowed('description')}
                      fieldProps={{ maxLength: 2000 }}
                    />
                  )}
                  {visible.has('disabled') && (
                    <ProFormSwitch
                      name="disabled"
                      label="停用"
                      disabled={!allowed('disabled')}
                    />
                  )}
                </>
              ),
            },
            ...(!creating && context && options?.can_read_schemes
              ? [
                  {
                    key: 'schemes',
                    label: '关联收费项目',
                    children: <SchemeList orderItem={context.item.name} />,
                  },
                ]
              : []),
          ]}
        />
      </DrawerForm>
    </>
  );
}
