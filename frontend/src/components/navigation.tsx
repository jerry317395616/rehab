import {
  AccountBookOutlined,
  AppstoreOutlined,
  ApartmentOutlined,
  ApiOutlined,
  AuditOutlined,
  BookOutlined,
  BranchesOutlined,
  CalendarOutlined,
  CheckCircleOutlined,
  DollarOutlined,
  FileSearchOutlined,
  HeartOutlined,
  IdcardOutlined,
  MedicineBoxOutlined,
  ReconciliationOutlined,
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
export const treatmentMenus = [
  { code: '01', name: '治疗排程', icon: <CalendarOutlined /> },
  { code: '02', name: '签到候诊', icon: <CheckCircleOutlined /> },
  { code: '03', name: '治疗工作站', icon: <MedicineBoxOutlined /> },
  { code: '04', name: '交接与异常', icon: <SwapOutlined /> },
  { code: '05', name: '护理工作站', icon: <HeartOutlined /> },
  { code: '06', name: '执行记录', icon: <FileSearchOutlined /> },
];
export const documentMenus = [
  { code: '01', name: '文书中心', icon: <BookOutlined /> },
  { code: '02', name: '签署与归档', icon: <SafetyCertificateOutlined /> },
  { code: '03', name: '质控工作台', icon: <AuditOutlined /> },
  { code: '04', name: '问题整改', icon: <ToolOutlined /> },
  { code: '05', name: '指标与规则', icon: <FileSearchOutlined /> },
];
export const specialtyMenus = [
  { code: '01', name: '中医工作站', icon: <MedicineBoxOutlined /> },
  { code: '02', name: '运动与作业治疗', icon: <HeartOutlined /> },
  { code: '03', name: '言语与吞咽康复', icon: <TeamOutlined /> },
  { code: '04', name: '老年综合评估', icon: <FileSearchOutlined /> },
  { code: '05', name: 'VR认知训练', icon: <AppstoreOutlined /> },
  { code: '06', name: '脑机接口与科研', icon: <BranchesOutlined /> },
];
export const billingMenus = [
  { code: '01', name: '计费工作台', icon: <DollarOutlined /> },
  { code: '02', name: '对账与退费', icon: <ReconciliationOutlined /> },
  { code: '03', name: '收费目录', icon: <BookOutlined /> },
  { code: '04', name: '医保规则', icon: <SafetyCertificateOutlined /> },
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
    ...(boot.capabilities.treatment_modules?.length
      ? [
          {
            path: '/04',
            name: '治疗管理',
            icon: <MedicineBoxOutlined />,
            routes: treatmentMenus
              .filter((m) => boot.capabilities.treatment_modules?.includes(m.code))
              .map((m) => ({ path: `/04/${m.code}`, name: m.name, icon: m.icon })),
          },
        ]
      : []),
    ...(boot.capabilities.specialty_modules?.length
      ? [{
          path: '/05', name: '专科与科研', icon: <MedicineBoxOutlined />,
          routes: specialtyMenus.filter((item) => boot.capabilities.specialty_modules?.includes(item.code))
            .map((item) => ({ path: `/05/${item.code}`, name: item.name, icon: item.icon })),
        }]
      : []),
    ...(boot.capabilities.document_modules?.length
      ? [
          {
            path: '/07',
            name: '文书与质控',
            icon: <BookOutlined />,
            routes: documentMenus
              .filter((m) => boot.capabilities.document_modules?.includes(m.code))
              .map((m) => ({ path: `/07/${m.code}`, name: m.name, icon: m.icon })),
          },
        ]
      : []),
    ...(boot.capabilities.billing_modules?.length
      ? [
          {
            path: '/08',
            name: '费用与医保',
            icon: <AccountBookOutlined />,
            routes: billingMenus
              .filter((m) => boot.capabilities.billing_modules?.includes(m.code))
              .map((m) => ({ path: `/08/${m.code}`, name: m.name, icon: m.icon })),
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
