import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  AcceptanceReconciliation,
  ActionResult,
  ContinuationPermit,
  EntryDefinition,
  EntryRule,
  RuleVerdict,
  PageResult,
  OverviewResult,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: PageResult['items'] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export type CreateEntryOptions = {
  idempotencyKey?: string
  acceptNo?: string
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
  options: CreateEntryOptions = {},
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({
      values,
      idempotency_key: options.idempotencyKey ?? null,
      accept_no: options.acceptNo ?? null,
    }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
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

// -- 场地进场规则：页面与 API 共用的字段定义 -------------------------------

export async function getEntryDefinition(moduleKey: string): Promise<EntryDefinition> {
  const response = await request(`/api/entry/definition/${moduleKey}`)
  if (!response.ok) throw new Error('登记字段定义读取失败')
  return await response.json()
}

export async function listEntryRules(): Promise<{
  items: EntryRule[]
  current: EntryRule
  switch_at: string
  now: string
}> {
  const response = await request('/api/entry/rules')
  if (!response.ok) throw new Error('场地规则读取失败')
  return await response.json()
}

export async function publishEntryRule(payload: {
  require_unload_area: boolean
  required_area?: string | null
  effective_at?: string | null
  name?: string | null
  note?: string | null
  actor?: string
}): Promise<{ ok: boolean; message: string; rule: EntryRule; items: EntryRule[] }> {
  const response = await request('/api/entry/rules', {
    method: 'POST',
    body: JSON.stringify({ actor: '场地方', ...payload }),
  })
  return await response.json()
}

export async function issueContinuationPermit(
  acceptNo: string,
  reason: string,
): Promise<{ ok: boolean; message: string; permit: ContinuationPermit }> {
  const response = await request('/api/entry/permits', {
    method: 'POST',
    body: JSON.stringify({ accept_no: acceptNo, reason, actor: '场地方' }),
  })
  return await response.json()
}

export async function getAcceptanceReconciliation(
  acceptNo: string,
): Promise<AcceptanceReconciliation> {
  const response = await request(`/api/entry/acceptance/${encodeURIComponent(acceptNo)}`)
  if (!response.ok) throw new Error('受理号恢复查询失败')
  return await response.json()
}

export async function getTransportVerdict(
  entryId: number,
  asOf?: string,
): Promise<RuleVerdict> {
  const query = asOf ? `?as_of=${encodeURIComponent(asOf)}` : ''
  const response = await request(`/api/entry/verdict/transport/${entryId}${query}`)
  if (!response.ok) throw new Error('场地规则判定读取失败')
  return await response.json()
}

export async function supplementUnloadArea(
  entryId: number,
  area: string,
  note = '',
): Promise<ActionResult> {
  const response = await request(`/api/transport/${entryId}/supplement-area`, {
    method: 'POST',
    body: JSON.stringify({ area, note, actor: '司机' }),
  })
  return await response.json()
}
