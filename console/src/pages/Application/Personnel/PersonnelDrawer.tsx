import {
  DrawerForm,
  ProFormDatePicker,
  ProFormSelect,
  ProFormSwitch,
  ProFormText,
} from '@ant-design/pro-components';
import {
  Alert,
  App,
  Button,
  Checkbox,
  Form,
  Grid,
  Select,
  Tag,
  Typography,
} from 'antd';
import { useEffect, useRef, useState } from 'react';
import { errorMessage } from '../ChargeCatalog/feedback';
import { choices } from '../EmployeeList/service';
import { options as clinicalOptions } from '../MedicalStaff/service';
import { creationError } from '../UserList/creationErrors';
import { type CreationOptions, getCreationOptions } from '../UserList/service';
import {
  availablePlans,
  compatible,
  identityFields,
  initialPlan,
  type Kind,
  kinds,
  operations,
  payload,
  plans,
  type Values,
  type View,
} from './personnelForm';
import {
  getMappedDepartments,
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
  Nurse: 'Rehab Nurse',
};

function identityLabel(person: PersonnelRow) {
  const ids = identityFields
    .filter((k) => person[k])
    .map((k) => `${identityNames[k]} ${person[k]}`);
  return [person.display_name, person.company, ...ids]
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
  const screens = Grid.useBreakpoint();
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
    getCreationOptions()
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
      if (id === sequence.current)
        setDuplicate(
          data.filter(
            (r) =>
              !records.some((p) => p.key === r.key) &&
              r[field]?.toLowerCase() === value.trim().toLowerCase(),
          ),
        );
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
      title={person ? '补齐人员档案' : '新增人员'}
      form={form}
      open
      width={screens.md ? 720 : '100%'}
      grid
      rowProps={{ gutter: 16 }}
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
        destroyOnHidden: true,
        closable: !saving,
        keyboard: !saving,
        mask: { closable: !saving },
      }}
      submitter={{
        searchConfig: { submitText: saveText, resetText: '取消' },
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
      {error && (
        <Alert
          showIcon
          title={error}
          type="error"
          style={{ marginBottom: 16, width: '100%' }}
        />
      )}
      {person && (
        <Typography.Paragraph strong>
          {identityLabel(person)}
        </Typography.Paragraph>
      )}
      <ProFormSelect
        name="mode"
        label="本次办理"
        allowClear={false}
        options={choicesOfPlan.map((value) => ({ value, label: plans[value] }))}
        rules={required}
      />
      <Form.Item label="查找已有档案" style={{ width: '100%' }}>
        <Select
          value={null}
          allowClear
          loading={searching}
          showSearch={{
            filterOption: false,
            onSearch: setSearch,
            searchValue: search,
          }}
          placeholder="有账号或档案的人员，可按邮箱、工号或姓名查找"
          notFoundContent={
            searching
              ? '正在查询…'
              : search
                ? '未找到可关联的人员'
                : '请输入邮箱、工号或姓名'
          }
          options={candidates
            .filter(canPick)
            .map((r) => ({ value: r.key, label: identityLabel(r) }))}
          onChange={(key) => {
            const row = candidates.find((r) => r.key === key);
            if (row) reuse(row);
          }}
        />
        {lookupError && (
          <Typography.Text type="danger">{lookupError}</Typography.Text>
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
        {picked.map((r) => (
          <Tag key={r.key} closable={!saving} onClose={() => remove(r.key)}>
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
      </Form.Item>
      {createPractitioner && (
        <ProFormSelect
          name="kind"
          label="医务类别"
          options={Object.entries(kinds).map(([value, label]) => ({
            value,
            label,
          }))}
          rules={required}
          colProps={{ xs: 24, md: 12 }}
        />
      )}
      {isCreating && (
        <ProFormText
          name="first_name"
          label="姓名"
          readonly={!!records.length && !!records[0].display_name}
          rules={[{ required: true, whitespace: true, message: '请输入姓名' }]}
          fieldProps={{ maxLength: 140 }}
          colProps={{ xs: 24, md: 12 }}
        />
      )}
      {(createEmployee || createPractitioner) && (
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
          colProps={{ xs: 24, md: 12 }}
        />
      )}
      {createEmployee && (
        <>
          <ProFormSelect
            name="gender"
            label="性别"
            rules={required}
            request={({ keyWords }) => choices('gender', keyWords)}
            colProps={{ xs: 24, md: 12 }}
          />
          <ProFormDatePicker
            name="date_of_birth"
            label="出生日期"
            rules={required}
            colProps={{ xs: 24, md: 12 }}
          />
          <ProFormDatePicker
            name="date_of_joining"
            label="入职日期"
            rules={required}
            colProps={{ xs: 24, md: 12 }}
          />
          {hrFields?.includes('employee_number') && (
            <ProFormText
              name="employee_number"
              label="工号"
              fieldProps={{
                onBlur: (e) =>
                  checkDuplicate('employee_number', e.target.value),
              }}
              colProps={{ xs: 24, md: 12 }}
            />
          )}
          {hrFields?.includes('department') && (
            <ProFormSelect
              name="department"
              label="组织部门"
              disabled={!company}
              params={{ company }}
              request={({ keyWords, company: c }) =>
                choices('department', keyWords, c)
              }
              fieldProps={{ showSearch: { filterOption: false } }}
              colProps={{ xs: 24, md: 12 }}
            />
          )}
        </>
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
                  mapped.filter((r) => !keyWords || r.label.includes(keyWords)),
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
          colProps={{ xs: 24, md: 12 }}
        />
      )}
      {mode !== 'account' && !existing.user && rights.can_create_user && (
        <ProFormSwitch
          name="open_account"
          label="开通工作台账号"
          disabled={!canGrantDesk}
          extra={
            !canGrantDesk && roles
              ? '绑定人员账号需要可授予的桌面角色，可先保存人员档案。'
              : undefined
          }
        />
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
          style={{ width: '100%' }}
        />
      )}
      {hasThreeFiles && (
        <Form.Item
          name="link_employee_account"
          valuePropName="checked"
          style={{ width: '100%' }}
          extra="账号用于临床工作台。需要使用员工自助服务时，可同时关联人事账号。"
        >
          <Checkbox>同时关联员工自助账号</Checkbox>
        </Form.Item>
      )}
      {identityError && (
        <Alert
          type="warning"
          showIcon
          style={{ width: '100%', marginBottom: 12 }}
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
            rules={[
              ...required,
              { type: 'email', message: '请输入有效的邮箱地址' },
            ]}
            fieldProps={{
              onBlur: (e) => checkDuplicate('user', e.target.value),
              maxLength: 140,
            }}
          />
          {roles?.can_assign_roles && (
            <ProFormSelect
              name="roles"
              label="系统角色"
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
                            (r) => r.desk_access && assigned?.includes(r.name),
                          )
                            ? Promise.resolve()
                            : Promise.reject(
                                new Error('请选择至少一个可进入工作台的角色'),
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
                    使用推荐角色「{roleHint.label}」
                  </Button>
                ) : undefined
              }
            />
          )}
          {needDesk && (
            <Typography.Paragraph type="secondary">
              绑定人员档案的账号须拥有工作台角色。
            </Typography.Paragraph>
          )}
          {!wantsDesk && !hasDesk && (
            <Typography.Paragraph type="secondary">
              账号将标记为待授权，获得桌面角色后可进入工作台。
            </Typography.Paragraph>
          )}
          <ProFormSelect
            name="credential_mode"
            label="登录方式"
            allowClear={false}
            options={[
              { value: 'password', label: '设置初始密码' },
              {
                value: 'invitation',
                label: '发送邀请邮件',
                disabled: !roles?.email_invitation_available,
              },
            ]}
          />
          {credential === 'password' && (
            <>
              <ProFormText.Password
                name="password"
                label="初始密码"
                rules={required}
                fieldProps={{ autoComplete: 'new-password', maxLength: 512 }}
                colProps={{ xs: 24, md: 12 }}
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
                        : Promise.reject(new Error('两次输入的密码不一致')),
                  }),
                ]}
                fieldProps={{ autoComplete: 'new-password', maxLength: 512 }}
                colProps={{ xs: 24, md: 12 }}
              />
            </>
          )}
        </>
      )}
    </DrawerForm>
  );
}
