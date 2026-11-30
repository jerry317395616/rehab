import type { Change } from './service';

export const labels: Record<string, string> = {
  first_name: '姓名／名',
  middle_name: '中间名',
  last_name: '姓氏',
  sex: '性别',
  dob: '出生日期',
  uid: '证件号码',
  mobile: '手机号',
  phone: '联系电话',
  email: '电子邮箱',
  rehab_id_type: '证件类型',
  rehab_id_country: '证件签发国家或地区',
  rehab_contact_name: '联系人姓名',
  rehab_contact_relation: '联系人关系',
  rehab_contact_phone: '联系人电话',
  rehab_registration_address: '登记住址',
  rehab_registration_source: '登记来源',
  rehab_registration_note: '登记备注',
};
export const columns = [
  {
    title: '属性',
    dataIndex: 'label',
    render: (_: unknown, r: Change) => r.label || labels[r.field],
  },
  { title: '原值', dataIndex: 'before', render: (v: string) => v || '—' },
  { title: '新值', dataIndex: 'after', render: (v: string) => v || '—' },
];
