import { PlusOutlined } from '@ant-design/icons';
import {
  type ActionType,
  DrawerForm,
  ModalForm,
  type ProColumns,
  ProFormDependency,
  ProFormSelect,
  ProFormText,
  ProFormTextArea,
  ProTable,
} from '@ant-design/pro-components';
import { Alert, App, Button, Form, Tabs, Tag } from 'antd';
import { useRef, useState } from 'react';
import { useRemote } from '../patient/shared';
import { api } from '../services/api';

type Choice = { value: string; label: string };
const kinds = { Meridian: '经络', Body: '体穴', Ear: '耳穴' };
type Kind = keyof typeof kinds;
type Values = {
  company: string;
  entry_kind: Kind;
  standard_code: string;
  entry_name: string;
  meridian?: string;
  location?: string;
  meridian_course?: string;
  related_zangfu?: string;
  clinical_effects?: string;
  pinyin?: string;
  aliases?: string;
  source_reference: string;
  source_version: string;
};
type Entry = Values & {
  name: string;
  modified: string;
  enabled: boolean | number;
  archived_at?: string;
  meridian_name?: string;
  meridian_code?: string;
  reviewed_by_name?: string;
  reviewed_at?: string;
  review_note?: string;
  archive_note?: string;
  can_edit?: boolean;
  can_delete?: boolean;
  can_review?: boolean;
};
const service = 'acupoint_dictionary_api';
const statuses = { enabled: '已启用', inactive: '未启用', archived: '已删除' };
const commands = { approve: '核验并启用', disable: '停用词条', archive: '删除词条' };
type Command = keyof typeof commands;
const required = [{ required: true, whitespace: true, message: '请填写此项' }];

function entryStatus(row: Entry) {
  return row.archived_at ? 'archived' : row.enabled ? 'enabled' : 'inactive';
}

export default function AcupointDictionary({ refresh }: { refresh: number }) {
  const [kind, setKind] = useState<Kind>('Meridian');
  const [editing, setEditing] = useState<Entry | null>();
  const [review, setReview] = useState<Command>();
  const [dirty, setDirty] = useState(false);
  const { message } = App.useApp();
  const actionRef = useRef<ActionType | null>(null);
  const [form] = Form.useForm<Values>();
  const options = useRemote(
    () => api<{ companies: Choice[]; can_create: boolean }>(`${service}.options`),
    [refresh],
  );
  const companies = options.data?.companies;
  const label = kinds[kind];
  const readOnly = !!editing && !editing.can_edit;
  const close = () => {
    setEditing(undefined);
    setDirty(false);
  };
  const open = async (name: string) => {
    try {
      setEditing(await api<Entry>(`${service}.detail`, { name }));
    } catch (error) {
      message.error((error as Error).message);
    }
  };
  const searchField = (title: string, dataIndex: string): ProColumns<Entry> => ({
    title,
    dataIndex,
    hideInTable: true,
    fieldProps: { maxLength: 100 },
  });
  const columns: ProColumns<Entry>[] = [
    searchField('关键词', 'search'),
    { title: '编码', dataIndex: 'standard_code' },
    { title: `${label}名称`, dataIndex: 'entry_name', search: false },
    {
      title: '机构',
      dataIndex: 'company',
      valueType: 'select',
      fieldProps: { options: companies, showSearch: true, 'aria-label': '机构筛选' },
    },
    ...(kind === 'Meridian'
      ? [
          { title: '所属脏腑', dataIndex: 'related_zangfu', search: false },
          { title: '循行描述', dataIndex: 'meridian_course', search: false, ellipsis: true },
        ]
      : [
          searchField('拼音', 'pinyin'),
          ...(kind === 'Body' ? [{ title: '所属经络', dataIndex: 'meridian_name', search: false }] : []),
          { title: kind === 'Ear' ? '对应耳区' : '穴位部位', dataIndex: 'location', ellipsis: true },
          { title: '主治功效', dataIndex: 'clinical_effects', ellipsis: true },
        ]),
    {
      title: '状态',
      dataIndex: 'status',
      valueType: 'select',
      valueEnum: statuses,
      fieldProps: { 'aria-label': '状态筛选' },
      render: (_, row) => <Tag color={row.enabled ? 'success' : 'default'}>{statuses[entryStatus(row)]}</Tag>,
    },
    {
      title: '操作',
      valueType: 'option',
      render: (_, row) => (
        <Button type="link" onClick={() => open(row.name)}>
          查看词条
        </Button>
      ),
    },
  ];
  return (
    <>
      {options.error && <Alert type="error" showIcon title={options.error} />}
      <Tabs
        activeKey={kind}
        onChange={(key) => setKind(key as Kind)}
        items={Object.entries(kinds).map(([key, title]) => ({ key, label: `${title}字典` }))}
      />
      <ProTable<Entry>
        key={kind}
        actionRef={actionRef}
        rowKey="name"
        columns={columns}
        params={{ refresh }}
        search={{ labelWidth: 'auto', defaultCollapsed: false }}
        request={async ({ current, pageSize, refresh: _, ...filters }) => {
          const result = await api<{ rows: Entry[]; total: number }>(`${service}.directory`, {
            ...filters,
            entry_kind: kind,
            page: current,
            page_size: pageSize,
          });
          return { data: result.rows, total: result.total, success: true };
        }}
        onRequestError={(error) => message.error(error.message)}
        pagination={{ defaultPageSize: 20, pageSizeOptions: [10, 20, 50], showSizeChanger: true }}
        toolBarRender={() =>
          options.data?.can_create
            ? [
                <Button key="new" type="primary" icon={<PlusOutlined />} onClick={() => setEditing(null)}>
                  新增{label}
                </Button>,
              ]
            : []
        }
      />
      {editing !== undefined && (
        <DrawerForm<Values>
          key={`entry-${editing?.name || 'new'}`}
          name="acupoint-editor"
          open
          title={editing ? `${editing.entry_name} · ${statuses[entryStatus(editing)]}` : `新增${label}`}
          width={640}
          form={form}
          drawerProps={{ destroyOnHidden: true }}
          clearOnDestroy
          initialValues={editing || {}}
          disabled={readOnly}
          onOpenChange={(open) => {
            if (!open) close();
          }}
          onValuesChange={(changed) => {
            setDirty(true);
            if ('company' in changed) form.setFieldValue('meridian', undefined);
          }}
          submitter={{
            searchConfig: { submitText: '保存词条' },
            render: (_, buttons) => [
              ...(readOnly ? [] : buttons),
              ...(editing?.can_review
                ? [
                    <Button
                      key="review"
                      disabled={dirty}
                      onClick={() => setReview(editing.enabled ? 'disable' : 'approve')}
                    >
                      {commands[editing.enabled ? 'disable' : 'approve']}
                    </Button>,
                  ]
                : []),
              ...(editing?.can_delete
                ? [
                    <Button key="archive" danger disabled={dirty} onClick={() => setReview('archive')}>
                      {commands.archive}
                    </Button>,
                  ]
                : []),
            ],
          }}
          onFinish={async (values) => {
            try {
              await api<Entry>(
                `${service}.save`,
                {
                  values: { ...values, entry_kind: kind },
                  name: editing?.name,
                  expected_modified: editing?.modified,
                },
                true,
              );
              message.success('词条已保存');
              actionRef.current?.reload();
              close();
              return true;
            } catch (error) {
              message.error((error as Error).message);
              return false;
            }
          }}
        >
          <ProFormSelect
            name="company"
            label="所属机构"
            options={companies}
            rules={[{ required: true, message: '请选择所属机构' }]}
            fieldProps={{ showSearch: true, disabled: !!editing, 'aria-label': '所属机构' }}
          />
          <ProFormText
            name="standard_code"
            label="标准或扩展编码"
            rules={required}
            fieldProps={{ maxLength: 40, disabled: !!editing }}
          />
          <ProFormText
            name="entry_name"
            label={`${label}名称`}
            rules={required}
            fieldProps={{ maxLength: 140 }}
          />
          {kind === 'Meridian' ? (
            <>
              <ProFormTextArea
                name="meridian_course"
                label="循行描述"
                rules={required}
                fieldProps={{ maxLength: 2000 }}
              />
              <ProFormText
                name="related_zangfu"
                label="所属脏腑"
                rules={required}
                fieldProps={{ maxLength: 140 }}
              />
            </>
          ) : (
            <>
              {kind === 'Body' && (
                <ProFormDependency name={['company']}>
                  {({ company }) => (
                    <ProFormSelect
                      name="meridian"
                      label="所属经络"
                      placeholder="按经络名称或编码搜索，经外奇穴可留空"
                      params={{ company, current: editing?.meridian }}
                      request={async ({ company: selected, keyWords }) => {
                        if (!selected) return [];
                        const choices = await api<Choice[]>(`${service}.meridians`, {
                          company: selected,
                          search: keyWords,
                        });
                        if (
                          !keyWords &&
                          editing?.meridian &&
                          !choices.some((choice) => choice.value === editing.meridian)
                        )
                          choices.unshift({
                            value: editing.meridian,
                            label: `${editing.meridian_name} · ${editing.meridian_code}`,
                          });
                        return choices;
                      }}
                      debounceTime={300}
                      fieldProps={{ showSearch: { filterOption: false }, 'aria-label': '所属经络' }}
                    />
                  )}
                </ProFormDependency>
              )}
              <ProFormTextArea
                name="location"
                label={kind === 'Ear' ? '对应耳区' : '穴位部位'}
                rules={required}
                fieldProps={{ maxLength: 1000 }}
              />
              <ProFormTextArea
                name="clinical_effects"
                label="主治功效"
                rules={required}
                fieldProps={{ maxLength: 2000 }}
              />
            </>
          )}
          <ProFormText name="pinyin" label="拼音" fieldProps={{ maxLength: 140 }} />
          <ProFormText name="aliases" label="别名" fieldProps={{ maxLength: 500 }} />
          <ProFormTextArea
            name="source_reference"
            label="来源及授权依据"
            rules={required}
            fieldProps={{ maxLength: 1000 }}
          />
          <ProFormText
            name="source_version"
            label="来源版本"
            rules={required}
            fieldProps={{ maxLength: 140 }}
          />
          {editing?.review_note && (
            <Alert
              type="info"
              showIcon
              title="最近核验记录"
              description={[editing.reviewed_by_name, editing.reviewed_at, editing.review_note]
                .filter(Boolean)
                .join(' · ')}
            />
          )}
          {editing?.archive_note && (
            <Alert
              type="info"
              showIcon
              title="删除记录"
              description={`${editing.archived_at} · ${editing.archive_note}`}
            />
          )}
        </DrawerForm>
      )}
      {editing && review && (
        <ModalForm<{ note: string }>
          name="acupoint-transition"
          open
          title={commands[review]}
          modalProps={{ destroyOnHidden: true }}
          onOpenChange={(open) => {
            if (!open) setReview(undefined);
          }}
          submitter={{ searchConfig: { submitText: '确认' } }}
          onFinish={async ({ note }) => {
            try {
              await api<Entry>(
                `${service}.transition`,
                {
                  name: editing.name,
                  expected_modified: editing.modified,
                  action: review,
                  note,
                },
                true,
              );
              message.success('词条状态已更新');
              setReview(undefined);
              close();
              actionRef.current?.reload();
              return true;
            } catch (error) {
              message.error((error as Error).message);
              return false;
            }
          }}
        >
          <ProFormTextArea
            name="note"
            label={review === 'archive' ? '删除原因' : '核验或停用依据'}
            rules={required}
            fieldProps={{ maxLength: 2000 }}
          />
        </ModalForm>
      )}
    </>
  );
}
