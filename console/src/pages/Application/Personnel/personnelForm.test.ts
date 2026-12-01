import { describe, expect, it } from 'vitest';
import {
  availablePlans,
  compatible,
  initialPlan,
  operations,
  payload,
  type Values,
} from './personnelForm';

const all = {
  can_create_user: true,
  can_create_employee: true,
  can_create_practitioner: true,
};
const clinician: Values = {
  mode: 'internal',
  first_name: ' 林青 ',
  open_account: true,
  company: '医院',
  department: '康复科',
  medical_department: '康复医学科',
  kind: 'Therapist',
  gender: '女',
  date_of_birth: '1999-01-02',
  date_of_joining: '2026-03-01',
  employee_number: ' 0001 ',
  email: ' staff@example.com ',
  username: ' lin.qing ',
  roles: ['Rehab Therapist'],
  credential_mode: 'invitation',
  password: 'should-not-be-sent',
  password_confirm: 'should-not-be-sent',
};

describe('统一人员建档', () => {
  it('临床三档默认只关联工作台，显式选择后才开通员工自助', () => {
    expect(payload(clinician, {})).not.toHaveProperty('link_employee_account');
    expect(
      payload({ ...clinician, link_employee_account: true }, {}),
    ).toHaveProperty('link_employee_account', true);
    expect(
      payload(
        { ...clinician, mode: 'external', link_employee_account: true },
        {},
      ),
    ).not.toHaveProperty('link_employee_account');
  });
  it('医院员工、账号和医务使用一份姓名，组织部门与医疗科室独立提交', () => {
    const result = payload(clinician, {});
    expect(result.existing).toEqual({});
    expect(result.employee).toMatchObject({
      first_name: '林青',
      department: '康复科',
      employee_number: '0001',
    });
    expect(result.practitioner).toMatchObject({
      first_name: '林青',
      rehab_staff_company: '医院',
      department: '康复医学科',
    });
    expect(result.account).toMatchObject({
      first_name: '林青',
      email: 'staff@example.com',
      username: 'lin.qing',
      credential_mode: 'invitation',
    });
    expect(result.account).not.toHaveProperty('password');
    expect(
      payload({ ...clinician, username: ' ' }, {}).account,
    ).not.toHaveProperty('username');
  });
  it('只为外聘人员建立临床档案', () => {
    expect(
      Object.keys(
        payload({ ...clinician, mode: 'external', open_account: false }, {}),
      ),
    ).toEqual(['existing', 'practitioner']);
  });
  it('补档时复用原账号与员工，不重发密码或改角色', () => {
    const old = { user: 'u@example.com', employee: 'EMP-1' };
    const out = payload(clinician, old);
    expect(out.existing).toEqual(old);
    expect(out.account).toBeUndefined();
    expect(out.employee).toBeUndefined();
    expect(out.practitioner?.rehab_staff_kind).toBe('Therapist');
  });
  it('支持为只有医务档案的外聘人员补建员工，或仅开账号', () => {
    expect(operations('internal', false, { practitioner: 'P' })).toEqual({
      createPractitioner: false,
      createAccount: false,
      createEmployee: true,
    });
    expect(operations('account', false, { practitioner: 'P' })).toEqual({
      createPractitioner: false,
      createAccount: true,
      createEmployee: false,
    });
  });
  it('支持关联已有档案，优先使用已有 ID', () => {
    const ids = { employee: 'E', user: 'U', practitioner: 'P' };
    expect(payload(clinician, ids)).toEqual({ existing: ids });
    expect(compatible({ employee: 'E' }, { employee: 'X', user: 'U' })).toBe(
      false,
    );
    expect(compatible({ employee: 'E' }, { user: 'U' })).toBe(true);
  });
  it('按创建权限和当前入口展示可办理事项', () => {
    expect(
      availablePlans(
        { ...all, can_create_user: false, can_create_practitioner: false },
        {},
      ),
    ).toEqual(['staff']);
    expect(initialPlan('employee', all, {})).toBe('staff');
    expect(initialPlan('employee', all, { employee: 'E', user: 'U' })).toBe(
      'internal',
    );
    expect(
      initialPlan('practitioner', all, { employee: 'E', practitioner: 'P' }),
    ).toBe('account');
    expect(initialPlan('practitioner', all, {})).toBe('internal');
    expect(availablePlans(all, { employee: 'E' })).not.toContain('external');
  });
});
