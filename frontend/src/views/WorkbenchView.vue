<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <!-- 防火监测：火险结案联与本班交班核对；突发事件：复燃接续来历核对 -->
    <FireWorkflowPanel
      v-if="isFireWorkflowModule"
      :ref="setWorkflowPanel"
      :scope="meta.key === 'fire_prevention' ? 'fire' : 'incident'"
      @use-release="onUseRelease"
      @continue-incident="onContinueIncident"
    />

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 带流转依据的动作（回执号、解除回执 id 等）先弹窗补填再提交 -->
    <div v-if="actionDialog.open" class="modal-backdrop" data-testid="action-modal">
      <form class="modal" @submit.prevent="submitActionDialog">
        <h3>{{ actionDialog.action }} · #{{ actionDialog.rowId }}</h3>
        <p class="page-desc">{{ actionDialog.hint }}</p>
        <label v-for="field in actionDialog.fields" :key="field.name" class="create-field">
          <span>{{ field.label }}<em v-if="field.required"> *</em></span>
          <input
            v-model="actionDialog.values[field.name]"
            :data-testid="`action-field-${field.name}`"
            :placeholder="field.placeholder ?? ''"
            :required="field.required"
          />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="actionDialog.open = false">取消</button>
          <button class="btn primary" data-testid="submit-action" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认执行' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { ActionFormField, EntryRow } from '@/data/types'
import FireWorkflowPanel from '@/views/FireWorkflowPanel.vue'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
let workflowPanel: { reload: () => Promise<void> } | undefined
function setWorkflowPanel(instance: unknown) {
  workflowPanel = instance as { reload: () => Promise<void> } | undefined
}
function refreshWorkflowPanel() {
  void workflowPanel?.reload()
}

const isFireWorkflowModule = computed(
  () => props.moduleKey === 'fire_prevention' || props.moduleKey === 'incident',
)

const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

type ActionDialog = {
  open: boolean
  action: string
  rowId: number
  fields: ActionFormField[]
  values: Record<string, string>
  hint: string
}

const ACTION_HINTS: Record<string, string> = {
  解除风险: '复查班组提交解除风险回执，同号重复提交会被幂等去重。',
  复燃上报: '处置班组按回执号受理复燃；断线重试请使用同一回执号，只保留一笔活动处置。',
  结案办理: '结案联必须绑定实际核对的解除风险回执，已签记录不可被后续复燃改写。',
  接续办理: '把已受理复燃的事件恢复到处置中，原解除回执与历史处置记录保留为来历。',
}

const actionDialog = ref<ActionDialog>({
  open: false,
  action: '',
  rowId: 0,
  fields: [],
  values: {},
  hint: '',
})

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

function openActionDialog(action: string, row: EntryRow, fields: ActionFormField[]) {
  actionDialog.value = {
    open: true,
    action,
    rowId: Number(row.id),
    fields,
    values: Object.fromEntries(fields.map((field) => [field.name, ''])),
    hint: ACTION_HINTS[action] ?? '请补填本次流转依据。',
  }
}

async function submitActionDialog() {
  creating.value = true
  errorMessage.value = ''
  try {
    const values: Record<string, string | number> = {}
    for (const field of actionDialog.value.fields) {
      const raw = actionDialog.value.values[field.name]?.trim()
      if (!raw) continue
      values[field.name] = field.name.endsWith('_id') ? Number(raw) : raw
    }
    const result = await applyAction(meta.key, actionDialog.value.rowId, actionDialog.value.action, values)
    if (!result.ok) throw new Error(result.message)
    actionDialog.value.open = false
    await reload()
    refreshWorkflowPanel()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  const formFields = meta.actionForms?.[action]
  if (formFields && formFields.length) {
    openActionDialog(action, row, formFields)
    return
  }
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
    refreshWorkflowPanel()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

// 防火监测页：在交班面板点「核对并结案」，自动带出解除回执 id 打开结案办理弹窗。
function onUseRelease(fireId: number, releaseId: number) {
  const row = rows.value.find((item) => Number(item.id) === fireId)
  const formFields = meta.actionForms?.['结案办理']
  if (!row || !formFields) return
  openActionDialog('结案办理', row, formFields)
  actionDialog.value.values.release_id = String(releaseId)
}

// 突发事件页：在交班面板点「接续办理 #id」，直接对该事件发起接续。
async function onContinueIncident(incidentId: number) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, incidentId, '接续办理')
    if (!result.ok) throw new Error(result.message)
    await reload()
    refreshWorkflowPanel()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '接续办理失败'
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
