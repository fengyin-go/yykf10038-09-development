<template>
  <section class="fire-panel" data-testid="fire-workflow-panel">
    <header class="fire-panel-head">
      <div>
        <h3>{{ scope === 'fire' ? '火险结案联 · 本班交班核对' : '复燃接续 · 来历核对' }}</h3>
        <p class="page-desc">
          {{
            scope === 'fire'
              ? '从本班巡查列表打开火险结案联，核对解除风险回执后决定本轮还需留下哪项巡查。'
              : '已受理的复燃上报都落在一笔可继续处置的事件上，接续办理保留原解除与处置来历。'
          }}
        </p>
      </div>
      <button class="btn ghost" type="button" data-testid="fire-refresh" @click="reload">刷新</button>
    </header>

    <div v-if="loading" class="loading">加载交班数据…</div>
    <div v-else-if="errorMessage" class="error-text">{{ errorMessage }}</div>
    <template v-else>
      <div class="stat-row">
        <article class="stat-card">
          <span class="stat-label">待巡查事项</span>
          <strong class="stat-value" data-testid="handoff-pending">{{ handoff.summary.patrol_pending }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">活动复燃</span>
          <strong class="stat-value" data-testid="handoff-reburn">{{ handoff.summary.active_reburns }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">已签结案联</span>
          <strong class="stat-value">{{ handoff.summary.closure_tickets }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">现场是否已无待巡查</span>
          <strong class="stat-value" :class="handoff.summary.site_cleared ? 'trend-ok' : 'trend-warn'">
            {{ handoff.summary.site_cleared ? '是' : '否（需留项）' }}
          </strong>
        </article>
      </div>

      <table class="data-table">
        <thead>
          <tr>
            <th>监测区域</th>
            <th>防火状态</th>
            <th>交班结论</th>
            <th>解除风险回执</th>
            <th>复燃回执（受理/重复）</th>
            <th>火险结案联</th>
            <th>下一班动作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in handoff.items" :key="item.fire_id" :data-testid="`handoff-row-${item.fire_id}`">
            <td>{{ item.监测区域 }}</td>
            <td>{{ item.fire_status }}</td>
            <td>
              <span :class="['handoff-badge', item.patrol_required ? 'badge-warn' : 'badge-ok']">
                {{ item.handoff_status }}
              </span>
            </td>
            <td>
              <div v-for="r in item.release_receipts" :key="r.id" class="receipt-line">
                <code>{{ r.receipt_no }}</code>
                <span class="round-tag">第{{ r.round }}轮</span>
                <button
                  v-if="scope === 'fire'"
                  class="link"
                  type="button"
                  :data-testid="`use-release-${r.id}`"
                  @click="$emit('use-release', item.fire_id, r.id)"
                >
                  核对并结案
                </button>
              </div>
              <span v-if="!item.release_receipts.length" class="muted">—</span>
            </td>
            <td>
              <div v-for="r in item.reburn_receipts" :key="r.id" class="receipt-line">
                <code>{{ r.receipt_no }}</code>
                <span :class="['round-tag', r.active ? 'tag-active' : '']">
                  {{ r.active ? '活动处置' : '已平息' }}
                </span>
                <span v-if="r.duplicate_submissions" class="dup-tag">重复×{{ r.duplicate_submissions }}</span>
                <button
                  v-if="scope === 'incident' && r.incident_id"
                  class="link"
                  type="button"
                  :data-testid="`continue-incident-${r.incident_id}`"
                  @click="$emit('continue-incident', r.incident_id)"
                >
                  接续办理 #{{ r.incident_id }}
                </button>
              </div>
              <span v-if="!item.reburn_receipts.length" class="muted">—</span>
            </td>
            <td>
              <template v-if="item.closure_ticket">
                <code>{{ item.closure_ticket.ticket_no }}</code>
                <div class="muted small">绑定 {{ item.closure_ticket.release_receipt_no }}</div>
              </template>
              <span v-else class="muted">未签发</span>
            </td>
            <td>{{ item.next_action }}</td>
          </tr>
        </tbody>
      </table>
    </template>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { loadFireHandoff } from '@/api/backend-service'
import type { HandoffView } from '@/api/backend-service'

const props = defineProps<{ scope: 'fire' | 'incident' }>()
defineEmits<{
  (event: 'use-release', fireId: number, releaseId: number): void
  (event: 'continue-incident', incidentId: number): void
}>()

const loading = ref(true)
const errorMessage = ref('')
const handoff = ref<HandoffView>({
  ok: false,
  items: [],
  summary: {
    patrol_areas: 0,
    patrol_pending: 0,
    release_receipts: 0,
    reburn_receipts: 0,
    active_reburns: 0,
    closure_tickets: 0,
    site_cleared: false,
  },
})

async function reload() {
  loading.value = true
  errorMessage.value = ''
  try {
    handoff.value = await loadFireHandoff()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '交班数据加载失败'
  } finally {
    loading.value = false
  }
}

defineExpose({ reload })
onMounted(reload)
</script>
