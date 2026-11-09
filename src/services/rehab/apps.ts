import { request } from '@umijs/max';

export type DesktopApp = {
  name: string;
  title: string;
  logo?: string | null;
  route?: string | null;
};

export async function getApplications(): Promise<DesktopApp[]> {
  const response = await request<{ message: DesktopApp[] }>(
    '/api/method/rehab.frontend_auth.get_apps',
    { method: 'GET', skipErrorHandler: true },
  );
  return response.message;
}

export function safeApplicationPath(value?: string | null): string | undefined {
  if (!value?.startsWith('/') || value.startsWith('//') || /[\\\u0000-\u001f]|%2f|%5c/i.test(value)) return undefined;
  const url = new URL(value, 'https://application.invalid');
  if (url.origin !== 'https://application.invalid') return undefined;
  return url.pathname + url.search + url.hash;
}

export function filterApplications(apps: DesktopApp[], query: string) {
  const text = query.trim().toLocaleLowerCase();
  return apps.filter(app => (app.title || app.name).toLocaleLowerCase().includes(text));
}
