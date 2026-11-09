// Publish only Rehab routes. Starter examples remain in source.
export default [
  { path: '/user/login', layout: false, component: './user/login' },
  { path: '/session', name: '当前账号', icon: 'user', component: './Session' },
  { path: '/', redirect: '/session' },
  { path: '*', component: './exception/404' },
];
