import {
  FolderOpenOutlined,
  PlusOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import {
  type ActionType,
  ModalForm,
  type ProColumns,
  ProFormDigit,
  ProFormSwitch,
  ProFormText,
  ProTable,
} from '@ant-design/pro-components';
import { Alert, App, Badge, Button, Empty, Form, Input, Segmented } from 'antd';
import React, { useEffect, useRef, useState } from 'react';
import { DataSection, dataStyles } from '../DataWorkspace';
import styles from './Categories.module.css';
import { errorMessage, propertiesApi, propertiesMutation } from './service';

type Category = {
  name: string;
  modified: string;
  category_name?: string;
  sort_order?: number;
  disabled?: number;
  can_edit?: boolean;
};
type Result = {
  data: Category[];
  total: number;
  success: boolean;
  read_fields: string[];
  write_fields: string[];
  can_create: boolean;
};
export default function Categories({ onChanged }: { onChanged: () => void }) {
  const [rights, setRights] = useState<Result>();
  const [searchText, setSearchText] = useState('');
  const [keyword, setKeyword] = useState('');
  const [status, setStatus] = useState('all');
  const [editor, setEditor] = useState<{ row?: Category }>();
  const [error, setError] = useState<string>();
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm();
  const action = useRef<ActionType>(undefined);
  const working = useRef(false);
  const dirty = useRef(false);
  const { message, modal } = App.useApp();
  const fields = rights?.write_fields || [];
  useEffect(() => {
    const timer = window.setTimeout(() => setKeyword(searchText.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [searchText]);
  function open(row?: Category) {
    setError(undefined);
    dirty.current = false;
    form.resetFields();
    form.setFieldsValue({
      sort_order: 0,
      ...row,
      disabled: Boolean(row?.disabled),
    });
    setEditor({ row });
  }
  function close() {
    if (working.current) return;
    if (dirty.current)
      modal.confirm({
        title: '放弃尚未保存的分类修改？',
        okText: '放弃',
        cancelText: '继续编辑',
        onOk: () => setEditor(undefined),
      });
    else setEditor(undefined);
  }
  const columns: ProColumns<Category>[] = [
    {
      title: '分类名称',
      dataIndex: 'category_name',
      search: false,
      hideInTable: !rights?.read_fields.includes('category_name'),
      render: (_, row) => (
        <strong className={styles.name}>{row.category_name || row.name}</strong>
      ),
    },
    {
      title: '排序',
      dataIndex: 'sort_order',
      search: false,
      width: 80,
      hideInTable: !rights?.read_fields.includes('sort_order'),
    },
    {
      title: '状态',
      dataIndex: 'disabled',
      render: (_, row) => (
        <Badge
          status={row.disabled ? 'default' : 'success'}
          text={row.disabled ? '停用' : '启用'}
        />
      ),
      hideInTable: !rights?.read_fields.includes('disabled'),
      width: 70,
    },
    {
      title: '操作',
      valueType: 'option',
      width: 66,
      render: (_, row) =>
        row.can_edit ? (
          <Button type="link" onClick={() => open(row)}>
            编辑
          </Button>
        ) : null,
    },
  ];
  return (
    <>
      <div className={styles.toolbar}>
        {rights?.read_fields.includes('category_name') && (
          <Input
            className={styles.search}
            prefix={<SearchOutlined />}
            aria-label="搜索治疗分类"
            placeholder="搜索分类名称"
            value={searchText}
            allowClear
            maxLength={120}
            onChange={(event) => setSearchText(event.target.value)}
            onPressEnter={() => setKeyword(searchText.trim())}
          />
        )}
        {rights?.read_fields.includes('disabled') && (
          <Segmented
            aria-label="分类状态"
            value={status}
            onChange={setStatus}
            options={[
              { label: '全部', value: 'all' },
              { label: '启用', value: '0' },
              { label: '停用', value: '1' },
            ]}
          />
        )}
      </div>
      {error && !editor && (
        <Alert
          type="error"
          title={error}
          showIcon
          action={
            <Button size="small" onClick={() => action.current?.reload()}>
              重试
            </Button>
          }
        />
      )}
      <ProTable<Category>
        actionRef={action}
        rowKey="name"
        columns={columns}
        className={styles.table}
        search={false}
        size="middle"
        options={false}
        params={{
          keyword,
          disabled: status === 'all' ? undefined : Number(status),
        }}
        headerTitle={
          <span className={styles.header}>
            <FolderOpenOutlined />
            分类列表{rights && <small>{rights.total} 项</small>}
          </span>
        }
        pagination={{
          defaultPageSize: 10,
          showSizeChanger: true,
          hideOnSinglePage: true,
        }}
        locale={{
          emptyText: (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={
                keyword || status !== 'all' ? '没有匹配的分类' : '暂无治疗分类'
              }
            />
          ),
        }}
        request={async ({ current, pageSize, keyword, disabled }) => {
          const result = await propertiesApi<Result>('get_categories', {
            current,
            page_size: pageSize,
            keyword,
            disabled,
          });
          setError(undefined);
          setRights(result);
          return result;
        }}
        onRequestError={(reason) => setError(errorMessage(reason))}
        toolBarRender={() =>
          rights?.can_create
            ? [
                <Button
                  key="add"
                  type="primary"
                  icon={<PlusOutlined />}
                  aria-label="新增分类"
                  onClick={() => open()}
                >
                  新增分类
                </Button>,
              ]
            : []
        }
      />
      <ModalForm
        name="therapy-category"
        form={form}
        title={editor?.row ? '编辑治疗分类' : '新增治疗分类'}
        open={Boolean(editor)}
        modalProps={{
          destroyOnHidden: true,
          closable: !saving,
          keyboard: !saving,
          mask: { closable: !saving },
          onCancel: close,
        }}
        onOpenChange={(value) => {
          if (!value) close();
        }}
        onValuesChange={() => {
          dirty.current = true;
          setError(undefined);
        }}
        submitter={{
          searchConfig: { submitText: '保存分类', resetText: '取消' },
          render: (_, buttons) => [
            <Button key="cancel" disabled={saving} onClick={close}>
              取消
            </Button>,
            buttons[1],
          ],
        }}
        onFinish={async (values: Record<string, unknown>) => {
          if (working.current) return false;
          working.current = true;
          setSaving(true);
          try {
            await propertiesMutation('save_category', {
              name: editor?.row?.name,
              modified: editor?.row?.modified,
              values: Object.fromEntries(
                fields
                  .filter((key) => Object.hasOwn(values, key))
                  .map((key) => [
                    key,
                    typeof values[key] === 'boolean'
                      ? Number(values[key])
                      : values[key],
                  ]),
              ),
            });
            dirty.current = false;
            setEditor(undefined);
            action.current?.reload();
            onChanged();
            message.success('治疗分类已保存');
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
        {error && <Alert type="error" title={error} showIcon />}
        <DataSection title="分类设置" icon={<FolderOpenOutlined />}>
          {fields.includes('category_name') && (
            <ProFormText
              name="category_name"
              label="分类名称"
              rules={[{ required: true, whitespace: true }]}
              placeholder="输入治疗分类名称"
              fieldProps={{
                maxLength: 60,
                autoFocus: true,
                'aria-label': '分类名称',
              }}
            />
          )}
          <div className={dataStyles.fields}>
            {fields.includes('sort_order') && (
              <ProFormDigit
                name="sort_order"
                label="排序"
                tooltip="数值越小，排列越靠前。"
                min={0}
                max={100000}
                fieldProps={{ precision: 0 }}
              />
            )}
            {fields.includes('disabled') && (
              <ProFormSwitch
                name="disabled"
                label="停用"
                tooltip="停用后不能用于新的分类选择，已有治疗项目保留原关联。"
              />
            )}
          </div>
        </DataSection>
      </ModalForm>
    </>
  );
}
