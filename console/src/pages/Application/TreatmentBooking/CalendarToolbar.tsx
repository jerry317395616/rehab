import {
  CalendarOutlined,
  LeftOutlined,
  RightOutlined,
} from '@ant-design/icons';
import { Button, DatePicker, Flex, Space, Typography } from 'antd';
import dayjs from 'dayjs';

export default function CalendarToolbar({
  date,
  today,
  disabled,
  minimum,
  onChange,
  records,
}: {
  date: string;
  today: string;
  disabled: boolean;
  minimum?: string;
  onChange: (date: string) => void;
  records?: boolean;
}) {
  const current = dayjs(date);
  return (
    <Flex
      className="rehab-booking-toolbar"
      align="center"
      justify="space-between"
      gap={12}
      wrap
    >
      <Flex align="center" gap={10}>
        <span className="rehab-calendar-icon">
          <CalendarOutlined />
        </span>
        <Typography.Title level={5} style={{ margin: 0 }}>
          {records ? '预约记录' : '治疗师日程'}
        </Typography.Title>
      </Flex>
      <Flex align="center" gap={8} wrap>
        <Space.Compact>
          <Button
            aria-label="前一天"
            disabled={disabled || Boolean(minimum && date <= minimum)}
            icon={<LeftOutlined />}
            onClick={() =>
              onChange(current.subtract(1, 'day').format('YYYY-MM-DD'))
            }
          />
          <DatePicker
            value={current}
            aria-label="预约日期"
            allowClear={false}
            inputReadOnly
            disabled={disabled}
            disabledDate={
              minimum
                ? (candidate) => candidate.format('YYYY-MM-DD') < minimum
                : undefined
            }
            onChange={(value) => value && onChange(value.format('YYYY-MM-DD'))}
          />
          <Button
            aria-label="后一天"
            disabled={disabled}
            icon={<RightOutlined />}
            onClick={() => onChange(current.add(1, 'day').format('YYYY-MM-DD'))}
          />
        </Space.Compact>
        <Button disabled={disabled} onClick={() => onChange(today)}>
          今天
        </Button>
      </Flex>
    </Flex>
  );
}
