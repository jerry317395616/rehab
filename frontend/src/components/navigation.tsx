import {
  ApartmentOutlined,
  ApiOutlined,
  AuditOutlined,
  BookOutlined,
  BranchesOutlined,
  HeartOutlined,
  IdcardOutlined,
  SafetyCertificateOutlined,
  SwapOutlined,
  TeamOutlined,
  ToolOutlined,
} from '@ant-design/icons';
import type { Bootstrap } from '../services/types';
import admin from '../spec/catalog.json';

export const patientMenus = [
  { code: '01', name: '患者列表', icon: <TeamOutlined /> },
  { code: '02', name: '全景档案', icon: <IdcardOutlined /> },
  { code: '03', name: '疗程管理', icon: <BranchesOutlined /> },
  { code: '04', name: '风险筛查', icon: <HeartOutlined /> },
  { code: '05', name: '临床转介', icon: <SwapOutlined /> },
];
export const clinicalMenus = [
  { code: '01', name: '康复评估', icon: <AuditOutlined /> },
  { code: '02', name: '评估报告', icon: <BookOutlined /> },
  { code: '03', name: '目标与方案', icon: <BranchesOutlined /> },
  { code: '04', name: '医嘱管理', icon: <SafetyCertificateOutlined /> },
  { code: '05', name: '临床路径', icon: <ApartmentOutlined /> },
  { code: '06', name: '多学科协作', icon: <TeamOutlined /> },
];
const icons = [
  <ApartmentOutlined key="ApartmentOutlined" />,
  <SafetyCertificateOutlined key="SafetyCertificateOutlined" />,
  <BookOutlined key="BookOutlined" />,
  <BranchesOutlined key="BranchesOutlined" />,
  <ApiOutlined key="ApiOutlined" />,
  <AuditOutlined key="AuditOutlined" />,
  <ToolOutlined key="ToolOutlined" />,
];
export function navigation(boot: Bootstrap) {
  return [
    ...(boot.capabilities.patient_modules?.length
      ? [
          {
            path: '/02',
            name: '患者中心',
            icon: <TeamOutlined />,
            routes: patientMenus
              .filter((m) => boot.capabilities.patient_modules?.includes(m.code))
              .map((m) => ({ path: `/02/${m.code}`, name: m.name, icon: m.icon })),
          },
        ]
      : []),
    ...(boot.capabilities.clinical_modules?.length
      ? [
          {
            path: '/03',
            name: '诊疗与评估',
            icon: <AuditOutlined />,
            routes: clinicalMenus
              .filter((m) => boot.capabilities.clinical_modules?.includes(m.code))
              .map((m) => ({ path: `/03/${m.code}`, name: m.name, icon: m.icon })),
          },
        ]
      : []),
    ...(boot.capabilities.modules.length
      ? [
          {
            path: '/12',
            name: '系统管理',
            icon: <ToolOutlined />,
            routes: admin
              .filter((m) => boot.capabilities.modules.includes(m.module))
              .map((m) => ({
                path: `/12/${m.module}`,
                name: m.title,
                icon: icons[admin.findIndex((x) => x.module === m.module)],
              })),
          },
        ]
      : []),
  ];
}
