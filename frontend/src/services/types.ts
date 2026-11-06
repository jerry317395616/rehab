export type Section = '01' | '02' | '03' | '04' | '05' | '06' | '07';
export type Row = Record<string, any>;
export type Bootstrap = {
  user: string;
  full_name: string;
  roles: string[];
  csrf_token: string;
  site: string;
  capabilities: {
    read: boolean;
    write: boolean;
    approve: boolean;
    modules: string[];
    team_management?: boolean;
    role_management?: boolean;
    order_item_management?: boolean;
    therapy_item_management?: boolean;
    create_kinds: string[];
    patient_modules?: string[];
    clinical_modules?: string[];
    treatment_modules?: string[];
    document_modules?: string[];
    billing_modules?: string[];
    operations_modules?: string[];
    equipment_modules?: string[];
    workbench_modules?: string[];
    specialty_modules?: string[];
    desk_pages?: string[];
    visible_desk_paths?: string[];
  };
  environment: string;
  version: string;
  date?: string;
  timezone?: string;
};
export type PageResult = {
  rows: Row[];
  total: number;
  columns: { key: string; title: string }[];
  sources: string[];
  options?: Row;
  notice?: string;
};
export type Receipt = {
  success: boolean;
  status: string;
  name: string;
  version: string;
  request_id: string;
  message: string;
  result?: Row;
};
export type Field = {
  key: string;
  label: string;
  type?: 'text' | 'textarea' | 'select' | 'date' | 'datetime' | 'number' | 'switch' | 'json';
  required?: boolean;
  options?: string[];
  hint?: string;
};
export type ViewSpec = {
  id: string;
  title: string;
  purpose: string;
  fields: Field[];
  kind: string;
  canCreate?: boolean;
  external?: boolean;
};
