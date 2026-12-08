import { createRouter, createWebHistory } from 'vue-router'
import MainLayout from '../layouts/MainLayout.vue'
import { useAuthStore } from '../stores/auth'
import { tr } from '../locales/tr'

/**
 * 页面路由树（路由 path 与菜单/侧栏一致）。
 * /login 为公开页；其余页面需登录（路由守卫探测会话）。
 */
const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('../views/Login.vue'),
      meta: { public: true },
    },
    {
      path: '/',
      component: MainLayout,
      children: [
        { path: '', redirect: '/overview' },
        { path: 'overview', name: 'instance-overview', component: () => import('../views/instance/Overview.vue'), meta: { title: tr.navigation.overview } },
        { path: 'instance', name: 'instance-list', component: () => import('../views/instance/List.vue'), meta: { title: tr.navigation.instances } },
        { path: 'performance/insight', name: 'performance-insight', component: () => import('../views/performance/PerformanceInsight.vue'), meta: { title: tr.navigation.insight } },
        { path: 'performance/missing-index', name: 'missing-index', component: () => import('../views/performance/MissingIndex.vue'), meta: { title: tr.navigation.missingIndexes } },
        { path: 'performance/index-usage', name: 'index-usage', component: () => import('../views/performance/IndexUsage.vue'), meta: { title: tr.navigation.indexUsage } },
        { path: 'performance/topsql', name: 'top-sql', component: () => import('../views/performance/TopSql.vue'), meta: { title: tr.navigation.topSql } },
        { path: 'performance/metrics', name: 'metrics-trend', component: () => import('../views/performance/MetricsTrend.vue'), meta: { title: tr.navigation.trends } },
        { path: 'lock/deadlocks', name: 'deadlock-list', component: () => import('../views/lock/DeadlockList.vue'), meta: { title: tr.navigation.deadlocks } },
        { path: 'lock/deadlocks/:eventId', name: 'deadlock-detail', component: () => import('../views/lock/DeadlockDetail.vue'), meta: { title: tr.navigation.deadlockDetail } },
        { path: 'lock/blocking', name: 'blocking', component: () => import('../views/lock/Blocking.vue'), meta: { title: tr.navigation.blocking } },
        { path: 'slowlog', name: 'slow-sql', component: () => import('../views/slowlog/SlowSql.vue'), meta: { title: tr.navigation.slowSql } },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  await auth.ensureChecked()

  if (to.meta.public) {
    return auth.isLoggedIn ? { path: '/' } : true
  }
  if (!auth.isLoggedIn) {
    return { path: '/login' }
  }
  return true
})

export default router
