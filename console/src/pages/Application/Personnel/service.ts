import { get, post } from '../ChargeCatalog/service';
import type { CreationOptions } from '../UserList/service';

export function getPersonnelCreationOptions() {
  return get<CreationOptions>('personnel_jobs', 'creation_options');
}

export type PersonnelJobs = {
  user: string;
  modified: string;
  can_edit: boolean;
  profile_managed: boolean;
  options: CreationOptions['roles'];
  selected: string[];
  fixed_jobs: string[];
  requires_desk: boolean;
};

export function getPersonnelJobs(user: string) {
  return get<PersonnelJobs>('personnel_jobs', 'get_jobs', { user });
}

export function savePersonnelJobs(data: {
  user: string;
  modified: string;
  roles: string[];
  confirm_loss_of_desk_access: boolean;
}) {
  return post('personnel_jobs', 'save_jobs', data);
}

export const personnelViews = {
  user: 'User',
  employee: 'I-ONE Employee Directory',
  practitioner: 'Healthcare Practitioner',
} as const;

export type PersonnelView = 'all' | keyof typeof personnelViews;

export function viewForTarget(
  target?: string,
): Exclude<PersonnelView, 'all'> | undefined {
  return (Object.keys(personnelViews) as (keyof typeof personnelViews)[]).find(
    (view) => personnelViews[view] === target,
  );
}

export type PersonnelRow = {
  key: string;
  display_name: string;
  user?: string;
  username?: string | null;
  user_type?: string;
  employee?: string;
  practitioner?: string;
  employee_number?: string;
  company?: string;
  department?: string;
  medical_department?: string;
  kind?: string;
  user_enabled?: boolean | number;
  employee_status?: string;
  practitioner_status?: string;
};

export type PersonnelRights = {
  can_create_user: boolean;
  can_create_employee: boolean;
  can_create_practitioner: boolean;
  can_read_user?: boolean;
  can_read_employee?: boolean;
  can_read_practitioner?: boolean;
  employee_write_fields?: string[];
  practitioner_write_fields?: string[];
  employee_account_roles?: string[] | null;
  can_edit_user_roles?: boolean;
};
export type PersonnelSearch = {
  current?: number;
  pageSize?: number;
  keyword?: string;
  view?: PersonnelView;
};
export function listPeople({
  current = 1,
  pageSize = 20,
  view = 'all',
  keyword,
}: PersonnelSearch) {
  return get<{
    data: PersonnelRow[];
    total: number;
    success: boolean;
    rights: PersonnelRights;
  }>('personnel_directory', 'list_people', {
    current,
    page_size: pageSize,
    view,
    keyword,
  });
}
export function getMappedDepartments(company: string, department: string) {
  return get<{ value: string; label: string }[]>(
    'personnel_directory',
    'mapped_departments',
    { company, department },
  );
}

export function savePersonnel(data: unknown) {
  return post<PersonnelResult>('personnel_onboarding', 'save', data);
}

export type PersonnelResult = {
  user?: string | null;
  employee?: string | null;
  practitioner?: string | null;
  kind?: string;
};
