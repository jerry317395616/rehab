import { request } from '@umijs/max';

export type RoleRow = {
  name: string;
  role_name: string;
  label: string;
  disabled: 0 | 1;
  desk_access: 0 | 1;
  modified: string;
  is_reserved: boolean;
};

export type RoleDetail = RoleRow & {
  home_page?: string | null;
  restrict_to_domain?: string | null;
  two_factor_auth?: 0 | 1;
};

export type RoleSearch = {
  keyword?: string;
  disabled?: number | string;
  desk_access?: number | string;
};

export async function getRoles(
  params: RoleSearch & { current?: number; pageSize?: number },
  sort: Record<string, 'ascend' | 'descend' | null> = {},
) {
  const order = Object.entries(sort).find(([, direction]) => direction);
  const result = await request<{
    message: { data: RoleRow[]; total: number; success: boolean };
  }>('/api/method/ione_core.console_roles.get_roles', {
    method: 'GET',
    params: {
      current: params.current ?? 1,
      page_size: params.pageSize ?? 20,
      keyword: params.keyword?.trim() || undefined,
      disabled: params.disabled === '' ? undefined : params.disabled,
      desk_access: params.desk_access === '' ? undefined : params.desk_access,
      sort_field: order?.[0] || 'role_name',
      sort_order: order?.[1] || 'ascend',
    },
    skipErrorHandler: true,
  });
  return result.message;
}

export async function getRole(role: string) {
  const result = await request<{ message: RoleDetail }>(
    '/api/method/ione_core.console_roles.get_role',
    { method: 'GET', params: { role }, skipErrorHandler: true },
  );
  return result.message;
}
