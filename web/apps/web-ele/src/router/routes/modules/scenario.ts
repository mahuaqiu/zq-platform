import type { RouteRecordRaw } from 'vue-router';

const routes: RouteRecordRaw[] = [
  {
    path: '/scenario/list',
    name: 'ScenarioList',
    component: () => import('#/views/scenario/list.vue'),
    meta: { title: '场景列表', hideInMenu: true, keepAlive: true },
  },
  {
    path: '/scenario/record/:id',
    name: 'ScenarioRecord',
    component: () => import('#/views/scenario/record.vue'),
    meta: { title: '录制工作台', hideInMenu: true },
  },
  {
    path: '/scenario/edit/:id',
    name: 'ScenarioEdit',
    component: () => import('#/views/scenario/edit.vue'),
    meta: { title: '场景编辑', hideInMenu: true },
  },
  {
    path: '/scenario/atoms',
    name: 'ScenarioAtoms',
    component: () => import('#/views/scenario/atoms.vue'),
    meta: { title: '原子方法', hideInMenu: true },
  },
];

export default routes;
