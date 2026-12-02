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

    <!-- 登记回执 / 操作结果横幅：沿用登记动作原回执，补出受理号与规则版本 -->
    <div v-if="notice" class="notice-banner" :class="notice.kind" data-testid="notice-banner"
         role="status">
      <div class="notice-body">
        <p class="notice-message">{{ notice.message }}</p>
        <p v-if="notice.acceptNo" class="notice-receipt" data-testid="receipt-accept-no">
          受理号：<b>{{ notice.acceptNo }}</b>
          <span v-if="notice.ruleVersion">｜所用场地规则：<b>{{ notice.ruleVersion }}</b></span>
        </p>
      </div>
      <button class="link notice-close" type="button" aria-label="关闭提示" @click="notice = null">×</button>
    </div>

    <!-- 场地规则协作面板：场地方发布 / 婚车调度消费与恢复对账 -->
    <EntryRulePanel
      v-if="meta.entryRule"
      :key="meta.key"
      :mode="meta.entryRule"
      :refresh-key="panelRefreshKey"
      @supplement="openSupplementById"
      @changed="onRuleChanged"
    />

    <!-- 排车确认 / 进场判定的规则判定结果 -->
    <div v-if="verdictNotice" class="verdict-panel" data-testid="verdict-panel">
      <div class="verdict-panel-head">
        <h3>场地规则判定 · 记录 #{{ verdictNotice.rowId }}</h3>
        <button class="link" type="button" aria-label="关闭判定" @click="verdictNotice = null">×</button>
      </div>
      <p class="verdict-panel-summary" :class="verdictNotice.verdict.can_enter ? 'ok-text' : 'error-text'"
         data-testid="verdict-summary">
        {{ verdictNotice.message }}
      </p>
      <dl class="verdict-grid">
        <div><dt>判定时刻</dt><dd>{{ formatTime(verdictNotice.verdict.as_of) }}</dd></div>
        <div><dt>判定依据</dt><dd>{{ basisLabel(verdictNotice.verdict.basis) }}</dd></div>
        <div><dt>登记时规则</dt><dd>{{ verdictNotice.verdict.accepted_rule?.version ?? '—' }}</dd></div>
        <div><dt>当前规则</dt><dd>{{ verdictNotice.verdict.current_rule.version }}</dd></div>
        <div>
          <dt>指定区域</dt>
          <dd>{{ verdictNotice.verdict.required_area || '—' }}</dd>
        </div>
        <div>
          <dt>缺失项</dt>
          <dd>{{ verdictNotice.verdict.missing_fields.join('、') || '无' }}</dd>
        </div>
      </dl>
      <p v-if="verdictNotice.verdict.permit" class="verdict-permit">
        续办许可：{{ verdictNotice.verdict.permit.permit_no }}（{{ verdictNotice.verdict.permit.rule_version }}）
      </p>
      <div class="page-actions">
        <button
          v-if="!verdictNotice.verdict.can_enter && verdictNotice.verdict.supplement_fields.length"
          class="btn primary" type="button" data-testid="verdict-supplement-btn"
          @click="openSupplementById(verdictNotice.rowId)"
        >
          补报{{ verdictNotice.verdict.supplement_fields.join('、') }}
        </button>
        <button class="btn" type="button" @click="verdictNotice = null">关闭</button>
      </div>
    </div>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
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
            <template v-if="meta.key === 'transport'">
              <button class="link" type="button" :data-testid="`verdict-${row.id}`"
                      @click="showRowVerdict(row)">进场判定</button>
              <button class="link" type="button" :data-testid="`supplement-area-${row.id}`"
                      @click="openSupplement(row)">补报卸车区</button>
            </template>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <div v-if="createRuleHint" class="create-rule-hint" data-testid="create-rule-hint">
          {{ createRuleHint }}
        </div>
        <label v-for="field in formFields" :key="field.key" class="create-field">
          <span>
            {{ field.label }}
            <em v-if="field.required" class="required-mark">*必填</em>
            <small v-if="field.help" class="field-help">{{ field.help }}</small>
          </span>
          <input
            v-model="createValues[field.key]"
            :data-testid="`create-${field.key}`"
            :required="field.required"
            :readonly="field.readonly"
            :placeholder="field.placeholder"
          />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
        <p v-if="createError" class="error-text modal-error" data-testid="create-error">{{ createError }}</p>
      </form>
    </div>

    <div v-if="showSupplement" class="modal-backdrop" data-testid="supplement-modal">
      <form class="modal" @submit.prevent="submitSupplement">
        <h3>司机补报卸车区 · 车辆 #{{ supplementTarget?.id }}</h3>
        <p class="modal-hint">
          补报只更新该车的卸车区信息，保留原受理号与登记时所用规则版本；规则版本只能由场地方更新。
        </p>
        <label class="create-field">
          <span>卸车区<em class="required-mark">*必填</em></span>
          <input v-model="supplementArea" data-testid="supplement-area-input" required
                 :placeholder="supplementPlaceholder" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showSupplement = false">取消</button>
          <button class="btn primary" data-testid="supplement-submit" type="submit" :disabled="supplementing">
            {{ supplementing ? '提交中…' : '提交补报' }}
          </button>
        </div>
        <p v-if="supplementError" class="error-text modal-error" data-testid="supplement-error">{{ supplementError }}</p>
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

import EntryRulePanel from '@/components/EntryRulePanel.vue'
import {
  createEntry,
  downloadEntries,
  getEntryDefinition,
  getTransportVerdict,
  listEntries,
  moduleMeta,
  runAction as applyAction,
  supplementUnloadArea,
} from '@/api/backend-service'
import type {
  ActionResult,
  EntryDefinition,
  EntryRow,
  RuleVerdict,
} from '@/data/types'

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
const createError = ref('')
const createIdempotencyKey = ref('')
const definition = ref<EntryDefinition | null>(null)

const notice = ref<{ kind: 'success' | 'error'; message: string; acceptNo?: string; ruleVersion?: string } | null>(null)
const verdictNotice = ref<{ rowId: number; message: string; verdict: RuleVerdict } | null>(null)
const panelRefreshKey = ref(0)

const showSupplement = ref(false)
const supplementTarget = ref<EntryRow | null>(null)
const supplementArea = ref('')
const supplementError = ref('')
const supplementing = ref(false)

type FormField = { key: string; label: string; required: boolean; placeholder: string; help: string; readonly: boolean }

const formFields = computed<FormField[]>(() => {
  if (definition.value) {
    return definition.value.fields.map((field) => ({
      key: field.key,
      label: field.label,
      required: field.required,
      placeholder: field.placeholder ?? '',
      help: field.help ?? '',
      readonly: field.readonly ?? false,
    }))
  }
  // 定义接口不可用时保留重构前行为：前三个字段为必填。
  return meta.fields.map((field, index) => ({
    key: field,
    label: field,
    required: index < 3,
    placeholder: '',
    help: '',
    readonly: false,
  }))
})

const createRuleHint = computed(() => {
  const rule = definition.value?.rule
  if (!rule || !rule.required_fields.length) return ''
  const area = rule.required_area ? `（指定区域：${rule.required_area}）` : ''
  return `当前场地规则 ${rule.version}（${rule.name}）：${formatTime(rule.effective_at)} 起，新受理车辆须填写 ${rule.required_fields.join('、')}${area}。`
})

const supplementPlaceholder = computed(() => {
  const area = definition.value?.rule?.required_area
  return area ? `如：${area}` : '如：南区'
})

const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function formatTime(value: string): string {
  if (!value) return '—'
  return value.replace('T', ' ').slice(0, 16)
}

function basisLabel(basis: string): string {
  switch (basis) {
    case 'continuation_permit':
      return '续办许可按旧规则'
    case 'legacy_original':
      return '历史登记原规则'
    case 'current_rule':
      return '当前场地规则'
    default:
      return basis
  }
}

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

async function loadDefinition() {
  try {
    definition.value = await getEntryDefinition(meta.key)
  } catch {
    definition.value = null
  }
}

function newIdempotencyKey(): string {
  const random = typeof crypto !== 'undefined' && 'randomUUID' in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
  return `web-${random}`
}

async function openCreate() {
  createError.value = ''
  await loadDefinition()
  createValues.value = Object.fromEntries(formFields.value.map((field) => [field.key, '']))
  createIdempotencyKey.value = newIdempotencyKey()
  showCreate.value = true
}

function showNoticeFromResult(kind: 'success' | 'error', message: string, result?: ActionResult) {
  const entry = result?.entry
  const acceptNo = result?.receipt?.accept_no
    ?? (entry && typeof entry['受理号'] === 'string' ? String(entry['受理号']) : undefined)
  const ruleVersion = result?.receipt?.rule_version ?? result?.rule?.version
  notice.value = { kind, message, acceptNo: acceptNo || undefined, ruleVersion: ruleVersion || undefined }
}

async function submitCreate() {
  creating.value = true
  createError.value = ''
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value, {
      idempotencyKey: createIdempotencyKey.value,
    })
    if (!result.ok) {
      createError.value = result.message
      return
    }
    showCreate.value = false
    showNoticeFromResult('success', result.message, result)
    panelRefreshKey.value += 1
    await reload()
  } catch (error) {
    createError.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) {
      if (result.verdict) {
        verdictNotice.value = { rowId: Number(row.id), message: result.message, verdict: result.verdict }
      } else {
        errorMessage.value = result.message
      }
      return
    }
    verdictNotice.value = null
    showNoticeFromResult('success', result.message, result)
    panelRefreshKey.value += 1
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function showRowVerdict(row: EntryRow) {
  errorMessage.value = ''
  try {
    const verdict = await getTransportVerdict(Number(row.id))
    verdictNotice.value = { rowId: Number(row.id), message: verdict.summary, verdict }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '规则判定读取失败'
  }
}

function openSupplement(row: EntryRow) {
  supplementTarget.value = row
  const currentArea = row['卸车区']
  supplementArea.value = typeof currentArea === 'string' ? currentArea : ''
  supplementError.value = ''
  showSupplement.value = true
}

async function openSupplementById(entryId: number) {
  const row = rows.value.find((item) => Number(item.id) === entryId)
  if (row) {
    openSupplement(row)
    return
  }
  supplementTarget.value = { id: entryId, status: '', pending: false, abnormal: false }
  supplementArea.value = definition.value?.rule?.required_area ?? ''
  supplementError.value = ''
  showSupplement.value = true
}

async function submitSupplement() {
  if (!supplementTarget.value) return
  const area = supplementArea.value.trim()
  if (!area) {
    supplementError.value = '请填写卸车区（如：南区）'
    return
  }
  supplementing.value = true
  supplementError.value = ''
  try {
    const result = await supplementUnloadArea(Number(supplementTarget.value.id), area)
    if (!result.ok) {
      supplementError.value = result.message
      return
    }
    showSupplement.value = false
    showNoticeFromResult('success', result.message, result)
    if (result.verdict) {
      verdictNotice.value = {
        rowId: Number(supplementTarget.value.id),
        message: result.verdict.summary,
        verdict: result.verdict,
      }
    }
    panelRefreshKey.value += 1
    await reload()
  } catch (error) {
    supplementError.value = error instanceof Error ? error.message : '补报失败'
  } finally {
    supplementing.value = false
  }
}

async function onRuleChanged() {
  await loadDefinition()
  panelRefreshKey.value += 1
  await reload()
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(async () => {
  await loadDefinition()
  await reload()
})
</script>
