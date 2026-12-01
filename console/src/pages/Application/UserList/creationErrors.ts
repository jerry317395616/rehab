import { statusOf } from '@/services/rehab/auth';
import type { CreateUserValues } from './service';

const fields = new Set([
  'email',
  'first_name',
  'last_name',
  'username',
  'enabled',
  'roles',
  'credential_mode',
  'password',
  'password_confirm',
]);
const accessHints = new Map([
  [
    '请为收费员设置可办理收费的机构用户权限。',
    '请联系管理员，在用户权限中为当前收费员添加可办理收费的机构，然后刷新待收费列表。',
  ],
  [
    '只能办理授权机构内已完成治疗的费用。',
    '请核对收费机构及治疗完成状态，然后从待收费列表重新选择治疗记录。',
  ],
  [
    '该操作需要按人授予退款审批权限。',
    '请由持有退款审批专项授权的人员办理。',
  ],
  [
    '缺少门诊接诊或住院记录读取权限。',
    '当前账号无法读取就诊来源。请联系管理员核对门诊接诊或住院记录的读取权限及来源字段，授权后重试。',
  ],
  [
    '缺少患者姓名读取权限。',
    '当前账号无法读取患者姓名。请联系管理员核对患者档案的姓名字段读取权限，授权后重试。',
  ],
  [
    '缺少康复医嘅读取或临床开立权限。',
    '请联系管理员核对康复医嘱的读取权限或开单医师岗位授权，授权后重试。',
  ],
]);
export function creationError(
  error: unknown,
  fallback = '添加失败，请稍后重试。',
  permissionFallback = '当前账号没有执行此操作的权限，请重新核对授权。',
) {
  const body = (
    error as {
      response?: {
        data?: {
          field_errors?: Record<string, unknown>;
          _server_messages?: string;
        };
      };
    }
  )?.response?.data;
  const fieldErrors = Object.entries(body?.field_errors || {}).flatMap(
    ([name, value]) =>
      fields.has(name) && typeof value === 'string'
        ? [{ name: name as keyof CreateUserValues, errors: [value] }]
        : [],
  );
  let message = fallback;
  try {
    const messages = JSON.parse(body?._server_messages || '[]');
    const last = messages.at(-1);
    const parsed = typeof last === 'string' ? JSON.parse(last) : last;
    if (typeof parsed?.message === 'string') {
      message =
        new DOMParser().parseFromString(parsed.message, 'text/html').body
          .textContent || message;
    }
  } catch {
    /* Native validation messages may be absent on transport errors. */
  }
  if (statusOf(error) === 403)
    message = accessHints.get(message) ?? permissionFallback;
  if (statusOf(error) === 401) message = '登录已失效，请重新登录。';
  return { fieldErrors, message };
}
