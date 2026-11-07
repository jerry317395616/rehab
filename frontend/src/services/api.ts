import type { Receipt, Row } from './types';

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public errorType = '',
  ) {
    super(message);
  }
}

function csrf() {
  return document.querySelector<HTMLMetaElement>('meta[name="frappe-csrf-token"]')?.content || '';
}

async function recheckSession(status: number, method: string, requestPage: string) {
  if (method.endsWith('bootstrap') || ![400, 403].includes(status)) return;
  if (
    [
      '/rehab/document-sign',
      '/rehab/vr-prepare',
      '/rehab/checkin-terminal',
      '/rehab/my-visit',
      '/rehab/my-education',
      '/rehab/waiting-display',
    ].includes(window.location.pathname.replace(/\/$/, ''))
  )
    return;
  try {
    const probe = await fetch('/api/method/rehab.workbench_v15_api.bootstrap', {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    });
    if (probe.status === 401) {
      window.location.assign(
        `/login?redirect-to=${encodeURIComponent(window.location.pathname + window.location.search)}`,
      );
      return;
    }
    if (status === 403) {
      const body = await probe.json().catch(() => ({}));
      if (window.location.href !== requestPage) return;
      window.dispatchEvent(
        new CustomEvent(
          method.startsWith('workbench_v15_api.') ? 'rehab-workbench-authority' : 'rehab-authority-changed',
          { detail: body.message },
        ),
      );
    }
  } catch {
    /* the original error and pending request remain authoritative */
  }
}

export async function api<T>(method: string, args: Row = {}, write = false): Promise<T> {
  const requestPage = window.location.href;
  const name = method.includes('.') ? method : `admin_api.${method}`;
  const url = new URL(`/api/method/rehab.${name}`, window.location.origin);
  if (!write)
    for (const [key, value] of Object.entries(args))
      if (value !== undefined && value !== '')
        url.searchParams.set(key, typeof value === 'object' ? JSON.stringify(value) : String(value));
  let response: Response;
  try {
    response = await fetch(url, {
      method: write ? 'POST' : 'GET',
      credentials: 'same-origin',
      headers: {
        Accept: 'application/json',
        ...(write ? { 'Content-Type': 'application/json', 'X-Frappe-CSRF-Token': csrf() } : {}),
      },
      ...(write ? { body: JSON.stringify(args) } : {}),
    });
  } catch {
    throw new ApiError('网络连接中断。请保留当前内容，并先查询本次操作回执。', 0);
  }
  if (response.status === 401) {
    window.location.assign(
      `/login?redirect-to=${encodeURIComponent(window.location.pathname + window.location.search)}`,
    );
    throw new ApiError('登录已过期，请重新登录。', 401);
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok || body.exc) {
    await recheckSession(response.status, method, requestPage);
    let message = response.status === 403 ? '当前账号没有此操作权限。' : '操作未完成，请核对信息后重试。';
    try {
      const errors = JSON.parse(body._server_messages || '[]');
      if (errors[0]) message = JSON.parse(errors[0]).message.replace(/<[^>]+>/g, '');
    } catch {
      /* server details stay on the server */
    }
    throw new ApiError(message, response.status, body.exc_type || '');
  }
  return body.message as T;
}

export function newRequestID() {
  return crypto.randomUUID();
}
export async function command(args: Row): Promise<Receipt> {
  const result = await api<Receipt>('command', args, true);
  if (!result || result.request_id !== args.request_id)
    throw new ApiError('未取得可核对的操作回执，请先查询原请求。', 0);
  return result;
}

export async function uploadEvidence(file: File, args: Row): Promise<Receipt> {
  const requestPage = window.location.href;
  const body = new FormData();
  body.set('file', file);
  for (const [key, value] of Object.entries(args)) body.set(key, String(value));
  let response: Response;
  try {
    response = await fetch('/api/method/rehab.admin_evidence.upload', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'X-Frappe-CSRF-Token': csrf() },
      body,
    });
  } catch {
    throw new ApiError('附件回执尚未确认，请先查询原请求。', 0);
  }
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    await recheckSession(response.status, 'upload', requestPage);
    let message = '附件未保存，请核对当前版本和PDF文件。';
    try {
      message = JSON.parse(JSON.parse(result._server_messages)[0]).message.replace(/<[^>]+>/g, '');
    } catch {}
    throw new ApiError(message, response.status);
  }
  if (!result.message || result.message.request_id !== args.request_id)
    throw new ApiError('未取得可核对的附件回执，请先查询原请求。', 0);
  return result.message;
}
