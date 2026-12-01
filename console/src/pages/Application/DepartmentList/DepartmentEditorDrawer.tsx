import { ApartmentOutlined } from '@ant-design/icons';
import {
  DrawerForm,
  ProFormSelect,
  ProFormSwitch,
  ProFormText,
} from '@ant-design/pro-components';
import { Alert, App, Button, Form, Grid, Tabs } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { statusOf } from '@/services/rehab/auth';
import { creationError } from '../UserList/creationErrors';
import DepartmentCreateFields from './DepartmentCreateFields';
import createStyles from './DepartmentCreateForm.module.css';
import styles from './DepartmentDirectory.module.css';
import MedicalMappings from './MedicalMappings';
import {
  createDepartment,
  type DepartmentContext,
  type DepartmentField,
  type DepartmentOptions,
  type DepartmentValues,
  departmentValues,
  getDepartment,
  getDepartmentOptions,
  previewDepartment,
  saveDepartment,
  searchDepartmentCompanies,
  searchDepartmentParents,
} from './service';

export type DepartmentEditor =
  | { kind: 'create'; company?: string; parent?: string }
  | { kind: 'view' | 'edit'; department: string };
export default function DepartmentEditorDrawer({
  editor,
  onClose,
  onSaved,
}: {
  editor?: DepartmentEditor;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [form] = Form.useForm<DepartmentValues>();
  const company = Form.useWatch('company', form);
  const parent = Form.useWatch('parent_department', form);
  const { message, modal } = App.useApp();
  const screens = Grid.useBreakpoint();
  const [options, setOptions] = useState<DepartmentOptions>();
  const [context, setContext] = useState<DepartmentContext>();
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [tab, setTab] = useState('basic');
  const [error, setError] = useState<string>();
  const [attempt, setAttempt] = useState(0);
  const working = useRef(false);
  const dirty = useRef(false);
  useEffect(() => {
    let active = true;
    setOptions(undefined);
    setContext(undefined);
    setError(undefined);
    setLoading(Boolean(editor));
    dirty.current = false;
    setTab('basic');
    form.resetFields();
    if (!editor) return;
    const task =
      editor.kind === 'create'
        ? getDepartmentOptions().then((value) => {
            if (!active) return;
            setOptions(value);
            form.setFieldsValue({
              company: editor.company,
              parent_department: editor.parent,
              is_group: 0,
              disabled: 0,
            });
          })
        : getDepartment(editor.department).then((value) => {
            if (!active) return;
            setContext(value);
            form.setFieldsValue({
              ...value.department,
              is_group: Boolean(value.department.is_group),
              disabled: Boolean(value.department.disabled),
            });
          });
    task
      .catch((reason) => {
        if (active)
          setError(creationError(reason, '无法读取部门资料，请重试。').message);
        if (statusOf(reason) === 401)
          window.dispatchEvent(new Event('rehab:session-expired'));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [editor, attempt, form]);
  const creating = editor?.kind === 'create';
  const canCreate = Boolean(
    options?.can_create &&
      options.create_fields.includes('department_name') &&
      options.create_fields.includes('company'),
  );
  const canSave = Boolean(
    creating ? canCreate : editor?.kind === 'edit' && context?.can_edit,
  );
  const fields = creating
    ? options?.create_fields || []
    : context?.write_fields || [];
  const visible = new Set<DepartmentField>([
    ...(options?.create_fields || []),
    ...(context?.read_fields || []),
  ]);
  const allowed = (field: DepartmentField) => canSave && fields.includes(field);
  function close() {
    if (working.current) return;
    if (canSave && dirty.current)
      modal.confirm({
        title: '放弃尚未保存的部门资料？',
        okText: '放弃',
        cancelText: '继续编辑',
        onOk: onClose,
      });
    else onClose();
  }
  const placementFields = (
    <>
      {visible.has('company') && (
        <ProFormSelect
          name="company"
          label="所属公司"
          disabled={!creating || !allowed('company')}
          rules={[{ required: true, message: '请选择公司' }]}
          showSearch
          debounceTime={300}
          request={async ({ keyWords }) =>
            searchDepartmentCompanies(
              keyWords || (!creating && form.getFieldValue('company')) || '',
            )
          }
          fieldProps={{
            virtual: creating ? false : undefined,
            filterOption: false,
            allowClear: false,
            'aria-label': '所属公司',
          }}
          placeholder="搜索并选择公司"
          extra="创建后无法更改所属公司。"
        />
      )}
      {visible.has('parent_department') && (
        <ProFormSelect
          key={creating ? company || 'no-company' : 'edit-parent'}
          name="parent_department"
          label="上级部门"
          disabled={!allowed('parent_department') || !company}
          params={{ company }}
          showSearch
          debounceTime={300}
          request={async ({ keyWords }) =>
            company
              ? searchDepartmentParents(
                  company,
                  keyWords || '',
                  editor && editor.kind !== 'create'
                    ? editor.department
                    : undefined,
                )
              : []
          }
          fieldProps={{
            virtual: creating ? false : undefined,
            filterOption: false,
            allowClear: true,
            'aria-label': '上级部门',
          }}
          placeholder={company ? '选择上级部门（可选）' : '请先选择所属公司'}
          extra={
            creating
              ? '留空时挂在公共根节点下。'
              : '仅可选择同公司启用的分组部门；留空放在公共根节点下。'
          }
        />
      )}
    </>
  );
  return (
    <DrawerForm<DepartmentValues>
      name="department-editor"
      title={
        creating ? (
          <span className={createStyles.drawerTitle}>
            <span className={createStyles.drawerIcon} aria-hidden="true">
              <ApartmentOutlined />
            </span>
            {parent && visible.has('parent_department')
              ? '新增下级部门'
              : '新增部门'}
          </span>
        ) : editor?.kind === 'edit' ? (
          '编辑部门'
        ) : (
          '部门详情'
        )
      }
      open={Boolean(editor)}
      onFinishFailed={({ errorFields }) => {
        const name = errorFields[0]?.name;
        if (!name) return;
        setTab('basic');
        requestAnimationFrame(() =>
          form.scrollToField(name, { block: 'center', focus: true }),
        );
      }}
      form={form}
      width="min(var(--department-drawer-width, 600px), 100vw)"
      disabled={saving}
      scrollToFirstError={{ block: 'center', focus: true }}
      loading={loading}
      onValuesChange={(changed) => {
        dirty.current = true;
        setError(undefined);
        if (creating && Object.hasOwn(changed, 'company'))
          form.setFieldValue('parent_department', undefined);
      }}
      onOpenChange={(open) => {
        if (!open) close();
      }}
      drawerProps={{
        destroyOnHidden: true,
        rootClassName: creating ? createStyles.createDrawer : undefined,
        styles: creating
          ? {
              body: {
                background: 'var(--ant-color-bg-layout, #f5f7f7)',
                padding: screens.sm ? 20 : 12,
              },
            }
          : undefined,
        closable: !saving,
        keyboard: !saving,
        mask: { closable: !saving },
      }}
      submitter={
        canSave && tab === 'basic'
          ? {
              searchConfig: {
                submitText: creating ? '创建部门' : '保存',
                resetText: '取消',
              },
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
        if (!editor || !canSave || tab !== 'basic' || working.current)
          return false;
        working.current = true;
        setSaving(true);
        setError(undefined);
        try {
          const data = departmentValues(
            editor.kind === 'create'
              ? { parent_department: null, ...values }
              : values,
            fields,
          );
          if (editor.kind === 'create') {
            const created = await createDepartment(data);
            void message.success(`部门“${created.name}”已创建。`);
          } else if (context) {
            const preview = await previewDepartment(
              editor.department,
              context.department.modified,
              data,
            );
            if (preview.reasons.length) {
              const confirmed = await new Promise<boolean>((resolve) => {
                modal.confirm({
                  title: '确认部门变更',
                  content: (
                    <div>
                      {preview.reasons.map((reason) => (
                        <p key={reason}>{reason}</p>
                      ))}
                    </div>
                  ),
                  okText: '确认保存',
                  cancelText: '继续编辑',
                  onOk: () => {
                    resolve(true);
                  },
                  onCancel: () => {
                    resolve(false);
                  },
                });
              });
              if (!confirmed) return false;
            }
            await saveDepartment(
              editor.department,
              context.department.modified,
              data,
              preview.token,
            );
          } else return false;
          if (!creating) void message.success('部门资料已保存。');
          dirty.current = false;
          onSaved();
          onClose();
          return true;
        } catch (reason) {
          setError(
            creationError(reason, '保存失败，请检查资料后重试。').message,
          );
          if (statusOf(reason) === 401)
            window.dispatchEvent(new Event('rehab:session-expired'));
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
                size="small"
                disabled={saving}
                onClick={() => {
                  if (canSave && dirty.current)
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
      {creating &&
        options &&
        (canCreate ? (
          <DepartmentCreateFields fields={options.create_fields}>
            {placementFields}
          </DepartmentCreateFields>
        ) : (
          <Alert
            type="warning"
            showIcon
            title="当前账号无法创建部门"
            description={
              options.can_create
                ? '请核对部门名称和所属公司的创建权限。'
                : '请核对部门的新增权限。'
            }
          />
        ))}
      {!creating && context && (
        <Tabs
          activeKey={tab}
          onChange={(next) => {
            if (dirty.current && canSave) {
              message.info('请先保存或取消部门资料修改，再维护医疗科室关联。');
              return;
            }
            setTab(next);
          }}
          items={[
            {
              key: 'basic',
              label: '部门资料',
              forceRender: true,
              children: (
                <div className={styles.editorFields}>
                  {context?.is_root && (
                    <Alert
                      type="info"
                      showIcon
                      title="系统公共根节点仅供查看。"
                      style={{ marginBottom: 16 }}
                    />
                  )}
                  <ProFormText
                    name="name"
                    label="部门编号"
                    disabled
                    extra="可从部门列表的“更多操作”中重命名。"
                  />
                  {visible.has('department_name') && (
                    <ProFormText
                      name="department_name"
                      label="部门名称"
                      disabled
                    />
                  )}
                  {placementFields}
                  {visible.has('is_group') && (
                    <ProFormSwitch
                      name="is_group"
                      label="分组部门"
                      disabled={!allowed('is_group')}
                      extra="分组部门可以添加下级；存在下级时不能改为普通部门。"
                    />
                  )}
                  {visible.has('disabled') && (
                    <ProFormSwitch
                      name="disabled"
                      label="停用"
                      disabled={!allowed('disabled')}
                      extra="只修改当前部门状态，下级部门分别管理。"
                    />
                  )}
                </div>
              ),
            },
            ...(!creating &&
            context?.department.company &&
            !context.is_root &&
            editor
              ? [
                  {
                    key: 'mappings',
                    label: '关联医疗科室',
                    children: (
                      <MedicalMappings
                        key={editor.department}
                        department={editor.department}
                      />
                    ),
                  },
                ]
              : []),
          ]}
        />
      )}
    </DrawerForm>
  );
}
