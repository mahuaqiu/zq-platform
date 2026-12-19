<script lang="ts" setup>
import { ref, watch } from 'vue';
import { useRoute } from 'vue-router';

import { Page } from '@vben/common-ui';

import { ElTabPane, ElTabs } from 'element-plus';

import AllReportsView from './components/AllReportsView.vue';
import DailyReportView from './components/DailyReportView.vue';

defineOptions({ name: 'TestReportListPage' });

const route = useRoute();
const activeTab = ref(route.query.tab === 'all' ? 'all' : 'daily');

// 页签按 path 共用，同一个页面实例会带着新的 ?tab= 回来（详情页"返回日报"），当前 Tab 跟着路由走
watch(
  () => route.query.tab,
  (tab) => {
    if (route.path !== '/test-report/list') return;
    if ((tab === 'daily' || tab === 'all') && tab !== activeTab.value) {
      activeTab.value = tab;
    }
  },
);
</script>

<template>
  <Page auto-content-height>
    <ElTabs v-model="activeTab" class="report-tabs">
      <ElTabPane name="daily">
        <template #label>📋 日报</template>
        <DailyReportView />
      </ElTabPane>
      <ElTabPane label="全部报告" name="all">
        <AllReportsView />
      </ElTabPane>
    </ElTabs>
  </Page>
</template>

<style scoped>
.report-tabs {
  height: 100%;
}

.report-tabs :deep(.el-tabs__content) {
  height: calc(100% - 55px);
  overflow: auto;
}
</style>
