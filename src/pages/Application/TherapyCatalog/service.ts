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
  quantity?: number;
};
export type Treatment = {
  name: string;
  modified: string;
  rehab_treatment_code?: string;
  rehab_display_label?: string;
  rehab_category?: string;
  rehab_short_name?: string;
  rehab_search_code?: string;
  rehab_category_ref?: string;
  category_label?: string;
  category_disabled?: boolean;
  rehab_project_kind?: 'Treatment' | 'Assessment';
  rehab_assessment_template?: string;
  assessment_setup_required?: boolean;
  rehab_allow_outpatient?: number | boolean;
  rehab_allow_inpatient?: number | boolean;
  rehab_allow_bedside?: number | boolean;
  default_duration?: number;
  description?: string;
  rehab_catalog_disabled?: number | boolean;
  rehab_requires_therapist?: number | boolean;
  rehab_requires_equipment?: number | boolean;
  rehab_gap_minutes?: number;
  rehab_therapist_count?: number;
  rehab_booking_required?: number | boolean;
  rehab_equipment_count?: number;
  rehab_equipment_mode?: 'Any' | 'All';
  rehab_room_buffer?: number;
  rehab_equipment_buffer?: number;
  rehab_order_items?: Relation[];
  rehab_departments?: Relation[];
  rehab_equipment_types?: Relation[];
  can_edit?: boolean;
  enabled?: boolean;
};
export type Rights = {
  can_read_booking_rules: boolean;
  can_read_tasks: boolean;
  read_fields: string[];
  write_fields: string[];
  can_create: boolean;
  can_read_state: boolean;
  can_select_orders: boolean;
  child_read_fields: Record<string, string[]>;
  child_write_fields: Record<string, string[]>;
  can_read_categories: boolean;
  can_create_categories: boolean;
  can_select_categories: boolean;
  can_select_departments: boolean;
  can_select_companies: boolean;
  can_select_equipment_types: boolean;
  can_select_assessment_templates: boolean;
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
export const propertiesApi = <T>(
  method: string,
  params?: Record<string, unknown>,
) => get<T>('therapy_properties', method, params);
export const propertiesMutation = (method: string, data: unknown) =>
  post('therapy_properties', method, data);
export const careSettings = [
  { value: 'Outpatient', field: 'rehab_allow_outpatient', label: '门诊' },
  { value: 'Inpatient', field: 'rehab_allow_inpatient', label: '住院治疗区' },
  { value: 'Bedside', field: 'rehab_allow_bedside', label: '床旁' },
] as const;
export const relationFields = [
  'rehab_order_items',
  'rehab_departments',
  'rehab_equipment_types',
] as const;
export type RelationField = (typeof relationFields)[number];
