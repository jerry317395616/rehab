import { BankOutlined } from '@ant-design/icons';
import { DrawerForm } from '@ant-design/pro-components';
import { Alert, App, Button, Form } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { statusOf } from '@/services/rehab/auth';
import { creationError } from '../UserList/creationErrors';
import styles from './Organization.module.css';

import OrganizationFields from './OrganizationFields';
import {
  type CompanyContext,
  type CompanyOptions,
  type CompanyValues,
  companyValues,
  createCompany,
  getCompany,
  getCompanyOptions,
  saveCompany,
} from './service';

export type CompanyEditor =
  | { kind: 'create' }
  | { kind: 'view' | 'edit'; company: string };
export default function CompanyEditorDrawer({
  editor,
  onClose,
  onSaved,
}: {
  editor?: CompanyEditor;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [form] = Form.useForm<CompanyValues>();
  const { message, modal } = App.useApp();
  const [options, setOptions] = useState<CompanyOptions>();
  const [context, setContext] = useState<CompanyContext>();
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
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
    form.resetFields();
    if (!editor) return;
    const task =
      editor.kind === 'create'
        ? getCompanyOptions().then((value) => {
            if (!active) return;
            setOptions(value);
            form.setFieldsValue({
              ...value.defaults,
              is_group: value.defaults.is_group ? 1 : 0,
            });
          })
        : getCompany(editor.company).then((value) => {
            if (!active) return;
            setContext(value);
            form.setFieldsValue({
              ...value.company,
              is_group: value.company.is_group ? 1 : 0,
            });
          });
    task
      .catch((reason) => {
        if (active)
          setError(creationError(reason, '无法读取机构资料，请重试。').message);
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
  const canSave = Boolean(
    creating
      ? options?.can_create
      : editor?.kind === 'edit' && context?.can_edit,
  );
  const fields = creating
    ? options?.create_fields || []
    : context?.write_fields || [];
  const visible = creating
    ? options?.create_fields || []
    : context?.read_fields || [];
  const company =
    editor && editor.kind !== 'create' ? editor.company : undefined;
  function close() {
    if (working.current) return;
    if (canSave && dirty.current)
      modal.confirm({
        title: '放弃尚未保存的机构资料？',
        okText: '放弃',
        cancelText: '继续编辑',
        onOk: onClose,
      });
    else onClose();
  }
  return (
    <DrawerForm<CompanyValues>
      name="company-editor"
      title={
        <span className={styles.drawerTitle}>
          <span className={styles.brand}>
            <BankOutlined aria-hidden="true" />
          </span>
          <span>
            {creating
              ? '新增机构'
              : editor?.kind === 'edit'
                ? '编辑机构'
                : '机构详情'}
            {company && <small>{company}</small>}
          </span>
        </span>
      }
      open={Boolean(editor)}
      form={form}
      width="min(700px, 100vw)"
      disabled={saving}
      scrollToFirstError={{ block: 'center', focus: true }}
      loading={loading}
      onValuesChange={() => {
        dirty.current = true;
        setError(undefined);
      }}
      onOpenChange={(open) => {
        if (!open) close();
      }}
      drawerProps={{
        destroyOnHidden: true,
        rootClassName: styles.drawer,
        closable: !saving,
        keyboard: !saving,
        mask: { closable: !saving },
      }}
      submitter={
        canSave
          ? {
              searchConfig: {
                submitText: creating ? '创建机构' : '保存',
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
        if (!editor || !canSave || working.current) return false;
        working.current = true;
        setSaving(true);
        setError(undefined);
        try {
          const data = companyValues(values, fields);
          if (editor.kind === 'create') await createCompany(data);
          else if (context)
            await saveCompany(editor.company, context.company.modified, data);
          else return false;
          void message.success(creating ? '机构已创建。' : '机构资料已保存。');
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
        (options.can_create ? (
          <Alert
            className={styles.notice}
            type="info"
            showIcon
            title="创建机构时，ERPNext 将同步初始化关联资料。"
          />
        ) : (
          <Alert type="warning" showIcon title="当前账号没有新增机构的权限" />
        ))}
      {((options && canSave) || context) && (
        <OrganizationFields
          visible={visible}
          writable={fields}
          creating={creating}
          view={!canSave}
          company={company}
          values={context?.company}
          methods={
            options?.valuation_methods || context?.valuation_methods || []
          }
        />
      )}
    </DrawerForm>
  );
}
