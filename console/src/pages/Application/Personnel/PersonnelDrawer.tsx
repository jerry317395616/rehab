import {
  ApartmentOutlined,
  IdcardOutlined,
  LinkOutlined,
  SafetyCertificateOutlined,
  SolutionOutlined,
  UserAddOutlined,
} from '@ant-design/icons';
import {
  DrawerForm,
  ProFormDatePicker,
  ProFormSelect,
  ProFormText,
} from '@ant-design/pro-components';
import {
  Alert,
  App,
  Button,
  Checkbox,
  Form,
  Radio,
  Select,
  Switch,
  Tag,
  Typography,
} from 'antd';
import { useEffect, useId, useRef, useState } from 'react';
import { errorMessage } from '../ChargeCatalog/feedback';
import { choices } from '../EmployeeList/service';
import FormSectionNav from '../FormSectionNav';
import { options as clinicalOptions } from '../MedicalStaff/service';
import { creationError } from '../UserList/creationErrors';
import type { CreationOptions } from '../UserList/service';
import styles from './PersonnelDrawer.module.css';
import { ScenarioChoices, Section } from './PersonnelLayout';
import {
  availablePlans,
  compatible,
  identityFields,
  initialPlan,
  type Kind,
  kinds,
  operations,
  payload,
  type Values,
  type View,
} from './personnelForm';
import {
  getMappedDepartments,
  getPersonnelCreationOptions,
  listPeople,
  type PersonnelResult,
  type PersonnelRights,
  type PersonnelRow,
  savePersonnel,
} from './service';

type Props = {
  open: boolean;
  person?: PersonnelRow;
  rights: PersonnelRights;
  initialView: View;
  onClose: () => void;
  onSaved: (result: PersonnelResult) => void;
};
type Choice = { value: string; label: string };
const required = [{ required: true, message: '请填写此项' }];
const identityNames = { user: '账号', employee: '员工', practitioner: '医务' };
const recommended: Partial<Record<Kind, string>> = {
  Doctor: 'Rehab Physician',
  Therapist: 'Rehab Therapist',
};

function identityLabel(person: PersonnelRow) {
  const ids = identityFields
    .filter((k) => person[k])
    .map((k) => `${identityNames[k]} ${person[k]}`);
  return [person.display_name, person.company, person.username, ...ids]
    .filter(Boolean)
    .join(' · ');
}

export default function PersonnelDrawer(props: Props) {
  return props.open ? (
    <Editor key={props.person?.key || 'new'} {...props} />
  ) : null;
}

function Editor({ person, rights, initialView, onSaved, onClose }: Props) {
  const [form] = Form.useForm<Values>();
  const { message, modal } = App.useApp();
  const lookupId = useId();
  const accountSwitchId = useId();
  const lookupRef = useRef<HTMLDivElement>(null);
  const [lookupOpen, setLookupOpen] = useState(false);
  const [duplicateField, setDuplicateField] = useState<
    'user' | 'employee_number'
  >();
  const [picked, setPicked] = useState<PersonnelRow[]>([]);
  const [candidates, setCandidates] = useState<PersonnelRow[]>([]);
  const [search, setSearch] = useState('');
  const [duplicate, setDuplicate] = useState<PersonnelRow[]>([]);
  const [lookupError, setLookupError] = useState<string>();
  const [searching, setSearching] = useState(false);
  const sequence = useRef(0);
  const [roles, setRoles] = useState<CreationOptions>();
  const [rolesError, setRolesError] = useState<string>();
  const [attempt, setAttempt] = useState(0);
  const [mapped, setMapped] = useState<Choice[]>([]);
  const [mappingError, setMappingError] = useState<string>();
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState<string>();
  const [saving, setSaving] = useState(false);
  const busy = useRef(false);
  const requestId = useRef<string | undefined>(undefined);
  const dirty = useRef(false);
  const records = person ? [person, ...picked] : picked;
  const existing = Object.fromEntries(
    identityFields.map((k) => [k, records.find((r) => r[k])?.[k]]),
  );
  const knownCompany = records.find((r) => r.company)?.company;
  const knownDepartment = records.find(
    (r) => r.employee && r.department,
  )?.department;
  const initial = initialPlan(initialView, rights, person || {});
  const chosen = Form.useWatch('mode', form) || initial;
  const choicesOfPlan = availablePlans(rights, existing);
  const mode = choicesOfPlan.includes(chosen) ? chosen : choicesOfPlan[0];
  const wantAccount = Boolean(Form.useWatch('open_account', form));
  const staffSelfService = !!Form.useWatch('link_employee_account', form);
  const company = Form.useWatch('company', form) || knownCompany;
  const org = Form.useWatch('department', form) || knownDepartment;
  const selectedKind: Kind | undefined = Form.useWatch('kind', form);
  const knownKind = records.find((r) => r.practitioner && r.kind)?.kind;
  const kind =
    knownKind && Object.hasOwn(kinds, knownKind)
      ? (knownKind as Kind)
      : selectedKind;
  const credential = Form.useWatch('credential_mode', form) || 'password';
  const selectedRoles: string[] = Form.useWatch('roles', form) || [];
  const { createAccount, createEmployee, createPractitioner } = operations(
    mode,
    wantAccount && rights.can_create_user,
    existing,
  );
  const canGrantDesk =
    roles?.can_assign_roles && roles.roles.some((r) => r.desk_access);
  const wantsDesk = !!(
    existing.employee ||
    existing.practitioner ||
    createEmployee ||
    createPractitioner
  );
  const hasDesk = !!roles?.roles.some(
    (r) => r.desk_access && selectedRoles.includes(r.name),
  );
  const needDesk = createAccount && wantsDesk && !hasDesk;
  const hasThreeFiles = !!(
    (createAccount || existing.user) &&
    (createEmployee || existing.employee) &&
    (createPractitioner || existing.practitioner)
  );
  const bindsHrAccount =
    (createEmployee || existing.employee) &&
    (createAccount || existing.user) &&
    (!hasThreeFiles || staffSelfService);
  const incompatibleRoles =
    bindsHrAccount && createAccount && rights.employee_account_roles
      ? selectedRoles.filter((r) => !rights.employee_account_roles?.includes(r))
      : [];
  const accountRecord = records.find((r) => r.user);
  const badAccount =
    wantsDesk &&
    accountRecord &&
    (accountRecord.user === 'Administrator' ||
      accountRecord.user === 'Guest' ||
      accountRecord.user_enabled === false ||
      accountRecord.user_enabled === 0 ||
      accountRecord.user_type === 'Website User');
  const badEmployee =
    (createAccount ||
      existing.user ||
      createPractitioner ||
      existing.practitioner) &&
    records.some(
      (r) => r.employee && r.employee_status && r.employee_status !== 'Active',
    );
  const roleHint =
    kind &&
    roles?.roles.find((r) => r.name === recommended[kind] && r.desk_access);
  const badPractitioner = records.some(
    (r) => r.practitioner && r.practitioner_status === 'Disabled',
  );
  const identityError = badAccount
    ? '人员档案须关联已启用的个人系统账号，请先核对账号类型和授权。'
    : badEmployee
      ? '请选择在职员工档案。'
      : badPractitioner
        ? '请先核对医务档案的启用状态。'
        : incompatibleRoles.length
          ? '当前办理人无法关联具有所选角色的员工自助账号。'
          : undefined;
  const hrFields = rights.employee_write_fields;
  const isCreating = createEmployee || createPractitioner || createAccount;
  const needsConfirmation = picked.length > 0;
  const changesIdentity =
    isCreating || records.length > 1 || (hasThreeFiles && staffSelfService);
  const saveText =
    [
      createEmployee && '创建员工',
      createPractitioner && '建立医务档案',
      createAccount && '开通账号',
    ]
      .filter(Boolean)
      .join('、') ||
    (hasThreeFiles && staffSelfService ? '关联员工自助账号' : '关联已选档案');

  useEffect(() => {
    if (!rights.can_create_user) return;
    let active = true;
    setRolesError(undefined);
    getPersonnelCreationOptions()
      .then((data) => {
        if (!active) return;
        setRoles(data);
        if (!form.isFieldTouched('open_account')) {
          form.setFieldValue(
            'open_account',
            data.can_create &&
              data.can_assign_roles &&
              data.roles.some((r) => r.desk_access) &&
              initial === 'internal',
          );
        }
      })
      .catch((reason) => {
        if (active) setRolesError(errorMessage(reason));
      });
    return () => {
      active = false;
    };
  }, [rights.can_create_user, form, initial, attempt]);

  useEffect(() => {
    if (!search.trim()) {
      setCandidates([]);
      setSearching(false);
      return;
    }
    let live = true;
    setSearching(true);
    setCandidates([]);
    setLookupError(undefined);
    const timer = window.setTimeout(() => {
      listPeople({ keyword: search.trim(), pageSize: 20 })
        .then((result) => {
          if (live) setCandidates(result.data);
        })
        .catch((reason) => {
          if (live) setLookupError(errorMessage(reason));
        })
        .finally(() => {
          if (live) setSearching(false);
        });
    }, 250);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [search]);

  useEffect(() => {
    let active = true;
    setMapped([]);
    setMappingError(undefined);
    if (!createPractitioner || !company || !org) return;
    getMappedDepartments(company, org)
      .then((options) => {
        if (!active) return;
        setMapped(options);
        if (options.length === 1 && !form.getFieldValue('medical_department'))
          form.setFieldValue('medical_department', options[0].value);
      })
      .catch((reason) => {
        if (active) setMappingError(errorMessage(reason));
      });
    return () => {
      active = false;
    };
  }, [company, org, createPractitioner, form]);

  async function checkDuplicate(
    field: 'user' | 'employee_number',
    value: string,
  ) {
    const id = ++sequence.current;
    setDuplicate([]);
    if (
      !value.trim() ||
      (field === 'user' ? rights.can_read_user : rights.can_read_employee) ===
        false
    )
      return;
    try {
      const { data } = await listPeople({
        keyword: value.trim(),
        view: field === 'user' ? 'user' : 'employee',
        pageSize: 30,
      });
      if (id === sequence.current) {
        const matches = data.filter(
          (r) =>
            !records.some((p) => p.key === r.key) &&
            r[field]?.toLowerCase() === value.trim().toLowerCase(),
        );
        setDuplicate(matches);
        setDuplicateField(field);
        if (matches.length) setLookupOpen(true);
      }
    } catch (reason) {
      if (id === sequence.current) setLookupError(errorMessage(reason));
    }
  }

  function canPick(row: PersonnelRow) {
    return (
      compatible(existing, row) &&
      identityFields.some((k) => row[k] && !existing[k]) &&
      !(knownCompany && row.company && knownCompany !== row.company)
    );
  }
  function reuse(row: PersonnelRow) {
    if (!canPick(row)) return;
    dirty.current = true;
    requestId.current = undefined;
    ++sequence.current;
    setPicked([...picked, row]);
    setConfirmed(false);
    setDuplicate([]);
    setSearch('');
    setLookupOpen(false);
    setError(undefined);
    if (!records.length) form.setFieldValue('first_name', row.display_name);
    if (row.company && form.getFieldValue('company') !== row.company) {
      form.setFieldsValue({
        company: row.company,
        department: undefined,
        medical_department: undefined,
      });
    }
    if (row.user)
      form.setFieldsValue({
        email: undefined,
        username: undefined,
        password: undefined,
        password_confirm: undefined,
        roles: [],
      });
    if (row.employee) form.setFieldValue('employee_number', undefined);
    const ids = { ...existing };
    for (const k of identityFields) if (row[k]) ids[k] = row[k];
    if (!availablePlans(rights, ids).includes(mode))
      form.setFieldValue('mode', initialPlan(initialView, rights, ids));
  }
  function remove(key: string) {
    requestId.current = undefined;
    setPicked(picked.filter((row) => row.key !== key));
    setConfirmed(false);
    setDuplicate([]);
    setError(undefined);
  }
  const showMatches = duplicate.length > 0 && (
    <Button
      type="link"
      size="small"
      className={styles.inlineAction}
      onClick={() => {
        setLookupOpen(true);
        requestAnimationFrame(() =>
          lookupRef.current?.scrollIntoView({ block: 'center' }),
        );
      }}
    >
      查看匹配档案
    </Button>
  );
  function close() {
    if (busy.current) return;
    if (!dirty.current) {
      onClose();
      return;
    }
    modal.confirm({
      title: '放弃未保存的人员资料？',
      okText: '放弃',
      cancelText: '继续编辑',
      onOk: onClose,
    });
  }
  return (
    <DrawerForm<Values>
      title={
        <span className={styles.title}>
          <span className={styles.titleIcon}>
            <UserAddOutlined />
          </span>
          {person ? '补齐人员档案' : '新增人员'}
        </span>
      }
      form={form}
      open
      width="min(860px, 100vw)"
      scrollToFirstError={{ block: 'center', focus: true }}
      initialValues={{
        mode: initial,
        first_name: person?.display_name,
        company: person?.company,
        open_account: false,
        credential_mode: 'password',
      }}
      onOpenChange={(v) => {
        if (!v) close();
      }}
      drawerProps={{
        styles: { body: { padding: 0 } },
        destroyOnHidden: true,
        closable: !saving,
        keyboard: !saving,
        mask: { closable: !saving },
      }}
      submitter={{
        searchConfig: {
          submitText: isCreating ? '保存人员' : '确认关联',
          resetText: '取消',
        },
        render: (_, buttons) => (
          <div className={styles.footer}>
            <span className={styles.footerSummary}>
              {changesIdentity ? saveText : '请选择需要办理的档案'}
            </span>
            <span>{buttons}</span>
          </div>
        ),
        submitButtonProps: {
          disabled:
            !changesIdentity ||
            !!identityError ||
            (needsConfirmation && !confirmed) ||
            (createAccount && (!roles?.can_create || needDesk)),
          loading: saving,
        },
        resetButtonProps: { disabled: saving },
      }}
      onValuesChange={(changed) => {
        dirty.current = true;
        requestId.current = undefined;
        setError(undefined);
        if ('company' in changed)
          form.setFieldsValue({
            department: undefined,
            medical_department: undefined,
          });
        if ('department' in changed)
          form.setFieldValue('medical_department', undefined);
        if ('credential_mode' in changed || changed.open_account === false)
          form.setFieldsValue({
            password: undefined,
            password_confirm: undefined,
          });
        if ('email' in changed || 'employee_number' in changed) {
          ++sequence.current;
          setDuplicate([]);
        }
        if ('mode' in changed) {
          setDuplicate([]);
          if (!form.isFieldTouched('open_account'))
            form.setFieldValue(
              'open_account',
              canGrantDesk && changed.mode === 'internal',
            );
        }
      }}
      onFinish={async (values) => {
        if (
          busy.current ||
          !changesIdentity ||
          identityError ||
          (needsConfirmation && !confirmed) ||
          (createAccount && (!roles?.can_create || needDesk))
        )
          return false;
        busy.current = true;
        setSaving(true);
        setError(undefined);
        try {
          requestId.current ??= crypto.randomUUID();
          const result = await savePersonnel({
            request_id: requestId.current,
            ...payload(
              {
                ...values,
                mode,
                open_account: wantAccount && rights.can_create_user,
                company,
              },
              existing,
            ),
          });
          message.success(
            createAccount && !hasDesk
              ? '人员已保存，账号待分配工作台角色。'
              : '人员档案已保存。',
          );
          onSaved({
            ...result,
            kind: result.kind || kind || records.find((r) => r.kind)?.kind,
          });
          return false;
        } catch (reason) {
          form.setFields(
            creationError(reason).fieldErrors.filter((x) =>
              [
                'first_name',
                'email',
                'username',
                'roles',
                'password',
                'password_confirm',
                'credential_mode',
              ].includes(x.name),
            ) as Parameters<typeof form.setFields>[0],
          );
          setError(errorMessage(reason));
          return false;
        } finally {
          busy.current = false;
          setSaving(false);
        }
      }}
    >
      <div className={styles.body}>
        {error && <Alert showIcon title={error} type="error" />}
        <FormSectionNav
          sections={[
            '办理类型',
            isCreating && '基本资料',
            (createEmployee || createPractitioner) && '机构与科室',
            Boolean(
              createAccount ||
                existing.user ||
                rights.can_create_user ||
                identityError,
            ) && '账号与权限',
          ]}
        />
        <Section
          title="办理类型"
          icon={<SolutionOutlined />}
          extra={
            <Button
              type="link"
              icon={<LinkOutlined />}
              disabled={saving}
              aria-expanded={lookupOpen}
              aria-controls={lookupId}
              onClick={() => setLookupOpen(!lookupOpen)}
            >
              {lookupOpen ? '收起档案查找' : '关联已有档案'}
            </Button>
          }
        >
          <Form.Item name="mode" className={styles.modeBar} rules={required}>
            <ScenarioChoices choices={choicesOfPlan} disabled={saving} />
          </Form.Item>
          <div
            id={lookupId}
            ref={lookupRef}
            hidden={!lookupOpen}
            className={styles.lookup}
          >
            {lookupOpen && (
              <Form.Item label="查找已有档案" htmlFor={`${lookupId}-search`}>
                <Select
                  id={`${lookupId}-search`}
                  value={null}
                  allowClear
                  loading={searching}
                  showSearch={{
                    filterOption: false,
                    onSearch: setSearch,
                    searchValue: search,
                  }}
                  placeholder="按姓名、工号、用户名或邮箱查找"
                  notFoundContent={
                    searching
                      ? '正在查询…'
                      : search
                        ? '未找到可关联的人员'
                        : '请输入姓名、工号、用户名或邮箱'
                  }
                  options={candidates
                    .filter(canPick)
                    .map((r) => ({ value: r.key, label: identityLabel(r) }))}
                  onChange={(key) => {
                    const row = candidates.find((r) => r.key === key);
                    if (row) reuse(row);
                  }}
                />
              </Form.Item>
            )}
            {duplicate.map((row) => (
              <Alert
                key={row.key}
                showIcon
                type="warning"
                title={`发现已有档案 · ${identityLabel(row)}`}
                action={
                  canPick(row) && (
                    <Button size="small" onClick={() => reuse(row)}>
                      使用此档案
                    </Button>
                  )
                }
              />
            ))}
          </div>
          {lookupError && (
            <Alert
              className={styles.wide}
              showIcon
              type="warning"
              title={lookupError}
            />
          )}
          {(person || picked.length > 0) && (
            <div className={styles.lookup}>
              {person && (
                <Typography.Text strong>
                  {identityLabel(person)}
                </Typography.Text>
              )}
              {picked.map((r) => (
                <Tag
                  key={r.key}
                  closable={!saving}
                  onClose={() => remove(r.key)}
                >
                  {identityLabel(r)}
                </Tag>
              ))}
              {needsConfirmation && (
                <Checkbox
                  checked={confirmed}
                  onChange={(e) => setConfirmed(e.target.checked)}
                >
                  已核对所选档案均属于同一人
                </Checkbox>
              )}
            </div>
          )}
        </Section>
        {isCreating && (
          <Section title="基本资料" icon={<IdcardOutlined />}>
            <ProFormText
              name="first_name"
              label="姓名"
              readonly={!!records.length && !!records[0].display_name}
              rules={[
                { required: true, whitespace: true, message: '请输入姓名' },
              ]}
              fieldProps={{ maxLength: 140 }}
            />
            {createEmployee && (
              <>
                <ProFormSelect
                  name="gender"
                  label="性别"
                  rules={required}
                  request={({ keyWords }) => choices('gender', keyWords)}
                />
                <ProFormDatePicker
                  name="date_of_birth"
                  label="出生日期"
                  rules={required}
                />
                {hrFields?.includes('employee_number') && (
                  <ProFormText
                    name="employee_number"
                    label="工号"
                    extra={
                      duplicateField === 'employee_number'
                        ? showMatches
                        : undefined
                    }
                    fieldProps={{
                      onBlur: (e) =>
                        checkDuplicate('employee_number', e.target.value),
                    }}
                  />
                )}
              </>
            )}
          </Section>
        )}
        {(createEmployee || createPractitioner) && (
          <Section title="机构与科室" icon={<ApartmentOutlined />}>
            <ProFormSelect
              name="company"
              label="所属机构"
              rules={required}
              disabled={!!knownCompany}
              showSearch
              fieldProps={{ showSearch: { filterOption: false } }}
              request={({ keyWords }) =>
                createEmployee
                  ? choices('company', keyWords)
                  : clinicalOptions('rehab_staff_company', keyWords)
              }
            />
            {createEmployee && hrFields?.includes('department') && (
              <ProFormSelect
                name="department"
                label="组织部门"
                disabled={!company}
                params={{ company }}
                request={({ keyWords, company: c }) =>
                  choices('department', keyWords, c)
                }
                fieldProps={{ showSearch: { filterOption: false } }}
              />
            )}
            {createPractitioner && (
              <ProFormSelect
                name="kind"
                label="医务类别"
                options={Object.entries(kinds).map(([value, label]) => ({
                  value,
                  label,
                }))}
                rules={required}
              />
            )}
            {createPractitioner && (
              <ProFormSelect
                name="medical_department"
                label="医疗科室"
                rules={required}
                disabled={!company}
                params={{ company, mapped }}
                request={({ keyWords, company: c }) =>
                  mapped.length
                    ? Promise.resolve(
                        mapped.filter(
                          (r) => !keyWords || r.label.includes(keyWords),
                        ),
                      )
                    : clinicalOptions('department', keyWords, c)
                }
                fieldProps={{ showSearch: { filterOption: false } }}
                extra={
                  mappingError
                    ? '组织部门映射加载失败，请核对并选择医疗科室。'
                    : mapped.length === 1
                      ? '已按组织部门的对应关系带出。'
                      : undefined
                }
              />
            )}
            {createEmployee && (
              <ProFormDatePicker
                name="date_of_joining"
                label="入职日期"
                rules={required}
              />
            )}
          </Section>
        )}
        {(createAccount ||
          existing.user ||
          rights.can_create_user ||
          identityError) && (
          <Section
            title="账号与权限"
            icon={<SafetyCertificateOutlined />}
            extra={
              mode !== 'account' && !existing.user && rights.can_create_user ? (
                <label
                  className={styles.accountOptions}
                  htmlFor={accountSwitchId}
                >
                  开通工作台账号
                  <Form.Item
                    name="open_account"
                    valuePropName="checked"
                    noStyle
                  >
                    <Switch
                      id={accountSwitchId}
                      aria-label="开通工作台账号"
                      disabled={!canGrantDesk || saving}
                    />
                  </Form.Item>
                </label>
              ) : undefined
            }
          >
            {existing.user && (
              <Typography.Text className={styles.wide}>
                已关联账号　{existing.user}
                {accountRecord?.username &&
                  `　用户名　${accountRecord.username}`}
              </Typography.Text>
            )}
            {mode !== 'account' &&
              !existing.user &&
              rights.can_create_user &&
              roles &&
              !canGrantDesk && (
                <Typography.Text type="secondary" className={styles.wide}>
                  开通账号需授予工作台角色，当前可先保存人员档案。
                </Typography.Text>
              )}
            {rolesError && !existing.user && (
              <Alert
                type="warning"
                showIcon
                title={rolesError}
                action={
                  <Button size="small" onClick={() => setAttempt((v) => v + 1)}>
                    重试获取账号权限
                  </Button>
                }
                className={styles.wide}
              />
            )}
            {identityError && (
              <Alert
                type="warning"
                showIcon
                className={styles.wide}
                title={identityError}
                description={
                  incompatibleRoles.length
                    ? hasThreeFiles
                      ? '可取消员工自助，先完成临床工作台建档。'
                      : '可先保存员工档案，由具备相应角色权限的人员补办账号关联。'
                    : undefined
                }
              />
            )}
            {createAccount && (
              <>
                <ProFormText
                  name="email"
                  label="登录邮箱"
                  extra={duplicateField === 'user' ? showMatches : undefined}
                  rules={[
                    ...required,
                    { type: 'email', message: '请输入有效的邮箱地址' },
                  ]}
                  fieldProps={{
                    onBlur: (e) => checkDuplicate('user', e.target.value),
                    maxLength: 140,
                  }}
                />
                <ProFormText
                  name="username"
                  label="用户名"
                  placeholder="选填"
                  fieldProps={{ autoComplete: 'off', maxLength: 140 }}
                />
                {roles?.can_assign_roles && (
                  <ProFormSelect
                    name="roles"
                    label="康复岗位"
                    mode="multiple"
                    showSearch
                    options={roles.roles.map((r) => ({
                      value: r.name,
                      label: r.label,
                    }))}
                    rules={
                      wantsDesk
                        ? [
                            {
                              validator: (_, assigned: string[] | undefined) =>
                                roles.roles.some(
                                  (r) =>
                                    r.desk_access && assigned?.includes(r.name),
                                )
                                  ? Promise.resolve()
                                  : Promise.reject(
                                      new Error(
                                        '请选择至少一个可进入工作台的康复岗位',
                                      ),
                                    ),
                            },
                          ]
                        : []
                    }
                    extra={
                      roleHint && !selectedRoles.includes(roleHint.name) ? (
                        <Button
                          size="small"
                          type="link"
                          onClick={() => {
                            requestId.current = undefined;
                            form.setFieldValue('roles', [
                              ...selectedRoles,
                              roleHint.name,
                            ]);
                          }}
                        >
                          使用推荐岗位「{roleHint.label}」
                        </Button>
                      ) : undefined
                    }
                  />
                )}
                {needDesk && (
                  <Typography.Paragraph
                    className={styles.wide}
                    type="secondary"
                  >
                    绑定人员档案的账号须拥有工作台角色。
                  </Typography.Paragraph>
                )}
                {!wantsDesk && !hasDesk && (
                  <Typography.Paragraph
                    className={styles.wide}
                    type="secondary"
                  >
                    账号将标记为待授权，获得桌面角色后可进入工作台。
                  </Typography.Paragraph>
                )}
                <Form.Item
                  className={styles.wide}
                  label="登录方式"
                  name="credential_mode"
                >
                  <Radio.Group
                    options={[
                      { value: 'password', label: '设置初始密码' },
                      {
                        value: 'invitation',
                        label: '发送邀请邮件',
                        disabled: !roles?.email_invitation_available,
                      },
                    ]}
                  />
                </Form.Item>
                {credential === 'password' && (
                  <>
                    <ProFormText.Password
                      name="password"
                      label="初始密码"
                      rules={required}
                      fieldProps={{
                        autoComplete: 'new-password',
                        maxLength: 512,
                      }}
                    />
                    <ProFormText.Password
                      name="password_confirm"
                      label="确认密码"
                      dependencies={['password']}
                      rules={[
                        ...required,
                        ({ getFieldValue }) => ({
                          validator: (_, v) =>
                            !v || v === getFieldValue('password')
                              ? Promise.resolve()
                              : Promise.reject(
                                  new Error('两次输入的密码不一致'),
                                ),
                        }),
                      ]}
                      fieldProps={{
                        autoComplete: 'new-password',
                        maxLength: 512,
                      }}
                    />
                  </>
                )}
              </>
            )}
            {hasThreeFiles && (
              <Form.Item
                name="link_employee_account"
                valuePropName="checked"
                className={styles.wide}
                extra="勾选后，此账号也用于员工自助服务。"
              >
                <Checkbox>同时关联员工自助账号</Checkbox>
              </Form.Item>
            )}
          </Section>
        )}
      </div>
    </DrawerForm>
  );
}
