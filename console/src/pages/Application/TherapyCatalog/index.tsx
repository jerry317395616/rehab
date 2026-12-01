import {
  AppstoreOutlined,
  ClockCircleOutlined,
  ControlOutlined,
  MedicineBoxOutlined,
  TeamOutlined,
} from '@ant-design/icons';
import {
  type ActionType,
  DrawerForm,
  ProFormDigit,
  ProFormSelect,
  ProFormSwitch,
  ProFormText,
  ProFormTextArea,
} from '@ant-design/pro-components';
import {
  Alert,
  App,
  Button,
  Col,
  Drawer,
  Form,
  Popconfirm,
  Result,
  Skeleton,
  Tabs,
} from 'antd';
import React, { useEffect, useRef, useState } from 'react';
import Categories from './Categories';
import DefinitionFields from './DefinitionFields';
import ReferencePrices from './ReferencePrices';
import Relations, { type RelationsHandle } from './Relations';
import {
  api,
  type Context,
  careSettings,
  definitionFlags,
  errorMessage,
  links,
  mutate,
  type RelationField,
  type Rights,
  relationFields,
} from './service';
import TherapyDirectory from './TherapyDirectory';
import styles from './TherapyEditor.module.css';
import TherapyEditorSection from './TherapyEditorSection';
import TherapyOrderLinks from './TherapyOrderLinks';

const tabFields = {
  basic: [
    'rehab_treatment_code',
    'rehab_display_label',
    'rehab_short_name',
    'rehab_search_code',
    'rehab_category_ref',
    'rehab_project_kind',
    'rehab_assessment_template',
    'default_duration',
    'rehab_duration_min',
    'rehab_duration_max',
    'rehab_catalog_disabled',
    'description',
    ...careSettings.map(({ field }) => field),
  ],
  orders: ['rehab_order_items'],
  definition: [
    'rehab_execution_mode',
    'rehab_booking_mode',
    'rehab_booking_limit',
    'rehab_booking_required',
    'rehab_gap_minutes',
    ...definitionFlags.map(([name]) => name),
  ],
  resources: [
    'rehab_requires_therapist',
    'rehab_requires_equipment',
    'rehab_therapist_count',
    'rehab_equipment_mode',
    'rehab_equipment_count',
    'rehab_room_buffer',
    'rehab_equipment_buffer',
    'rehab_departments',
    'rehab_equipment_types',
  ],
} satisfies Record<string, string[]>;

export default function TherapyCatalog() {
  const action = useRef<ActionType>(undefined);
  const [rights, setRights] = useState<Rights>();
  const [failed, setFailed] = useState(false);
  const [editor, setEditor] = useState<{ name?: string; readOnly?: boolean }>();
  const [context, setContext] = useState<Context>();
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string>();
  const [attempt, setAttempt] = useState(0);
  const [tab, setTab] = useState('basic');
  const [orderCount, setOrderCount] = useState<number>();
  const [form] = Form.useForm();
  const draftName = Form.useWatch('rehab_display_label', form);
  const kind = Form.useWatch('rehab_project_kind', form);
  const needsTherapist = Form.useWatch('rehab_requires_therapist', form);
  const needsEquipment = Form.useWatch('rehab_requires_equipment', form);
  const [categoriesOpen, setCategoriesOpen] = useState(false);
  const [categoryVersion, setCategoryVersion] = useState(0);
  const dirty = useRef(new Set<string>());
  const relationRefs = useRef<
    Partial<Record<RelationField, RelationsHandle | null>>
  >({});
  const working = useRef(false);
  const { message, modal } = App.useApp();
  useEffect(() => {
    let active = true;
    api<Rights>('get_options')
      .then((value) => {
        if (active) {
          setRights(value);
          setFailed(false);
        }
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
  }, [attempt]);
  useEffect(() => {
    let active = true;
    dirty.current.clear();
    relationRefs.current = {};
    setContext(undefined);
    setError(undefined);
    setTab('basic');
    setOrderCount(undefined);
    form.resetFields();
    if (!editor) return;
    if (!editor.name) {
      setLoading(false);
      form.setFieldsValue({
        default_duration: 30,
        rehab_requires_therapist: true,
        rehab_requires_equipment: false,
        rehab_gap_minutes: 0,
        rehab_therapist_count: 1,
        rehab_booking_required: true,
        rehab_equipment_count: 1,
        rehab_equipment_mode: 'Any',
        rehab_room_buffer: 0,
        rehab_equipment_buffer: 0,
        rehab_catalog_disabled: false,
        rehab_project_kind: 'Treatment',
        rehab_execution_mode: 'Serial',
        rehab_booking_mode: 'Personnel',
        rehab_booking_limit: 1,
        ...Object.fromEntries(definitionFlags.map(([name]) => [name, false])),
        ...Object.fromEntries(
          careSettings.map((setting) => [setting.field, true]),
        ),
      });
      return;
    }
    setLoading(true);
    api<Context>('get_treatment', { name: editor.name })
      .then((value) => {
        if (!active) return;
        setContext(value);
        form.setFieldsValue({
          ...value.item,
          rehab_duration_min: value.item.rehab_duration_min || null,
          rehab_duration_max: value.item.rehab_duration_max || null,
          rehab_requires_therapist: Boolean(
            value.item.rehab_requires_therapist,
          ),
          rehab_requires_equipment: Boolean(
            value.item.rehab_requires_equipment,
          ),
          rehab_catalog_disabled: Boolean(value.item.rehab_catalog_disabled),
          rehab_booking_required: Boolean(value.item.rehab_booking_required),
          ...Object.fromEntries(
            definitionFlags.map(([name]) => [name, Boolean(value.item[name])]),
          ),
          ...Object.fromEntries(
            careSettings.map((setting) => [
              setting.field,
              Boolean(value.item[setting.field]),
            ]),
          ),
        });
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
  }, [editor, form]);
  const creating = Boolean(editor && !editor.name);
  const currentRights = creating ? rights : context;
  const canSave = Boolean(
    creating ? rights?.can_create : context?.can_edit && !editor?.readOnly,
  );
  const writable = currentRights?.write_fields || [];
  const visible = new Set(
    creating ? writable : currentRights?.read_fields || [],
  );
  const allowed = (field: string) => canSave && writable.includes(field);
  function close() {
    if (working.current) return;
    if (canSave && dirty.current.size)
      modal.confirm({
        title: '放弃尚未保存的治疗项目资料？',
        okText: '放弃',
        cancelText: '继续编辑',
        onOk: () => setEditor(undefined),
      });
    else setEditor(undefined);
  }
  const field = (name: string, element: React.ReactNode) =>
    visible.has(name) ? element : null;
  const basicField = (
    name: string,
    element: React.ReactNode,
    fullWidth = false,
  ) =>
    field(
      name,
      <Col key={name} xs={24} sm={fullWidth ? 24 : 12}>
        {element}
      </Col>,
    );
  const orderField = 'rehab_order_items';
  const canReadOrderLinks =
    visible.has(orderField) &&
    currentRights?.read_fields.includes(orderField) &&
    currentRights.child_read_fields[orderField]?.includes('order_item');
  const canEditOrderLinks = Boolean(
    canReadOrderLinks &&
      allowed(orderField) &&
      currentRights?.can_select_orders &&
      currentRights.child_write_fields[orderField]?.includes('order_item') &&
      !context?.hidden_links,
  );
  const visibleOrderCount =
    orderCount ?? context?.item.rehab_order_items?.length ?? 0;
  const availableTabs = Object.entries(tabFields)
    .filter(([key, fields]) =>
      key === 'orders'
        ? canReadOrderLinks
        : fields.some((name) => visible.has(name)),
    )
    .map(([key]) => key);
  const resourceRelations = (
    name: Exclude<RelationField, 'rehab_order_items'>,
  ) =>
    visible.has(name) ? (
      <Relations
        key={`${editor?.name || 'new'}:${name}`}
        field={name}
        initial={context?.item[name] || []}
        readFields={currentRights?.child_read_fields[name] || []}
        canSelectCompanies={currentRights?.can_select_companies}
        editable={
          allowed(name) &&
          (name !== 'rehab_departments' ||
            Boolean(currentRights?.can_select_departments)) &&
          (name !== 'rehab_equipment_types' ||
            Boolean(currentRights?.can_select_equipment_types)) &&
          !context?.hidden_links &&
          (name === 'rehab_departments'
            ? ['company', 'department', 'is_default']
            : ['equipment_type', 'quantity']
          ).every((key) =>
            currentRights?.child_write_fields[name]?.includes(key),
          )
        }
        ref={(value) => {
          relationRefs.current[name] = value;
        }}
        onDirty={() => dirty.current.add(name)}
      />
    ) : null;
  if (failed)
    return (
      <Result
        status="warning"
        title={error || '无法读取治疗项目管理'}
        extra={
          <Button
            onClick={() => {
              setFailed(false);
              setAttempt((value) => value + 1);
            }}
          >
            重新加载
          </Button>
        }
      />
    );
  if (!rights) return <Skeleton active paragraph={{ rows: 5 }} />;
  return (
    <>
      <TherapyDirectory
        rights={rights}
        actionRef={action}
        onOpen={(name, readOnly) => setEditor({ name, readOnly })}
        onCreate={() => setEditor({})}
        onCategories={() => setCategoriesOpen(true)}
        categoryVersion={categoryVersion}
      />
      <DrawerForm
        title={
          <div className={styles.title}>
            <span aria-hidden className={styles.titleMark}>
              <MedicineBoxOutlined />
            </span>
            <div>
              {creating
                ? '新增治疗项目'
                : canSave
                  ? '编辑治疗项目'
                  : '治疗项目详情'}
              {creating && tab !== 'basic' && draftName && (
                <small>{draftName}</small>
              )}
              {context && (
                <small>
                  {[
                    visible.has('rehab_display_label') &&
                      context.item.rehab_display_label,
                    visible.has('rehab_treatment_code') &&
                      context.item.rehab_treatment_code,
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </small>
              )}
            </div>
          </div>
        }
        name="therapy-catalog"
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
        onValuesChange={(changes) => {
          for (const key of Object.keys(changes)) dirty.current.add(key);
          setError(undefined);
        }}
        submitter={
          canSave
            ? {
                searchConfig: { submitText: '保存治疗项目', resetText: '取消' },
                render: (_, buttons) => [
                  <Button key="close" disabled={saving} onClick={close}>
                    取消
                  </Button>,
                  buttons[1],
                ],
              }
            : { render: () => <Button onClick={close}>关闭</Button> }
        }
        onFinishFailed={({ errorFields }) => {
          const first = errorFields[0]?.name;
          if (!first) return;
          const target = Object.entries(tabFields).find(([, fields]) =>
            fields.includes(String(first[0])),
          );
          if (target) setTab(target[0]);
          requestAnimationFrame(() =>
            form.scrollToField(first, { block: 'center', focus: true }),
          );
        }}
        onFinish={async (values: Record<string, unknown>) => {
          if (!canSave || working.current) return false;
          working.current = true;
          setSaving(true);
          setError(undefined);
          try {
            const selected = Object.fromEntries(
              writable
                .filter(
                  (key) =>
                    !relationFields.includes(key as RelationField) &&
                    Object.hasOwn(values, key) &&
                    (creating || dirty.current.has(key)),
                )
                .map((key) => [
                  key,
                  typeof values[key] === 'boolean'
                    ? Number(values[key])
                    : (values[key] ?? ''),
                ]),
            );
            for (const name of relationFields)
              if (allowed(name) && dirty.current.has(name)) {
                const rows = await relationRefs.current[name]
                  ?.values()
                  .catch(() => undefined);
                if (!rows) {
                  setTab(name === 'rehab_order_items' ? 'orders' : 'resources');
                  const section = {
                    rehab_order_items: '医嘱项目',
                    rehab_departments: '执行科室',
                    rehab_equipment_types: '设备类型',
                  }[name];
                  setError(`请核对${section}明细，补齐必填项后再保存。`);
                  return false;
                }
                selected[name] = rows.map(({ _key, ...row }) => row);
              }
            if (
              selected.rehab_project_kind === 'Treatment' &&
              allowed('rehab_assessment_template')
            )
              selected.rehab_assessment_template = '';
            await mutate('save_treatment', {
              name: context?.item.name,
              modified: context?.item.modified,
              values: selected,
            });
            dirty.current.clear();
            setEditor(undefined);
            action.current?.reload();
            message.success('治疗项目已保存');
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
        {error && (
          <Alert
            className={styles.notice}
            type="error"
            title={error}
            showIcon
            action={
              !creating && !context && editor?.name ? (
                <Button size="small" onClick={() => setEditor({ ...editor })}>
                  重新加载
                </Button>
              ) : undefined
            }
          />
        )}
        {context?.native_disabled && (
          <Alert
            className={styles.notice}
            type="warning"
            title="原生治疗项目已停用，恢复需通过原有管理流程核对。"
            showIcon
          />
        )}
        {context?.hidden_links && (
          <Alert
            className={styles.notice}
            type="info"
            title="部分关联资料超出当前账号的读取范围，关联清单仅供查看。"
            showIcon
          />
        )}
        {context?.item.assessment_setup_required && (
          <Alert
            className={styles.notice}
            type="warning"
            title="此历史评估项目尚未选择评估模板，请补齐配置。"
            showIcon
          />
        )}
        {(creating || context) && (
          <Tabs
            className={styles.tabs}
            activeKey={availableTabs.includes(tab) ? tab : availableTabs[0]}
            onChange={setTab}
            items={[
              {
                key: 'basic',
                label: '基本信息',
                forceRender: true,
                children: (
                  <div className={styles.stack}>
                    <TherapyEditorSection
                      title="项目资料"
                      icon={<AppstoreOutlined />}
                    >
                      {basicField(
                        'rehab_treatment_code',
                        <ProFormText
                          name="rehab_treatment_code"
                          label="治疗项目编码"
                          fieldProps={{
                            'aria-label': '治疗项目编码',
                            maxLength: 40,
                          }}
                          disabled={
                            !creating || !allowed('rehab_treatment_code')
                          }
                          rules={[
                            { required: true },
                            {
                              pattern: /^[A-Za-z0-9][A-Za-z0-9_-]{1,39}$/,
                              message:
                                '请输入 2 至 40 位字母、数字、下划线或连字符',
                            },
                          ]}
                        />,
                      )}
                      {basicField(
                        'rehab_display_label',
                        <ProFormText
                          name="rehab_display_label"
                          label="治疗项目名称"
                          disabled={!allowed('rehab_display_label')}
                          rules={[{ required: true, whitespace: true }]}
                          fieldProps={{
                            maxLength: 100,
                            'aria-label': '治疗项目名称',
                          }}
                        />,
                      )}
                      {basicField(
                        'rehab_short_name',
                        <ProFormText
                          name="rehab_short_name"
                          label="项目简称"
                          disabled={!allowed('rehab_short_name')}
                          fieldProps={{ maxLength: 60 }}
                        />,
                      )}
                      {basicField(
                        'rehab_search_code',
                        <ProFormText
                          name="rehab_search_code"
                          label="拼音码"
                          disabled={!allowed('rehab_search_code')}
                          tooltip="留空时按项目名称自动生成，可手工校正多音字。"
                          fieldProps={{ maxLength: 60 }}
                        />,
                      )}
                      {basicField(
                        'rehab_category_ref',
                        <ProFormSelect
                          key={`category-${categoryVersion}`}
                          name="rehab_category_ref"
                          label="治疗分类"
                          disabled={
                            !allowed('rehab_category_ref') ||
                            !currentRights?.can_select_categories
                          }
                          request={async ({ keyWords }) => {
                            const options = currentRights?.can_select_categories
                              ? await links(
                                  'rehab_category_ref',
                                  keyWords || '',
                                )
                              : [];
                            const selected = context?.item.rehab_category_ref;
                            return selected &&
                              !options.some(
                                (option) => option.value === selected,
                              )
                              ? [
                                  {
                                    value: selected,
                                    label:
                                      context?.item.category_label ||
                                      context?.item.rehab_category ||
                                      selected,
                                    disabled: true,
                                  },
                                  ...options,
                                ]
                              : options;
                          }}
                          fieldProps={{ showSearch: true, filterOption: false }}
                        />,
                      )}
                      {basicField(
                        'rehab_project_kind',
                        <ProFormSelect
                          name="rehab_project_kind"
                          label="项目性质"
                          disabled={!allowed('rehab_project_kind')}
                          options={[
                            { value: 'Treatment', label: '治疗' },
                            {
                              value: 'Assessment',
                              label: '评估',
                              disabled:
                                !currentRights?.can_select_assessment_templates,
                            },
                          ]}
                          rules={[{ required: true }]}
                          fieldProps={{
                            onChange: (value) => {
                              if (
                                value === 'Treatment' &&
                                allowed('rehab_assessment_template')
                              ) {
                                form.setFieldValue(
                                  'rehab_assessment_template',
                                  undefined,
                                );
                                dirty.current.add('rehab_assessment_template');
                              }
                            },
                          }}
                        />,
                      )}
                      {kind === 'Assessment' &&
                        basicField(
                          'rehab_assessment_template',
                          <ProFormSelect
                            name="rehab_assessment_template"
                            label="评估模板"
                            disabled={
                              !allowed('rehab_assessment_template') ||
                              !currentRights?.can_select_assessment_templates
                            }
                            request={({ keyWords }) =>
                              currentRights?.can_select_assessment_templates
                                ? links(
                                    'rehab_assessment_template',
                                    keyWords || '',
                                  )
                                : Promise.resolve([])
                            }
                            fieldProps={{
                              showSearch: true,
                              filterOption: false,
                            }}
                            rules={
                              allowed('rehab_assessment_template') &&
                              currentRights?.can_select_assessment_templates
                                ? [
                                    {
                                      required: true,
                                      message: '请选择评估模板',
                                    },
                                  ]
                                : []
                            }
                          />,
                          true,
                        )}
                      {basicField(
                        'description',
                        <ProFormTextArea
                          name="description"
                          label="项目说明"
                          disabled={!allowed('description')}
                          fieldProps={{ maxLength: 2000 }}
                        />,
                        true,
                      )}
                    </TherapyEditorSection>
                    <TherapyEditorSection
                      title="时长与适用场景"
                      icon={<ClockCircleOutlined />}
                    >
                      {basicField(
                        'default_duration',
                        <ProFormDigit
                          name="default_duration"
                          label="默认预约时长（分钟）"
                          disabled={!allowed('default_duration')}
                          min={1}
                          max={1440}
                          fieldProps={{ precision: 0 }}
                          dependencies={[
                            'rehab_duration_min',
                            'rehab_duration_max',
                          ]}
                          rules={[
                            { required: true, message: '请填写默认预约时长' },
                            () => ({
                              validator: async (
                                _: unknown,
                                duration: number | null,
                              ) => {
                                if (
                                  !visible.has('rehab_duration_min') ||
                                  !visible.has('rehab_duration_max')
                                )
                                  return;
                                if (
                                  !creating &&
                                  ![
                                    'default_duration',
                                    'rehab_duration_min',
                                    'rehab_duration_max',
                                  ].some((key) => dirty.current.has(key))
                                )
                                  return;
                                const min =
                                  form.getFieldValue('rehab_duration_min');
                                const max =
                                  form.getFieldValue('rehab_duration_max');
                                if (!min && !max) return;
                                if (!min || !max)
                                  throw new Error(
                                    '使用可变时长时，请同时填写单次最短和最长时长',
                                  );
                                if (min > max)
                                  throw new Error(
                                    '单次最长时长须大于或等于最短时长',
                                  );
                                if (
                                  duration != null &&
                                  (duration < min || duration > max)
                                )
                                  throw new Error(
                                    '默认预约时长须在单次最短和最长时长之间',
                                  );
                              },
                            }),
                          ]}
                        />,
                      )}
                      {(
                        [
                          ['rehab_duration_min', '单次最短时长（分钟）'],
                          ['rehab_duration_max', '单次最长时长（分钟）'],
                        ] as const
                      ).map(([name, label]) =>
                        basicField(
                          name,
                          <ProFormDigit
                            name={name}
                            label={label}
                            placeholder="两项留空时使用固定时长"
                            disabled={!allowed(name)}
                            min={1}
                            max={720}
                            fieldProps={{ precision: 0 }}
                          />,
                        ),
                      )}
                      {basicField(
                        'rehab_catalog_disabled',
                        <ProFormSwitch
                          name="rehab_catalog_disabled"
                          label="停用"
                          disabled={!allowed('rehab_catalog_disabled')}
                          tooltip="停用后不能用于新医嘱和新排程，已有记录保留。"
                        />,
                      )}
                      {careSettings.map((setting) =>
                        basicField(
                          setting.field,
                          <div className={styles.switchRow}>
                            <ProFormSwitch
                              name={setting.field}
                              label={`适用${setting.label}`}
                              disabled={!allowed(setting.field)}
                            />
                          </div>,
                        ),
                      )}
                    </TherapyEditorSection>
                  </div>
                ),
              },
              {
                key: 'orders',
                label: (
                  <span className={styles.tabLabel}>
                    关联医嘱项目
                    {visibleOrderCount > 0 && !context?.hidden_links && (
                      <span aria-hidden className={styles.tabCount}>
                        {visibleOrderCount}
                      </span>
                    )}
                  </span>
                ),
                children: (
                  <div
                    className={styles.stack}
                    inert={saving}
                    aria-busy={saving}
                  >
                    {canSave &&
                      !canEditOrderLinks &&
                      !context?.hidden_links && (
                        <Alert
                          type="info"
                          showIcon
                          title="当前账号可以查看关联医嘱项目，修改关联需要相应权限。"
                        />
                      )}
                    <TherapyOrderLinks
                      key={editor?.name || 'new'}
                      initial={context?.item.rehab_order_items || []}
                      editable={canEditOrderLinks}
                      onCountChange={setOrderCount}
                      ref={(handle) => {
                        relationRefs.current[orderField] = handle;
                      }}
                      onDirty={() => dirty.current.add(orderField)}
                    />
                    {context && currentRights?.can_read_reference_prices && (
                      <ReferencePrices
                        key={context.item.modified}
                        name={context.item.name}
                      />
                    )}
                  </div>
                ),
              },
              {
                key: 'definition',
                label: '执行与预约属性',
                forceRender: true,
                children: (
                  <DefinitionFields visible={visible} allowed={allowed} />
                ),
              },
              {
                key: 'resources',
                label: '资源配置',
                forceRender: true,
                children: (
                  <div className={styles.stack}>
                    <TherapyEditorSection
                      title="人员与设备要求"
                      icon={<TeamOutlined />}
                    >
                      {basicField(
                        'rehab_requires_therapist',
                        <ProFormSwitch
                          name="rehab_requires_therapist"
                          label="需要治疗师"
                          disabled={!allowed('rehab_requires_therapist')}
                        />,
                      )}
                      {basicField(
                        'rehab_requires_equipment',
                        <ProFormSwitch
                          name="rehab_requires_equipment"
                          label="需要设备"
                          disabled={!allowed('rehab_requires_equipment')}
                        />,
                      )}
                      {needsTherapist &&
                        basicField(
                          'rehab_therapist_count',
                          <ProFormDigit
                            name="rehab_therapist_count"
                            label="治疗师数量（含主治疗师）"
                            min={1}
                            max={50}
                            fieldProps={{ precision: 0 }}
                            disabled={!allowed('rehab_therapist_count')}
                            rules={[{ required: true }]}
                          />,
                        )}
                      {needsEquipment &&
                        basicField(
                          'rehab_equipment_mode',
                          <ProFormSelect
                            name="rehab_equipment_mode"
                            label="设备组合"
                            options={[
                              {
                                value: 'Any',
                                label: '任选一种类型，满足该类型台数',
                              },
                              {
                                value: 'All',
                                label: '同时使用全部类型，分别满足台数',
                              },
                            ]}
                            disabled={!allowed('rehab_equipment_mode')}
                            rules={[{ required: true }]}
                          />,
                        )}
                      {needsEquipment &&
                        basicField(
                          'rehab_equipment_count',
                          <ProFormDigit
                            name="rehab_equipment_count"
                            label="未限定设备类型时所需台数"
                            min={1}
                            max={10}
                            fieldProps={{ precision: 0 }}
                            disabled={!allowed('rehab_equipment_count')}
                          />,
                        )}
                    </TherapyEditorSection>
                    <TherapyEditorSection
                      title="资源准备时间"
                      icon={<ControlOutlined />}
                    >
                      {basicField(
                        'rehab_room_buffer',
                        <ProFormDigit
                          name="rehab_room_buffer"
                          label="场地结束后准备时间（分钟）"
                          min={0}
                          max={240}
                          fieldProps={{ precision: 0 }}
                          disabled={!allowed('rehab_room_buffer')}
                        />,
                      )}
                      {needsEquipment &&
                        basicField(
                          'rehab_equipment_buffer',
                          <ProFormDigit
                            name="rehab_equipment_buffer"
                            label="设备结束后准备时间（分钟）"
                            min={0}
                            max={240}
                            fieldProps={{ precision: 0 }}
                            disabled={!allowed('rehab_equipment_buffer')}
                          />,
                        )}
                    </TherapyEditorSection>
                    {resourceRelations('rehab_departments')}
                    {resourceRelations('rehab_equipment_types')}
                  </div>
                ),
              },
            ].filter((item) => availableTabs.includes(item.key))}
          />
        )}
        {!creating && context?.can_delete && !editor?.readOnly && (
          <Popconfirm
            title="删除此治疗项目？"
            description="已有收费绑定或业务引用的项目需要使用停用。"
            onConfirm={async () => {
              if (working.current) return;
              working.current = true;
              setSaving(true);
              try {
                await mutate('delete_treatment', {
                  name: context.item.name,
                  modified: context.item.modified,
                });
                dirty.current.clear();
                setEditor(undefined);
                action.current?.reload();
                message.success('治疗项目已删除');
              } catch (reason) {
                setError(errorMessage(reason));
              } finally {
                working.current = false;
                setSaving(false);
              }
            }}
          >
            <Button
              type="text"
              className={styles.deleteAction}
              danger
              disabled={saving}
            >
              删除治疗项目
            </Button>
          </Popconfirm>
        )}
      </DrawerForm>
      <Drawer
        title="治疗分类管理"
        open={categoriesOpen}
        onClose={() => setCategoriesOpen(false)}
        size="min(760px, 100vw)"
        destroyOnHidden
      >
        <Categories
          onChanged={() => {
            setCategoryVersion((value) => value + 1);
            action.current?.reload();
          }}
        />
      </Drawer>
    </>
  );
}
