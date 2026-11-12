import { get, post } from '../ChargeCatalog/service';

export { errorMessage } from '../ChargeCatalog/feedback';
export type Relation = {
  _key: string;
  name?: string;
  order_item?: string;
  item_name?: string;
  order_term?: string;
  default_sessions?: number;
  company?: string;
  department?: string;
  is_default?: number | boolean;
  equipment_type?: string;
};
export type Treatment = {
  name: string;
  modified: string;
  rehab_treatment_code?: string;
  rehab_display_label?: string;
  rehab_category?: string;
  default_duration?: number;
  description?: string;
  rehab_catalog_disabled?: number | boolean;
  rehab_requires_therapist?: number | boolean;
  rehab_requires_equipment?: number | boolean;
  rehab_gap_minutes?: number;
  rehab_order_items?: Relation[];
  rehab_departments?: Relation[];
  rehab_equipment_types?: Relation[];
  can_edit?: boolean;
  enabled?: boolean;
};
export type Rights = {
  read_fields: string[];
  write_fields: string[];
  can_create: boolean;
  can_read_state: boolean;
  can_select_orders: boolean;
  child_read_fields: Record<string, string[]>;
  child_write_fields: Record<string, string[]>;
};
export type Context = Rights & {
  item: Treatment;
  can_edit: boolean;
  can_delete: boolean;
  native_disabled: boolean;
  hidden_links: boolean;
};
export type Link = {
  value: string;
  label: string;
  item_name?: string;
  order_term?: string;
  default_sessions?: number;
};
export const api = <T>(method: string, params?: Record<string, unknown>) =>
  get<T>('therapy_catalog', method, params);
export const mutate = (method: string, data: unknown) =>
  post('therapy_catalog', method, data);
export const links = (field: string, keyword = '') =>
  api<Link[]>('search_options', { field, keyword });
export const relationFields = [
  'rehab_order_items',
  'rehab_departments',
  'rehab_equipment_types',
] as const;
export type RelationField = (typeof relationFields)[number];
