<!-- 功能：作为应用根组件，装配主壳布局、KeepAlive 路由视图缓存并引导拉取工作台初始运行态。 -->
<script setup lang="ts">
import { onMounted } from 'vue'
import AppShell from '@/components/AppShell.vue'
import { useWorkbenchStore } from '@/stores/workbench'

const store = useWorkbenchStore()

onMounted(() => {
  void store.bootstrap()
})
</script>

<template>
  <AppShell>
    <router-view v-slot="{ Component }">
      <KeepAlive :max="6">
        <component :is="Component" />
      </KeepAlive>
    </router-view>
  </AppShell>
</template>
