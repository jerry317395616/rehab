import { CalendarOutlined, IdcardOutlined } from '@ant-design/icons';
import { Tabs } from 'antd';
import PatientRegistration from '../PatientRegistration';
import PatientVisits from '../PatientVisits';

type Props = {
  profiles: boolean;
  visits: boolean;
  initialTab: 'visits' | 'profiles';
  onOpenWorkstation?: (key: string) => void;
};

export default function PatientIntake({
  profiles,
  visits,
  initialTab,
  onOpenWorkstation,
}: Props) {
  const items = [
    ...(visits
      ? [
          {
            key: 'visits',
            icon: <CalendarOutlined />,
            label: '就诊登记',
            children: (
              <PatientVisits
                allowRegistration={profiles}
                onOpenWorkstation={onOpenWorkstation}
              />
            ),
          },
        ]
      : []),
    ...(profiles
      ? [
          {
            key: 'profiles',
            icon: <IdcardOutlined />,
            label: '患者档案',
            children: (
              <PatientRegistration onOpenWorkstation={onOpenWorkstation} />
            ),
          },
        ]
      : []),
  ];
  return <Tabs defaultActiveKey={initialTab} destroyOnHidden items={items} />;
}
