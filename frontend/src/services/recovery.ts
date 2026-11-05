import type { Row } from './types';

const fields = ['module', 'kind', 'action', 'name', 'request_id', 'expected_version', 'evidence_upload'];
export function rememberRequest(user: string, request: Row) {
  try {
    sessionStorage.setItem(
      `rehab-admin-request:${user}`,
      JSON.stringify(
        Object.fromEntries(fields.filter((k) => request[k] !== undefined).map((k) => [k, request[k]])),
      ),
    );
  } catch {
    /* in-memory recovery remains available */
  }
}
export function recoveredRequest(user: string): Row | undefined {
  try {
    const raw = sessionStorage.getItem(`rehab-admin-request:${user}`);
    if (!raw) return;
    const request = JSON.parse(raw);
    return request.request_id ? { ...request, recovery_only: true } : undefined;
  } catch {
    return;
  }
}
export function forgetRequest(user: string) {
  try {
    sessionStorage.removeItem(`rehab-admin-request:${user}`);
  } catch {
    /* no business payload is stored */
  }
}
