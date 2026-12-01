import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
  values: Record<string, string | number> = {},
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, values }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// --- 跨模块联动 API ---

export async function loadCrossDashboard(): Promise<any> {
  const response = await request('/api/cross/dashboard')
  if (!response.ok) throw new Error('跨模块看板读取失败')
  return await response.json()
}

export async function loadRouteObservations(routeId: number): Promise<any> {
  const response = await request(`/api/cross/route/${routeId}/observations`)
  if (!response.ok) throw new Error('路线关联观测加载失败')
  return await response.json()
}

export async function loadRouteIllegalClues(routeId: number): Promise<any> {
  const response = await request(`/api/cross/route/${routeId}/illegal-clues`)
  if (!response.ok) throw new Error('路线关联线索加载失败')
  return await response.json()
}

export async function loadReportSummary(reportId: number): Promise<any> {
  const response = await request(`/api/cross/report/${reportId}/summary`)
  if (!response.ok) throw new Error('报告汇总加载失败')
  return await response.json()
}

// --- 火险结案工作流 API（防火监测 × 突发事件）---

export type HandoffView = {
  ok: boolean
  items: Array<{
    fire_id: number
    监测区域: string
    监测人员: string
    fire_status: string
    handoff_status: string
    patrol_required: boolean
    next_action: string
    release_receipts: Array<{ id: number; receipt_no: string; round: number }>
    reburn_receipts: Array<{
      id: number
      receipt_no: string
      active: boolean
      duplicate_submissions: number
      incident_id: number
    }>
    closure_ticket: { id: number; ticket_no: string; release_receipt_no: string } | null
  }>
  summary: {
    patrol_areas: number
    patrol_pending: number
    release_receipts: number
    reburn_receipts: number
    active_reburns: number
    closure_tickets: number
    site_cleared: boolean
  }
}

export async function loadFireHandoff(): Promise<HandoffView> {
  const response = await request('/api/fire-workflow/handoff')
  if (!response.ok) throw new Error('防火交班视图加载失败')
  return await response.json()
}

export async function loadFireReceipts(fireId: number): Promise<any> {
  const response = await request(`/api/fire-workflow/fire/${fireId}/receipts`)
  if (!response.ok) throw new Error('火险回执加载失败')
  return await response.json()
}

export async function loadFireTickets(fireId: number): Promise<any> {
  const response = await request(`/api/fire-workflow/fire/${fireId}/tickets`)
  if (!response.ok) throw new Error('火险结案联加载失败')
  return await response.json()
}
