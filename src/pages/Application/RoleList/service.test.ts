import { beforeEach, describe, expect, it, vi } from 'vitest';

const { mockRequest } = vi.hoisted(() => ({ mockRequest: vi.fn() }));
vi.mock('@umijs/max', () => ({ request: mockRequest }));

import { getRole, getRoles } from './service';

describe('permission checked role browsing', () => {
  beforeEach(() => {
    mockRequest.mockReset();
  });

  it('sends pagination, zero-valued filters, search and the requested sort', async () => {
    const data = { data: [], total: 0, success: true };
    mockRequest.mockResolvedValue({ message: data });
    expect(
      await getRoles(
        {
          current: 2,
          pageSize: 10,
          keyword: ' 系统管理员 ',
          disabled: 0,
          desk_access: '0',
        },
        { modified: 'descend' },
      ),
    ).toBe(data);
    expect(mockRequest).toHaveBeenCalledWith(
      '/api/method/ione_core.console_roles.get_roles',
      {
        method: 'GET',
        params: {
          current: 2,
          page_size: 10,
          keyword: '系统管理员',
          disabled: 0,
          desk_access: '0',
          sort_field: 'modified',
          sort_order: 'descend',
        },
        skipErrorHandler: true,
      },
    );
  });

  it('restores default sorting and omits cleared filters', async () => {
    mockRequest.mockResolvedValue({ message: {} });
    await getRoles(
      { keyword: ' ', disabled: '', desk_access: '' },
      { modified: null },
    );
    expect(mockRequest.mock.calls[0][1].params).toEqual({
      current: 1,
      page_size: 20,
      keyword: undefined,
      disabled: undefined,
      desk_access: undefined,
      sort_field: 'role_name',
      sort_order: 'ascend',
    });
  });

  it('uses the exact role identifier when opening read-only details', async () => {
    const detail = { name: '康复系统管理员', label: '康复系统管理员' };
    mockRequest.mockResolvedValue({ message: detail });
    expect(await getRole('康复系统管理员')).toBe(detail);
    expect(mockRequest.mock.calls[0]).toEqual([
      '/api/method/ione_core.console_roles.get_role',
      {
        method: 'GET',
        params: { role: '康复系统管理员' },
        skipErrorHandler: true,
      },
    ]);
  });

  it('preserves permission failures instead of disguising them as empty data', async () => {
    mockRequest.mockRejectedValue(new Error('forbidden'));
    await expect(getRoles({})).rejects.toThrow('forbidden');
    await expect(getRole('System Manager')).rejects.toThrow('forbidden');
  });
});
