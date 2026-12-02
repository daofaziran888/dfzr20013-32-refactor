<template>
  <section class="rule-panel" :data-testid="`rule-panel-${mode}`">
    <header class="rule-panel-head">
      <div>
        <h3>{{ mode === 'publisher' ? '场地进场规则发布' : '场地进场规则（排车共用）' }}</h3>
        <p class="rule-panel-desc">
          {{ mode === 'publisher'
            ? '只有场地方可以更新必填区域；发布后生成新版本，新受理车辆按新版本校验，历史登记始终保留当时版本。'
            : '规则由场地方发布，婚车调度在登记与排车确认时共用同一份判定；司机只能补报卸车区，不能改规则版本。' }}
        </p>
      </div>
      <button class="btn ghost" type="button" data-testid="rule-refresh" @click="loadRules">刷新规则</button>
    </header>

    <div v-if="rulesError" class="error-text" role="alert">{{ rulesError }}</div>

    <div v-if="current" class="rule-current" data-testid="rule-current" :data-version="current.version">
      <div class="rule-current-main">
        <span class="rule-version-badge" data-testid="rule-current-version">{{ current.version }}</span>
        <strong>{{ current.name }}</strong>
        <span class="rule-effective">生效于 {{ formatTime(current.effective_at) }}</span>
      </div>
      <ul class="rule-fields">
        <li v-if="current.required_fields.length">
          动态必填：<b>{{ current.required_fields.join('、') }}</b>
          <template v-if="current.required_area">（指定区域：<b data-testid="rule-required-area">{{ current.required_area }}</b>）</template>
        </li>
        <li v-else>不要求额外区域，沿用原登记字段与回执</li>
      </ul>
      <p v-if="current.note" class="rule-note">{{ current.note }}</p>
    </div>

    <details class="rule-history" open>
      <summary>规则版本历史（每次登记可回溯当时版本）</summary>
      <table class="data-table rule-table" data-testid="rule-version-list">
        <thead>
          <tr><th>版本</th><th>名称</th><th>生效时间</th><th>必填区域字段</th><th>指定区域</th><th>发布方</th></tr>
        </thead>
        <tbody>
          <tr v-for="item in items" :key="item.version" :data-testid="`rule-version-${item.version}`">
            <td>{{ item.version }}<span v-if="current && item.version === current.version" class="tag tag-current">当前</span></td>
            <td>{{ item.name }}</td>
            <td>{{ formatTime(item.effective_at) }}</td>
            <td>{{ item.required_fields.join('、') || '—' }}</td>
            <td>{{ item.required_area || '—' }}</td>
            <td>{{ item.published_by }}</td>
          </tr>
        </tbody>
      </table>
    </details>

    <!-- 场地方：发布 / 更新必填区域 + 按单签发续办许可 -->
    <template v-if="mode === 'publisher'">
      <form class="rule-form" data-testid="publish-rule-form" @submit.prevent="submitPublish">
        <h4>发布 / 更新必填区域</h4>
        <label class="rule-check">
          <input v-model="publishForm.require_unload_area" type="checkbox" data-testid="publish-require-area" />
          新受理进场车辆必须填写卸车区
        </label>
        <label class="rule-field">
          <span>必填区域（如：南区）</span>
          <input v-model="publishForm.required_area" data-testid="publish-area" placeholder="南区" />
        </label>
        <label class="rule-field">
          <span>生效时间（留空表示立即生效）</span>
          <input v-model="publishForm.effective_at" type="datetime-local" data-testid="publish-effective-at" />
        </label>
        <label class="rule-field rule-field-wide">
          <span>规则说明</span>
          <input v-model="publishForm.note" data-testid="publish-note" placeholder="如：临时卸车区调整为北区" />
        </label>
        <div class="page-actions">
          <button class="btn primary" type="submit" data-testid="publish-submit" :disabled="publishing">
            {{ publishing ? '发布中…' : '发布规则新版本' }}
          </button>
        </div>
        <p v-if="publishMessage" class="rule-feedback" :class="{ 'error-text': !publishOk }" data-testid="publish-message">
          {{ publishMessage }}
        </p>
      </form>

      <form class="rule-form" data-testid="permit-form" @submit.prevent="submitPermit">
        <h4>为在途旧单签发续办许可</h4>
        <p class="rule-form-hint">规则切换时已收到受理号但未办结的旧单，可凭该单许可按旧规则办完。</p>
        <div class="rule-form-row">
          <label class="rule-field">
            <span>受理号</span>
            <input v-model="permitForm.accept_no" data-testid="permit-accept-no"
                   placeholder="SL-20261202-1359-01" />
          </label>
          <label class="rule-field rule-field-wide">
            <span>续办原因</span>
            <input v-model="permitForm.reason" data-testid="permit-reason" placeholder="断线恢复，准予按旧规则续办" />
          </label>
        </div>
        <div class="page-actions">
          <button class="btn primary" type="submit" data-testid="permit-submit" :disabled="issuing">
            {{ issuing ? '签发中…' : '签发续办许可' }}
          </button>
        </div>
        <p v-if="permitMessage" class="rule-feedback" :class="{ 'error-text': !permitOk }" data-testid="permit-message">
          {{ permitMessage }}
        </p>
      </form>
    </template>

    <!-- 婚车调度：受理号恢复对账 + 规则判定 -->
    <template v-else>
      <form class="rule-form" data-testid="recovery-form" @submit.prevent="submitRecovery">
        <h4>中断恢复：按受理号查先前登记</h4>
        <div class="rule-form-row">
          <label class="rule-field">
            <span>受理号</span>
            <input v-model="recoveryAcceptNo" data-testid="recovery-accept-no"
                   placeholder="SL-20261202-1359-01" />
          </label>
          <button class="btn primary" type="submit" data-testid="recovery-submit" :disabled="querying">
            {{ querying ? '查询中…' : '查询登记与车号' }}
          </button>
        </div>
      </form>

      <div v-if="recovery" class="recovery-result" data-testid="recovery-result">
        <div class="recovery-head">
          <span class="rule-version-badge">{{ recovery.accept_no }}</span>
          <span :class="['entry-badge', recovery.found ? 'ok' : 'bad']" data-testid="recovery-found">
            {{ recovery.found ? '先前登记成功' : '未查到登记' }}
          </span>
        </div>
        <div class="recovery-metrics">
          <div class="recovery-metric">
            <span>该受理号对应车数</span>
            <strong data-testid="recovery-vehicle-count">{{ recovery.vehicle_count }}</strong>
          </div>
          <div class="recovery-metric">
            <span>对应车号</span>
            <strong data-testid="recovery-plates">{{ recovery.plate_numbers.join('、') || '—' }}</strong>
          </div>
          <div class="recovery-metric">
            <span>续办许可</span>
            <strong>{{ recovery.permit_count }}</strong>
          </div>
        </div>

        <div v-if="recovery.verdict" class="verdict-box" :data-can-enter="String(recovery.verdict.can_enter)"
             data-testid="recovery-verdict">
          <p class="verdict-line">
            此时能否进场：
            <b :class="recovery.verdict.can_enter ? 'ok-text' : 'error-text'" data-testid="verdict-can-enter">
              {{ recovery.verdict.can_enter ? '可以进场' : '暂不能进场' }}
            </b>
            <span class="verdict-basis">判定依据：{{ basisLabel(recovery.verdict.basis) }}</span>
          </p>
          <p class="verdict-summary">{{ recovery.verdict.summary }}</p>
          <ul v-if="recovery.verdict.missing_fields.length" class="verdict-missing">
            <li v-for="field in recovery.verdict.missing_fields" :key="field">缺少：{{ field }}</li>
          </ul>
          <p v-if="recovery.verdict.required_area && !recovery.verdict.can_enter" class="verdict-area-hint"
             data-testid="recovery-area-hint">
            需补报区域：<b>{{ recovery.verdict.required_area }}</b>
          </p>
          <ul v-if="recovery.verdict.warnings.length" class="verdict-warnings">
            <li v-for="warning in recovery.verdict.warnings" :key="warning">⚠ {{ warning }}</li>
          </ul>
          <div v-if="recovery.permits.length" class="permit-list">
            <p v-for="permit in recovery.permits" :key="permit.permit_no" class="permit-item">
              续办许可 {{ permit.permit_no }}（{{ permit.rule_version }}，{{ permit.status }}，{{ formatTime(permit.issued_at) }}）
            </p>
          </div>
          <button
            v-if="!recovery.verdict.can_enter && recovery.verdict.supplement_fields.length && recovery.registrations[0]"
            class="btn primary" type="button" data-testid="recovery-supplement-btn"
            @click="emit('supplement', recovery.registrations[0].id)"
          >
            为该车补报{{ recovery.verdict.supplement_fields.join('、') }}
          </button>
        </div>

        <table v-if="recovery.registrations.length" class="data-table rule-table" data-testid="recovery-rows">
          <thead>
            <tr><th>记录 ID</th><th>状态</th><th>车号</th><th>司机</th><th>卸车区</th><th>登记规则</th><th>续办许可</th></tr>
          </thead>
          <tbody>
            <tr v-for="reg in recovery.registrations" :key="reg.id" :data-testid="`recovery-row-${reg.id}`">
              <td>{{ reg.id }}</td>
              <td>{{ reg.status }}</td>
              <td>{{ reg.车号 || '—' }}</td>
              <td>{{ reg.司机安排 || '—' }}</td>
              <td>{{ reg.卸车区 || '—' }}</td>
              <td>{{ reg.rule_version || '—' }}</td>
              <td>{{ reg.continuation_permit || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { reactive, ref, watch } from 'vue'

import {
  getAcceptanceReconciliation,
  issueContinuationPermit,
  listEntryRules,
  publishEntryRule,
} from '@/api/backend-service'
import type { AcceptanceReconciliation, EntryRule } from '@/data/types'

const props = defineProps<{
  mode: 'publisher' | 'consumer'
  refreshKey?: number
}>()

const emit = defineEmits<{
  (event: 'supplement', entryId: number): void
  (event: 'changed'): void
}>()

const items = ref<EntryRule[]>([])
const current = ref<EntryRule | null>(null)
const rulesError = ref('')

const publishing = ref(false)
const publishMessage = ref('')
const publishOk = ref(false)
const publishForm = reactive({
  require_unload_area: true,
  required_area: '南区',
  effective_at: '',
  note: '',
})

const issuing = ref(false)
const permitMessage = ref('')
const permitOk = ref(false)
const permitForm = reactive({ accept_no: 'SL-20261202-1359-01', reason: '' })

const querying = ref(false)
const recoveryAcceptNo = ref('SL-20261202-1359-01')
const recovery = ref<AcceptanceReconciliation | null>(null)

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

async function loadRules() {
  rulesError.value = ''
  try {
    const payload = await listEntryRules()
    items.value = payload.items
    current.value = payload.current
  } catch (error) {
    rulesError.value = error instanceof Error ? error.message : '场地规则读取失败'
  }
}

async function submitPublish() {
  publishing.value = true
  publishMessage.value = ''
  try {
    const result = await publishEntryRule({
      require_unload_area: publishForm.require_unload_area,
      required_area: publishForm.require_unload_area ? publishForm.required_area.trim() || null : null,
      effective_at: publishForm.effective_at
        ? publishForm.effective_at.replace(' ', 'T') + ':00+08:00'
        : null,
      note: publishForm.note.trim() || null,
    })
    publishOk.value = result.ok
    publishMessage.value = result.message
    if (result.ok) {
      items.value = result.items
      current.value = result.rule
      emit('changed')
    }
  } catch (error) {
    publishOk.value = false
    publishMessage.value = error instanceof Error ? error.message : '规则发布失败'
  } finally {
    publishing.value = false
  }
}

async function submitPermit() {
  issuing.value = true
  permitMessage.value = ''
  try {
    const result = await issueContinuationPermit(
      permitForm.accept_no.trim(),
      permitForm.reason.trim(),
    )
    permitOk.value = result.ok
    permitMessage.value = result.message
    if (result.ok) emit('changed')
  } catch (error) {
    permitOk.value = false
    permitMessage.value = error instanceof Error ? error.message : '续办许可签发失败'
  } finally {
    issuing.value = false
  }
}

async function submitRecovery() {
  const acceptNo = recoveryAcceptNo.value.trim()
  if (!acceptNo) {
    recovery.value = null
    return
  }
  querying.value = true
  try {
    recovery.value = await getAcceptanceReconciliation(acceptNo)
  } catch (error) {
    recovery.value = null
    rulesError.value = error instanceof Error ? error.message : '恢复查询失败'
  } finally {
    querying.value = false
  }
}

watch(
  () => props.refreshKey,
  () => {
    void loadRules()
    if (recoveryAcceptNo.value.trim()) void submitRecovery()
  },
)

void loadRules()
// 婚车调度页打开即恢复剧情受理号（13:59 旧单），直接给出进场判定与补区入口。
if (props.mode === 'consumer') {
  void submitRecovery()
}
</script>
