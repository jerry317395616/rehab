import {
  AccountBookOutlined,
  ApartmentOutlined,
  ApiOutlined,
  AppstoreOutlined,
  AuditOutlined,
  BellOutlined,
  BookOutlined,
  BranchesOutlined,
  CalendarOutlined,
  CheckCircleOutlined,
  DashboardOutlined,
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
import type { ReactNode } from 'react';
import type { Bootstrap } from '../services/types';
import admin from '../spec/catalog.json';

export const workbenchMenus = [
  { code: '01', name: '我的工作台', icon: <CalendarOutlined /> },
  { code: '02', name: '科室工作台', icon: <DashboardOutlined /> },
  { code: '03', name: '消息中心', icon: <BellOutlined /> },
];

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
export const operationsMenus = [
  { code: '01', name: '运营分析', icon: <AuditOutlined /> },
  { code: '02', name: '工作量与绩效', icon: <TeamOutlined /> },
  { code: '03', name: '报表中心', icon: <FileSearchOutlined /> },
  { code: '04', name: '学科运营', icon: <ApartmentOutlined /> },
];
export const equipmentMenus = [
  { code: '01', name: '设备台账', icon: <BookOutlined /> },
  { code: '02', name: '设备运维', icon: <ToolOutlined /> },
  { code: '03', name: '设备接入', icon: <ApiOutlined /> },
];
const patientServiceLinks = [
  { name: '随访管理', page: 'rehab-followups', icon: <CalendarOutlined /> },
  { name: '随访题库', page: 'rehab-followup-bank', icon: <BookOutlined /> },
  { name: '家庭训练', page: 'rehab-menu-guide', route: 'v3-06-02', icon: <HeartOutlined /> },
  { name: '宣教管理', page: 'rehab-menu-guide', route: 'v3-06-03', icon: <BookOutlined /> },
  { name: '服务与授权', page: 'rehab-patient-services', icon: <SafetyCertificateOutlined /> },
];
const knowledgeLinks = [
  { name: '量表管理', page: 'rehab-assessment-library', icon: <AuditOutlined /> },
  { name: '诊疗模板', page: 'rehab-menu-guide', route: 'v3-11-02', icon: <FileSearchOutlined /> },
  { name: '专业知识库', page: 'rehab-knowledge', icon: <BookOutlined /> },
  { name: 'AI辅助', page: 'rehab-assistant', icon: <AppstoreOutlined /> },
];

export function navigationHref(path: string) {
  return path.startsWith('/desk/') ? path : '/rehab' + path;
}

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
  const teamManagement = boot.capabilities.team_management ?? boot.capabilities.modules.includes('01');
  const teamRoute = { path: '/12/08', name: '治疗组管理', icon: <TeamOutlined />, code: '08' };
  const adminRoutes = admin
    .map((m, index) => ({ path: `/12/${m.module}`, name: m.title, icon: icons[index], code: m.module }))
    .filter((m) => boot.capabilities.modules.includes(m.code));
  const adminChildren = teamManagement
    ? adminRoutes[0]?.code === '01'
      ? [adminRoutes[0], teamRoute, ...adminRoutes.slice(1)]
      : [teamRoute, ...adminRoutes]
    : adminRoutes;
  if (boot.capabilities.order_item_management)
    adminChildren.push({ path: '/12/09', name: '医嘱项目管理', icon: <FileSearchOutlined />, code: '09' });
  if (boot.capabilities.therapy_item_management)
    adminChildren.push({ path: '/12/10', name: '治疗项目管理', icon: <MedicineBoxOutlined />, code: '10' });
  if (boot.capabilities.clinical_template_management)
    adminChildren.push({ path: '/12/11', name: '专项字段模板', icon: <FileSearchOutlined />, code: '11' });
  if (boot.capabilities.acupoint_dictionary_management)
    adminChildren.push({ path: '/12/12', name: '穴位字典', icon: <BookOutlined />, code: '12' });
  if (boot.capabilities.staff_project_management)
    adminChildren.push({ path: '/12/13', name: '人员项目对照', icon: <TeamOutlined />, code: '13' });
  if (boot.capabilities.medical_template_management)
    adminChildren.push({ path: '/12/14', name: '病历模板管理', icon: <FileSearchOutlined />, code: '14' });
  if (boot.capabilities.roster_plan_management)
    adminChildren.push({ path: '/12/15', name: '排班计划管理', icon: <CalendarOutlined />, code: '15' });
  if (boot.capabilities.roster_detail_management)
    adminChildren.push({ path: '/12/16', name: '排班明细管理', icon: <SwapOutlined />, code: '16' });
  if (boot.capabilities.optimization_rule_management)
    adminChildren.push({ path: '/12/17', name: '智能排程规则', icon: <BranchesOutlined />, code: '17' });
  const deskGroup = (path: string, name: string, icon: ReactNode, entries: typeof patientServiceLinks) => {
    const routes = entries
      .filter((entry) => boot.capabilities.desk_pages?.includes(entry.page))
      .map((entry) => ({
        name: entry.name,
        path: '/desk/' + entry.page + (entry.route ? '/' + entry.route : ''),
        icon: entry.icon,
      }))
      .filter(
        (entry) =>
          !boot.capabilities.visible_desk_paths || boot.capabilities.visible_desk_paths.includes(entry.path),
      )
      .map((entry) => ({
        ...entry,
        path:
          (
            {
              '/desk/rehab-followups': '/06/01',
              '/desk/rehab-followup-bank': '/06/05',
              '/desk/rehab-menu-guide/v3-06-02': '/06/02',
              '/desk/rehab-menu-guide/v3-06-03': '/06/03',
              '/desk/rehab-menu-guide/v3-11-02': '/11/02',
              '/desk/rehab-knowledge': '/11/03',
            } as Record<string, string>
          )[entry.path] || entry.path,
      }));
    return routes.length ? [{ path, name, icon, routes }] : [];
  };
  return [
    ...(boot.capabilities.workbench_modules?.length
      ? [
          {
            path: '/01',
            name: '工作台',
            icon: <DashboardOutlined />,
            routes: workbenchMenus
              .filter((m) => boot.capabilities.workbench_modules?.includes(m.code))
              .map((m) => ({ path: '/01/' + m.code, name: m.name, icon: m.icon })),
          },
        ]
      : []),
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
      ? [
          {
            path: '/05',
            name: '专科与科研',
            icon: <MedicineBoxOutlined />,
            routes: specialtyMenus
              .filter((item) => boot.capabilities.specialty_modules?.includes(item.code))
              .map((item) => ({ path: `/05/${item.code}`, name: item.name, icon: item.icon })),
          },
        ]
      : []),
    ...deskGroup('/06', '患者服务', <HeartOutlined />, patientServiceLinks),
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
    ...[
      {
        prefix: '09',
        name: '科室运营',
        icon: <AuditOutlined />,
        menus: operationsMenus,
        allowed: boot.capabilities.operations_modules,
      },
      {
        prefix: '10',
        name: '设备管理',
        icon: <ToolOutlined />,
        menus: equipmentMenus,
        allowed: boot.capabilities.equipment_modules,
      },
    ]
      .filter((group) => group.allowed?.length)
      .map((group) => ({
        path: '/' + group.prefix,
        name: group.name,
        icon: group.icon,
        routes: group.menus
          .filter((menu) => group.allowed?.includes(menu.code))
          .map((menu) => ({ path: '/' + group.prefix + '/' + menu.code, name: menu.name, icon: menu.icon })),
      })),
    ...deskGroup('/11', '知识与模板', <BookOutlined />, knowledgeLinks),
    ...(adminChildren.length
      ? [
          {
            path: '/12',
            name: '系统管理',
            icon: <ToolOutlined />,
            routes: adminChildren,
          },
        ]
      : []),
  ];
}
