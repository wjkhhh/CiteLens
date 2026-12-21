<!-- 功能：作为应用根组件，装配主壳布局并引导拉取工作台初始运行态。 -->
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
    <router-view />
  </AppShell>
</template>
