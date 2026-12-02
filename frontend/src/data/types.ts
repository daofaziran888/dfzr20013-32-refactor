/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean | Record<string, unknown> | unknown[] | null
}

export type FieldDef = {
  key: string
  label: string
  required: boolean
  base_required: boolean
  rule_controlled: boolean
  placeholder?: string
  help?: string
  readonly?: boolean
}

export type EntryRule = {
  version: string
  name: string
  effective_at: string
  require_unload_area: boolean
  required_area: string | null
  required_fields: string[]
  published_by: string
  note?: string
  published_at?: string
}

export type EntryDefinition = {
  module: string
  fields: FieldDef[]
  required_fields: string[]
  base_required_fields: string[]
  rule: EntryRule | null
}

export type RuleVerdict = {
  module: string
  entry_id: number
  accept_no: string | null
  as_of: string
  basis: 'continuation_permit' | 'legacy_original' | 'current_rule' | string
  can_enter: boolean
  block_reason: string
  summary: string
  missing_fields: string[]
  baseline_missing: string[]
  dynamic_missing: string[]
  supplement_fields: string[]
  required_area: string | null
  area_value: string
  current_rule: EntryRule
  accepted_rule: EntryRule | null
  applicable_rule: EntryRule
  permit: ContinuationPermit | null
  warnings: string[]
}

export type ContinuationPermit = {
  permit_no: string
  accept_no: string
  entry_id: number | null
  rule_version: string
  reason: string
  issued_by: string
  issued_at: string
  status: string
}

export type AcceptanceRegistration = {
  id: number
  status: string
  车号: string
  车辆型号: string
  司机安排: string
  卸车区: string
  受理时间: string
  rule_version: string
  continuation_permit: string | null
  idempotency_key: string
}

export type AcceptanceReconciliation = {
  accept_no: string
  found: boolean
  vehicle_count: number
  plate_numbers: string[]
  permit_count: number
  permits: ContinuationPermit[]
  registrations: AcceptanceRegistration[]
  verdict: RuleVerdict | null
}

export type RegistrationReceipt = {
  accept_no: string | null
  entry_id: number
  module: string
  entity: string
  registered_at: string | null
  rule_version: string
  rule_name: string
  rule_effective_at: string
  required_fields_at_registration: string[]
  replay?: boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
  /** 接入场地进场规则协作面板（场地面审发布 / 婚车调度消费）。 */
  entryRule?: 'publisher' | 'consumer'
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
  verdict?: RuleVerdict | null
  receipt?: RegistrationReceipt | null
  rule?: EntryRule | null
  replay?: boolean
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
