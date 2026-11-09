import { request } from '@umijs/max';

export type UserRow = {
  name: string;
  full_name: string | null;
  username: string | null;
  email: string | null;
  enabled: 0 | 1;
  user_type?: 'System User' | 'Website User';
  modified: string;
};

export type UserSearch = {
  keyword?: string;
  enabled?: number | string;
  user_type?: string;
};

export async function getUsers(
  params: UserSearch & { current?: number; pageSize?: number },
  sort: Record<string, 'ascend' | 'descend' | null> = {},
) {
  const order = Object.entries(sort).find(([, direction]) => direction);
  const response = await request<{
    message: { data: UserRow[]; total: number; success: boolean };
  }>('/api/method/ione_core.console_users.get_users', {
    method: 'GET',
    params: {
      current: params.current ?? 1,
      page_size: params.pageSize ?? 20,
      keyword: params.keyword?.trim() || undefined,
      enabled: params.enabled === '' ? undefined : params.enabled,
      user_type: params.user_type || undefined,
      sort_field: order?.[0] || 'modified',
      sort_order: order?.[1] || 'descend',
    },
    skipErrorHandler: true,
  });
  return response.message;
}
