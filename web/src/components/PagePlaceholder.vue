<template>
  <n-card :title="title" bordered>
    <n-empty :description="description">
      <template #extra>
        <n-tag size="small" type="info">计划交付：{{ milestone }}</n-tag>
      </template>
    </n-empty>
  </n-card>
</template>

<script setup lang="ts">
import { NCard, NEmpty, NTag } from 'naive-ui'

defineProps<{
  title: string
  description: string
  milestone: string
}>()
</script>
