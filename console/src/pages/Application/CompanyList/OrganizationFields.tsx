import {
  BankOutlined,
  ContactsOutlined,
  WalletOutlined,
} from '@ant-design/icons';
import {
  ProCard,
  ProDescriptions,
  ProFormRadio,
  ProFormSelect,
  ProFormText,
} from '@ant-design/pro-components';
import FormSectionNav from '../FormSectionNav';
import styles from './Organization.module.css';
import {
  type CompanyField,
  type CompanyValues,
  searchCompanyOptions,
} from './service';

const labels: Record<CompanyField, string> = {
  company_name: '机构名称',
  abbr: '机构简称',
  is_group: '机构类型',
  parent_company: '上级机构',
  country: '国家/地区',
  default_currency: '默认币种',
  tax_id: '税号',
  valuation_method: '默认库存计价方式',
  phone_no: '联系电话',
  email: '电子邮箱',
  website: '机构网站',
};
const groups = [
  {
    title: '基本资料',
    icon: <BankOutlined />,
    fields: ['company_name', 'abbr', 'is_group', 'parent_company', 'country'],
  },
  {
    title: '财务设置',
    icon: <WalletOutlined />,
    fields: ['default_currency', 'valuation_method', 'tax_id'],
  },
  {
    title: '联系方式',
    icon: <ContactsOutlined />,
    fields: ['phone_no', 'email', 'website'],
  },
] as const;
const valuations: Record<string, string> = {
  FIFO: '先进先出',
  'Moving Average': '移动加权平均',
  LIFO: '后进先出',
};

export default function OrganizationFields({
  visible,
  writable,
  creating,
  view,
  company,
  values,
  methods,
}: {
  visible: CompanyField[];
  writable: CompanyField[];
  creating: boolean;
  view: boolean;
  company?: string;
  values?: CompanyValues;
  methods: string[];
}) {
  function formField(field: CompanyField) {
    const label = labels[field];
    const disabled = !writable.includes(field);
    if (field === 'is_group')
      return (
        <ProFormRadio.Group
          key={field}
          name={field}
          label={label}
          disabled={disabled}
          radioType="button"
          fieldProps={{ 'aria-label': label }}
          options={[
            { value: 0, label: '普通机构' },
            { value: 1, label: '集团机构' },
          ]}
        />
      );
    if (
      field === 'parent_company' ||
      field === 'country' ||
      field === 'default_currency'
    )
      return (
        <ProFormSelect
          key={field}
          name={field}
          label={label}
          disabled={disabled}
          rules={
            field === 'parent_company'
              ? []
              : [{ required: true, message: `请选择${label}` }]
          }
          placeholder={
            field === 'parent_company'
              ? '选择上级集团（可选）'
              : `请选择${label}`
          }
          showSearch
          debounceTime={300}
          params={{ company, field }}
          request={async ({ keyWords }) =>
            searchCompanyOptions(field, keyWords || '', company)
          }
          fieldProps={{
            'aria-label': label,
            allowClear: field === 'parent_company',
            filterOption: false,
            virtual: false,
          }}
        />
      );
    if (field === 'valuation_method')
      return (
        <ProFormSelect
          key={field}
          name={field}
          label={label}
          disabled={disabled}
          allowClear={false}
          fieldProps={{ 'aria-label': label }}
          options={methods.map((value) => ({
            value,
            label: valuations[value] || value,
          }))}
          rules={[{ required: true, message: '请选择计价方式' }]}
        />
      );
    return (
      <ProFormText
        key={field}
        name={field}
        label={label}
        disabled={disabled}
        placeholder={`请输入${label}`}
        rules={
          creating && (field === 'company_name' || field === 'abbr')
            ? [{ required: true, whitespace: true, message: `请输入${label}` }]
            : field === 'email'
              ? [{ type: 'email', message: '请输入有效邮箱' }]
              : []
        }
        extra={
          creating && field === 'abbr'
            ? '用于关联资料编号，创建后不可修改。'
            : undefined
        }
        fieldProps={{ 'aria-label': label, maxLength: 140 }}
      />
    );
  }
  return (
    <div className={styles.sections}>
      {!view && (
        <FormSectionNav
          sections={groups
            .filter((group) =>
              group.fields.some((field) => visible.includes(field)),
            )
            .map((group) => group.title)}
        />
      )}
      {groups.map((group) => {
        const fields = group.fields.filter((field) => visible.includes(field));
        if (!fields.length) return null;
        return (
          <ProCard
            key={group.title}
            data-form-section={group.title}
            tabIndex={-1}
            className={styles.section}
            title={
              <h3 className={styles.sectionTitle}>
                <span aria-hidden="true">{group.icon}</span>
                {group.title}
              </h3>
            }
          >
            {view ? (
              <ProDescriptions<CompanyValues>
                column={{ xs: 1, sm: 2 }}
                size="small"
                dataSource={values}
                columns={fields.map((field) => ({
                  title: labels[field],
                  dataIndex: field,
                  render: () =>
                    field === 'is_group'
                      ? values?.is_group
                        ? '集团机构'
                        : '普通机构'
                      : field === 'valuation_method'
                        ? valuations[values?.valuation_method || ''] ||
                          values?.valuation_method ||
                          '—'
                        : values?.[field] || '—',
                }))}
              />
            ) : (
              <div className={styles.formGrid}>{fields.map(formField)}</div>
            )}
          </ProCard>
        );
      })}
    </div>
  );
}
