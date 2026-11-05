import { defineConfig } from '@umijs/max';

export default defineConfig({
  base: '/rehab/',
  publicPath: '/assets/rehab/frontend/',
  history: { type: 'browser' },
  hash: true,
  routes: [
    { path: '/', redirect: '/02/01' },
    { path: '/02/:menu', component: '@/pages/PatientCenter' },
    { path: '/03/:menu', component: '@/pages/ClinicalCenter' },
    { path: '/12/:menu', component: '@/pages/Admin' },
    { path: '*', component: '@/pages/NotFound' },
  ],
  title: '康复诊疗平台',
  favicons: ['/assets/rehab/images/rehab.svg'],
  antd: {},
  access: {},
  initialState: {},
  model: {},
  request: {},
  npmClient: 'npm',
  esbuildMinifyIIFE: true,
  targets: { chrome: 110, edge: 110 },
  metas: [{ name: 'viewport', content: 'width=device-width, initial-scale=1' }],
  devtool: false,
});
