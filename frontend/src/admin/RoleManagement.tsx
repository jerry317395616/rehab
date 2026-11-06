import { type ProColumns, ProTable } from '@ant-design/pro-components';
import { Alert, App, Button, Form, Input, Modal, Select, Space, Switch, Tag } from 'antd';
import { useRef, useState } from 'react';
import { useRemote } from '../patient/shared';
import { api, newRequestID } from '../services/api';

type Role = {
  name: string;
  label: string;
  code?: string;
  managed: boolean;
  restricted: boolean;
  menus: string[];
  disabled: boolean;
  protected: boolean;
  version: string;
};
type MenuGroup = { label: string; options: { value: string; label: string }[] };
type EditValues = { label: string; code?: string; restricted: boolean; menus?: string[] };
type UserOption = { value: string; label: string; assigned: boolean };
type BatchReceipt = { changed: number; unchanged: number };
type Assignment = { role: Role; operation: 'grant' | 'revoke' };

const roleAPI = <T,>(method: string, args = {}, write = false) =>
  api<T>(`admin_role_api.${method}`, args, write);

function RoleEditor({ role, onClose, onSaved }: { role?: Role; onClose: () => void; onSaved: () => void }) {
  const [form] = Form.useForm<EditValues>();
  const menuOptions = useRemote(() => roleAPI<MenuGroup[]>('menu_options'), []);
  const restricted = Form.useWatch('restricted', form) ?? role?.restricted ?? true;
  const [saving, setSaving] = useState(false);
  const { message } = App.useApp();
  return (
    <Modal
      open
      title={role ? '编辑角色' : '新增角色'}
      okText="保存"
      cancelText="取消"
      confirmLoading={saving}
      okButtonProps={{ disabled: menuOptions.busy || !!menuOptions.error }}
      onCancel={() => !saving && onClose()}
      onOk={() => form.submit()}
    >
      {menuOptions.error && <Alert type="error" showIcon title={menuOptions.error} />}
      <Form<EditValues>
        layout="vertical"
        form={form}
        initialValues={{
          label: role?.label,
          code: role?.code,
          restricted: role?.restricted ?? true,
          menus: role?.menus,
        }}
        onFinish={async (values) => {
          setSaving(true);
          try {
            await roleAPI(
              'save_role',
              {
                ...values,
                menus: values.restricted ? values.menus || [] : [],
                name: role?.name,
                expected_version: role?.version,
              },
              true,
            );
            message.success('角色已保存');
            onSaved();
          } catch (error) {
            message.error((error as Error).message);
          } finally {
            setSaving(false);
          }
        }}
      >
        <Form.Item
          name="label"
          label="角色名称"
          rules={[{ required: true, whitespace: true, message: '请输入角色名称' }]}
        >
          <Input maxLength={80} disabled={!!role && !role.managed} />
        </Form.Item>
        {(!role || role.managed) && (
          <Form.Item
            name="code"
            label="角色编码"
            rules={[
              {
                required: true,
                pattern: /^[A-Z0-9_-]{2,40}$/i,
                message: '请输入 2 至 40 位字母、数字、下划线或连字符',
              },
            ]}
          >
            <Input maxLength={40} disabled={!!role} />
          </Form.Item>
        )}
        <Form.Item name="restricted" valuePropName="checked" label="启用菜单白名单">
          <Switch />
        </Form.Item>
        {restricted && (
          <Form.Item
            name="menus"
            label="角色可见菜单"
            extra="勾选范围与用户原有业务权限取交集。此角色未勾选菜单时，白名单为空。"
          >
            <Select
              mode="multiple"
              allowClear
              options={menuOptions.data || []}
              loading={menuOptions.busy}
              placeholder="按模块选择菜单"
            />
          </Form.Item>
        )}
      </Form>
    </Modal>
  );
}

function BatchAssignment({
  assignment,
  onClose,
  onSaved,
}: {
  assignment: Assignment;
  onClose: () => void;
  onSaved: () => void;
}) {
  const { role, operation } = assignment;
  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState<{ value: string; label: React.ReactNode }[]>([]);
  const [saving, setSaving] = useState(false);
  const request = useRef<string>(undefined);
  const { message } = App.useApp();
  const users = useRemote(
    () => roleAPI<UserOption[]>('users', { search, role: role.name }),
    [search, role.name],
  );
  const action = operation === 'grant' ? '批量授权' : '批量撤权';
  return (
    <Modal
      open
      title={`${action} · ${role.label}`}
      okText={action}
      cancelText="取消"
      confirmLoading={saving}
      okButtonProps={{ disabled: !selected.length, danger: operation === 'revoke' }}
      onCancel={() => !saving && onClose()}
      onOk={async () => {
        request.current ??= newRequestID();
        setSaving(true);
        try {
          const result = await roleAPI<BatchReceipt>(
            'batch_users',
            {
              role: role.name,
              users: selected.map((user) => user.value),
              operation,
              request_id: request.current,
            },
            true,
          );
          message.success(`已变更 ${result.changed} 人，${result.unchanged} 人无需变更`);
          onSaved();
        } catch (error) {
          message.error((error as Error).message);
        } finally {
          setSaving(false);
        }
      }}
    >
      {users.error && <Alert type="error" showIcon title={users.error} />}
      <Form layout="vertical">
        <Form.Item label="院内用户" extra={`已选 ${selected.length} 人，每批最多 100 人。`}>
          <Select
            mode="multiple"
            labelInValue
            maxCount={100}
            showSearch={{ filterOption: false, onSearch: setSearch }}
            allowClear
            style={{ width: '100%' }}
            placeholder="输入姓名或账号，可跨搜索选择多位用户"
            value={selected}
            loading={users.busy}
            options={(users.data || [])
              .filter((user) => operation === 'grant' || user.assigned)
              .map((user) => ({
                value: user.value,
                label: `${user.label} · ${user.value}`,
                disabled: operation === 'grant' && user.assigned,
              }))}
            onChange={(next) => {
              request.current = undefined;
              setSelected(next);
            }}
          />
        </Form.Item>
      </Form>
    </Modal>
  );
}

export default function RoleManagement({ refresh }: { refresh: number }) {
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [editor, setEditor] = useState<{ role?: Role }>();
  const [assignment, setAssignment] = useState<Assignment>();
  const { message, modal } = App.useApp();
  const roles = useRemote(
    () => roleAPI<{ rows: Role[]; total: number }>('list_roles', { search, page }),
    [search, page, refresh],
  );
  const columns: ProColumns<Role>[] = [
    { title: '角色名称', dataIndex: 'label' },
    { title: '角色编码', render: (_, role) => role.code || role.name },
    {
      title: '角色状态',
      render: (_, role) => (
        <Tag color={role.disabled ? 'default' : 'success'}>{role.disabled ? '已停用' : '已启用'}</Tag>
      ),
    },
    {
      title: '菜单可见范围',
      render: (_, role) =>
        role.restricted ? <Tag color="processing">已选 {role.menus.length} 项</Tag> : '沿用岗位权限',
    },
    {
      title: '操作',
      valueType: 'option',
      render: (_, role) =>
        role.protected ? (
          '系统角色'
        ) : (
          <Space size={0} wrap>
            <Button type="link" onClick={() => setEditor({ role })}>
              {role.managed ? '编辑' : '配置菜单'}
            </Button>
            <Button
              type="link"
              disabled={role.disabled}
              onClick={() => setAssignment({ role, operation: 'grant' })}
            >
              批量授权
            </Button>
            <Button type="link" onClick={() => setAssignment({ role, operation: 'revoke' })}>
              批量撤权
            </Button>
            {role.managed && (
              <Button
                type="link"
                danger
                onClick={() =>
                  modal.confirm({
                    title: `删除角色「${role.label}」？`,
                    content: '请先解除该角色与用户及角色配置的关联。',
                    okText: '删除',
                    cancelText: '取消',
                    okButtonProps: { danger: true },
                    onOk: async () => {
                      try {
                        await roleAPI(
                          'delete_role',
                          { name: role.name, expected_version: role.version },
                          true,
                        );
                        message.success('角色已删除');
                        if (roles.data?.rows.length === 1 && page > 1) setPage(page - 1);
                        else roles.reload();
                      } catch (error) {
                        message.error((error as Error).message);
                        throw error;
                      }
                    },
                  })
                }
              >
                删除
              </Button>
            )}
          </Space>
        ),
    },
  ];
  return (
    <>
      {roles.error && <Alert type="error" showIcon title={roles.error} />}
      <ProTable<Role>
        rowKey="name"
        headerTitle="角色清单"
        columns={columns}
        dataSource={roles.data?.rows || []}
        loading={roles.busy}
        search={false}
        options={false}
        scroll={{ x: 'max-content' }}
        pagination={{
          current: page,
          pageSize: 20,
          total: roles.data?.total || 0,
          showSizeChanger: false,
          onChange: setPage,
        }}
        toolBarRender={() => [
          <Input.Search
            key="search"
            allowClear
            placeholder="搜索角色名称或编码"
            onSearch={(value) => {
              setPage(1);
              setSearch(value.trim());
            }}
          />,
          <Button key="create" type="primary" onClick={() => setEditor({})}>
            新增角色
          </Button>,
        ]}
      />
      {editor && (
        <RoleEditor
          role={editor.role}
          onClose={() => setEditor(undefined)}
          onSaved={() => {
            setEditor(undefined);
            roles.reload();
          }}
        />
      )}
      {assignment && (
        <BatchAssignment
          assignment={assignment}
          onClose={() => setAssignment(undefined)}
          onSaved={() => setAssignment(undefined)}
        />
      )}
    </>
  );
}
