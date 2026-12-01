import type { PersonnelRights, PersonnelRow } from './service';

export type View = 'all' | 'user' | 'employee' | 'practitioner';
export type Kind = 'Doctor' | 'Therapist' | 'Nurse' | 'Other';
export type Scenario = 'internal' | 'staff' | 'external' | 'account';
export const kinds: Record<Kind, string> = {
  Doctor: '医生',
  Therapist: '治疗师',
  Nurse: '护士',
  Other: '其他医务人员',
};
export const identityFields = ['user', 'employee', 'practitioner'] as const;
type Identity = Partial<Pick<PersonnelRow, (typeof identityFields)[number]>>;
export const plans: Record<Scenario, string> = {
  internal: '院内医务人员',
  staff: '行政及其他员工',
  external: '外聘医务人员',
  account: '仅办理账号',
};

export function compatible(a: Identity, b: Identity) {
  return identityFields.every((k) => !a[k] || !b[k] || a[k] === b[k]);
}

export function availablePlans(rights: PersonnelRights, person: Identity) {
  const hr = !!person.employee || rights.can_create_employee;
  const med = !!person.practitioner || rights.can_create_practitioner;
  return (Object.keys(plans) as Scenario[]).filter((mode) => {
    if (mode === 'internal') return hr && med;
    if (mode === 'staff') return hr && !person.practitioner;
    if (mode === 'external') return med && !person.employee;
    return rights.can_create_user || !!person.user;
  });
}

export function initialPlan(
  view: View,
  rights: PersonnelRights,
  person: Identity,
) {
  const all = availablePlans(rights, person);
  if (identityFields.some((k) => person[k])) {
    if (
      person.employee &&
      person.practitioner &&
      !person.user &&
      rights.can_create_user
    )
      return 'account';
    const supplement = all.find((mode) => {
      const { createEmployee, createPractitioner, createAccount } = operations(
        mode,
        false,
        person,
      );
      return createEmployee || createPractitioner || createAccount;
    });
    if (supplement) return supplement;
  }
  const preferred: Scenario =
    view === 'employee' && !person.practitioner
      ? 'staff'
      : view === 'user' && !person.user
        ? 'account'
        : 'internal';
  return all.includes(preferred) ? preferred : all[0];
}

export type Values = {
  link_employee_account?: boolean;
  mode: Scenario;
  open_account?: boolean;
  first_name?: string;
  company?: string;
  kind?: Kind;
  medical_department?: string;
  department?: string;
  employee_number?: string;
  gender?: string;
  date_of_birth?: string;
  date_of_joining?: string;
  email?: string;
  username?: string;
  roles?: string[];
  credential_mode?: 'password' | 'invitation';
  password?: string;
  password_confirm?: string;
};

export function operations(
  mode: Scenario,
  wantAccount: boolean,
  existing: Identity,
) {
  return {
    createEmployee:
      !existing.employee && (mode === 'internal' || mode === 'staff'),
    createPractitioner:
      !existing.practitioner && (mode === 'internal' || mode === 'external'),
    createAccount: !existing.user && (mode === 'account' || wantAccount),
  };
}

export function payload(values: Values, existing: Identity) {
  const { createEmployee, createPractitioner, createAccount } = operations(
    values.mode,
    Boolean(values.open_account),
    existing,
  );
  const first_name = values.first_name?.trim();
  return {
    existing: Object.fromEntries(
      identityFields.filter((k) => existing[k]).map((k) => [k, existing[k]]),
    ),
    ...(values.link_employee_account &&
      (existing.user || createAccount) &&
      (existing.employee || createEmployee) &&
      (existing.practitioner || createPractitioner) && {
        link_employee_account: true,
      }),
    ...(createEmployee && {
      employee: {
        first_name,
        company: values.company,
        gender: values.gender,
        date_of_birth: values.date_of_birth,
        date_of_joining: values.date_of_joining,
        ...(values.department && { department: values.department }),
        ...(values.employee_number?.trim() && {
          employee_number: values.employee_number.trim(),
        }),
      },
    }),
    ...(createPractitioner && {
      practitioner: {
        first_name,
        rehab_staff_company: values.company,
        rehab_staff_kind: values.kind,
        department: values.medical_department,
      },
    }),
    ...(createAccount && {
      account: {
        first_name,
        email: values.email?.trim(),
        ...(values.username?.trim() && { username: values.username.trim() }),
        enabled: true,
        roles: values.roles || [],
        credential_mode: values.credential_mode,
        ...(values.credential_mode === 'password' && {
          password: values.password,
          password_confirm: values.password_confirm,
        }),
      },
    }),
  };
}
