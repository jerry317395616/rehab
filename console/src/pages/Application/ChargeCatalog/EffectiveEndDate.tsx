import { ProFormDatePicker } from '@ant-design/pro-components';
import type { FormInstance } from 'antd';
import dayjs, { type ConfigType } from 'dayjs';

export default function EffectiveEndDate({ disabled }: { disabled?: boolean }) {
  return (
    <ProFormDatePicker
      name="valid_upto"
      label="截止日期"
      placeholder="可留空，长期有效"
      disabled={disabled}
      dependencies={['valid_from']}
      rules={[
        ({ getFieldValue }: FormInstance) => ({
          validator: async (_: unknown, value: ConfigType) => {
            const start = getFieldValue('valid_from');
            if (start && value && dayjs(value).isBefore(dayjs(start), 'day')) {
              throw new Error('截止日期须与生效日期相同或更晚');
            }
          },
        }),
      ]}
    />
  );
}
