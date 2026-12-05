<template>
  <section class="page" data-module="drainage">
    <header class="page-head">
      <div>
        <h2>排水设施 · 清疏复查接续</h2>
        <p class="page-desc">
          同一设施从待清疏到复查结案按轮次流转；回涌重复登记只留一条待办与一份排水复查转办单，
          处置结果同步日常巡查待办，旧清疏签字证据全程保留。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记排水设施
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出排水设施清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">轮次总数</span>
        <strong class="stat-value">{{ rows.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待处理轮次</span>
        <strong class="stat-value">{{ pendingRows.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">复查结案</span>
        <strong class="stat-value">{{ closedRows.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待处置回涌 / 可办转办单</span>
        <strong class="stat-value">{{ openSurgeCount }} / {{ openReferralCount }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
      <span class="legend-item">日常巡查同步待办：{{ patrolTodos.length }} 条</span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label class="filter-item">
        <span>设施编号</span>
        <input v-model="facilityFilter" data-testid="filter-facility" placeholder="按设施编号检索" />
      </label>
      <label class="filter-item">
        <span>状态</span>
        <select v-model="statusFilter" data-testid="filter-status">
          <option value="">全部</option>
          <option v-for="status in meta.statuses" :key="status" :value="status">{{ status }}</option>
        </select>
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll">
      <table class="data-table">
        <thead>
          <tr>
            <th>轮次</th>
            <th v-for="column in meta.fields" :key="column">{{ column }}</th>
            <th>当前状态</th>
            <th>清疏凭据</th>
            <th>回涌 / 转办单</th>
            <th>下一次入场资格</th>
            <th>可执行动作</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="row in filteredRows" :key="String(row.id)">
            <tr :data-testid="`row-${row.id}`" :data-status="String(row.status)">
              <td>第 {{ row.轮次号 }} 轮</td>
              <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
              <td>
                <span class="status-tag" :data-status="String(row.status)">{{ row.status }}</span>
              </td>
              <td>
                <button
                  class="link"
                  type="button"
                  :data-testid="`evidence-${row.id}`"
                  @click="toggleDetail(row.id)"
                >
                  {{ (row.清疏凭据 ?? []).length }} 份
                </button>
              </td>
              <td>
                <span :data-testid="`surge-${row.id}`">{{ (row.回涌记录 ?? []).length }} / {{ (row.转办单 ?? []).length }}</span>
                <em v-if="openSurge(row)" class="surge-dot" :title="`待处置：${openSurge(row)?.回涌单号}`">待处置</em>
              </td>
              <td>{{ row.可入场班次 ?? '—' }}</td>
              <td class="row-actions">
                <button
                  v-for="action in availableActions(row)"
                  :key="action"
                  class="link"
                  type="button"
                  :data-testid="`action-${row.id}-${action}`"
                  @click="openAction(action, row)"
                >
                  {{ action }}
                </button>
              </td>
            </tr>
            <tr v-if="expandedId === row.id" class="detail-row" :data-testid="`detail-${row.id}`">
              <td :colspan="meta.fields.length + 5">
                <div class="dag-detail drainage-detail">
                  <div>
                    <h4>清疏现场凭据（不可覆盖）</h4>
                    <ul v-if="(row.清疏凭据 ?? []).length">
                      <li v-for="evidence in row.清疏凭据" :key="evidence.凭据号">
                        {{ evidence.凭据号 }}｜{{ evidence.清疏时间 }}｜{{ evidence.签字班次 }}｜
                        清疏人 {{ evidence.清疏人 }}｜签字 {{ evidence.签字时间 }}
                      </li>
                    </ul>
                    <p v-else class="muted">尚无清疏签字，本轮不能按完成清疏退出。</p>

                    <h4>回涌记录</h4>
                    <ul v-if="(row.回涌记录 ?? []).length">
                      <li v-for="surge in row.回涌记录" :key="surge.回涌单号">
                        {{ surge.回涌单号 }}｜发现 {{ surge.发现时间 }} {{ surge.发现班次 }}｜
                        {{ surge.处置状态 }}
                        <template v-if="surge.处置班次">｜处置 {{ surge.处置班次 }} {{ surge.处置时间 }}</template>
                        <template v-if="surge.续办状态">｜{{ surge.续办状态 }}</template>
                      </li>
                    </ul>
                    <p v-else class="muted">暂无回涌。</p>
                  </div>
                  <div>
                    <h4>排水复查转办单</h4>
                    <ul v-if="(row.转办单 ?? []).length">
                      <li v-for="referral in row.转办单" :key="referral.转办单号">
                        {{ referral.转办单号 }}（{{ referral.单据状态 }}）｜可办班次 {{ referral.可办班次 }}｜
                        关联 {{ referral.回涌单号 }}
                        <template v-if="referral.续办标记">｜{{ referral.续办标记 }}</template>
                      </li>
                    </ul>
                    <p v-else class="muted">暂无转办单。</p>

                    <h4>轮次轨迹</h4>
                    <ul class="trace-list">
                      <li v-for="(trace, index) in row.轮次轨迹 ?? []" :key="index">
                        {{ trace.时间 }} <b>{{ trace.动作 }}</b>
                        <template v-if="trace.班次">｜{{ trace.班次 }}</template>
                        ｜{{ trace.说明 }}
                      </li>
                    </ul>
                    <p v-if="row.复查信息" class="muted">
                      复查结案：{{ row.复查信息.复查时间 }}（{{ row.复查信息.复查班次 }}）
                    </p>
                  </div>
                </div>
              </td>
            </tr>
          </template>
          <tr v-if="!filteredRows.length">
            <td :colspan="meta.fields.length + 5" class="empty-state">
              暂无排水设施轮次数据，可先登记设施
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <section class="patrol-panel" data-testid="patrol-panel">
      <h3>日常巡查待办（排水回涌同步）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>巡查编号</th>
              <th>关联路线 / 设施</th>
              <th>发现异常</th>
              <th>转办单号</th>
              <th>处置状态</th>
              <th>处置班次 / 时间</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="todo in patrolTodos" :key="String(todo.id)" :data-testid="`patrol-${todo.id}`">
              <td>{{ todo.巡查编号 }}</td>
              <td>{{ todo.巡查路线 }}</td>
              <td>{{ todo.发现异常 }}</td>
              <td>{{ todo.转办单号 }}</td>
              <td>{{ todo.处置状态 ?? todo.status }}</td>
              <td>
                <template v-if="todo.处置班次">{{ todo.处置班次 }}｜{{ todo.处置时间 }}</template>
                <template v-else>待办理</template>
              </td>
            </tr>
            <tr v-if="!patrolTodos.length">
              <td colspan="6" class="empty-state">暂无排水回涌巡查待办</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记排水设施（首轮进入待清疏）</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="busy">
            {{ busy ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="actionDialog.action" class="modal-backdrop" data-testid="action-modal">
      <form class="modal" @submit.prevent="submitAction">
        <h3>{{ actionDialog.action }} · 第 {{ actionDialog.row?.轮次号 }} 轮（{{ actionDialog.row?.设施编号 }}）</h3>
        <p class="muted">{{ actionHint[actionDialog.action] }}</p>
        <label v-for="field in actionFormFields" :key="field.name" class="create-field">
          <span>{{ field.label }}</span>
          <select v-if="field.options" v-model="actionValues[field.name]" :data-testid="`dialog-${field.name}`">
            <option value="" disabled>请选择</option>
            <option v-for="option in field.options" :key="option" :value="option">{{ option }}</option>
          </select>
          <input
            v-else
            v-model="actionValues[field.name]"
            :data-testid="`dialog-${field.name}`"
            :placeholder="field.placeholder ?? ''"
          />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="actionDialog.action = ''">取消</button>
          <button class="btn primary" data-testid="submit-action" type="submit" :disabled="busy">
            {{ busy ? '提交中…' : '确认执行' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ filteredRows.length }} 个轮次（全部 {{ rows.length }} 个）</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
      <span v-else-if="lastMessage" class="success-text">{{ lastMessage }}</span>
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
import type { DrainageRow, PatrolRow, SurgeRecord } from '@/data/types'

type ActionFormField = {
  name: string
  label: string
  options?: string[]
  placeholder?: string
}

const SHIFTS = ['早班', '午班', '晚班']
const meta = moduleMeta('drainage')
const rows = ref<DrainageRow[]>([])
const patrolRows = ref<PatrolRow[]>([])
const errorMessage = ref('')
const lastMessage = ref('')
const busy = ref(false)
const facilityFilter = ref('')
const statusFilter = ref('')
const expandedId = ref<number | null>(null)
const showCreate = ref(false)
const createValues = ref<Record<string, string>>({})
const actionDialog = ref<{ action: string; row: DrainageRow | null }>({ action: '', row: null })
const actionValues = ref<Record<string, string>>({})

const actionHint: Record<string, string> = {
  清疏签字: '签字后形成不可覆盖的清疏凭据，轮次进入待复查。',
  登记回涌: '同一设施同一时点重复登记会自动合并，只保留一条待办与一份转办单。',
  续办复查: '交班续办：旧轮继续复查且不能按完成清疏退出，发现回涌的当班保留处置职责。',
  回涌确认: '仅转办单可办班次可确认；处置结果同步日常巡查待办。',
  复查结案: '清疏凭据齐全且回涌全部处置后才能结案，结案后下一班可另领新轮。',
  新开轮次: '仅结案轮次标注的可入场班次能从工作台发起下一次入场。',
  撤回记录: '撤回本轮次记录。',
}

const actionFormMap: Record<string, ActionFormField[]> = {
  清疏签字: [
    { name: '清疏时间', label: '清疏时间', placeholder: '如 2026-12-05 08:40' },
    { name: '当班班次', label: '当班班次（签字资格）', options: SHIFTS },
    { name: '清疏人', label: '清疏人' },
  ],
  登记回涌: [
    { name: '发现时间', label: '回涌发现时间', placeholder: '如 2026-12-05 12:30' },
    { name: '发现班次', label: '发现班次', options: SHIFTS },
  ],
  续办复查: [{ name: '接班班次', label: '接班班次（缺省取回涌发现班次）', options: SHIFTS }],
  回涌确认: [{ name: '当班班次', label: '当班班次（转办单可办班次）', options: SHIFTS }],
  复查结案: [{ name: '复查班次', label: '复查班次', options: SHIFTS }],
  新开轮次: [{ name: '当班班次', label: '当班班次（可入场班次）', options: SHIFTS }],
  撤回记录: [],
}

const pendingRows = computed(() => rows.value.filter((row) => row.pending))
const closedRows = computed(() => rows.value.filter((row) => row.status === '复查结案'))
const openSurgeCount = computed(
  () => rows.value.reduce(
    (sum, row) => sum + row.回涌记录.filter((surge) => surge.处置状态 === '待处置').length,
    0,
  ),
)
const openReferralCount = computed(
  () => rows.value.reduce(
    (sum, row) => sum + row.转办单.filter((item) => item.单据状态 === '待办理').length,
    0,
  ),
)
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)
const filteredRows = computed(() =>
  rows.value.filter((row) => {
    const facilityOk = !facilityFilter.value
      || String(row.设施编号 ?? '').toLowerCase().includes(facilityFilter.value.trim().toLowerCase())
    const statusOk = !statusFilter.value || row.status === statusFilter.value
    return facilityOk && statusOk
  }),
)
const patrolTodos = computed(() =>
  patrolRows.value.filter((row) => row.来源 === '排水回涌'),
)

function openSurge(row: DrainageRow): SurgeRecord | undefined {
  return row.回涌记录.find((surge) => surge.处置状态 === '待处置')
}

function availableActions(row: DrainageRow): string[] {
  const actions = new Set<string>()
  if (row.status === '待清疏') actions.add('清疏签字')
  if (row.status === '待复查') {
    actions.add('登记回涌')
    if (openSurge(row)) {
      actions.add('续办复查')
      actions.add('回涌确认')
    }
    actions.add('复查结案')
  }
  if (row.status === '复查结案') actions.add('新开轮次')
  if (row.status !== '已撤回') actions.add('撤回记录')
  return [...actions]
}

function toggleDetail(id: number) {
  expandedId.value = expandedId.value === id ? null : id
}

function resetFilters() {
  facilityFilter.value = ''
  statusFilter.value = ''
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, facilityFilter.value ? { 设施编号: facilityFilter.value } : {})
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
  busy.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    lastMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    busy.value = false
  }
}

const actionFormFields = computed<ActionFormField[]>(() => actionFormMap[actionDialog.value.action] ?? [])

function openAction(action: string, row: DrainageRow) {
  actionDialog.value = { action, row }
  actionValues.value = {}
  errorMessage.value = ''
}

async function submitAction() {
  const { action, row } = actionDialog.value
  if (!row) return
  busy.value = true
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action, actionValues.value)
    if (!result.ok) throw new Error(result.message)
    lastMessage.value = result.message
    actionDialog.value = { action: '', row: null }
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  } finally {
    busy.value = false
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const [drainage, patrol] = await Promise.all([
      listEntries(meta.key, {}) as unknown as Promise<{ items: DrainageRow[] }>,
      listEntries('patrol', {}) as unknown as Promise<{ items: PatrolRow[] }>,
    ])
    if (current !== requestNumber) return
    rows.value = drainage.items
    patrolRows.value = patrol.items
  } catch (error) {
    if (current === requestNumber) {
      errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
    }
  }
}

onMounted(reload)
</script>

<style scoped>
.status-tag {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 12px;
  background: #e6ede7;
  color: #344e40;
  white-space: nowrap;
}
.status-tag[data-status='复查结案'] {
  background: #dce9cc;
}
.status-tag[data-status='已撤回'] {
  background: #f3d6d2;
  color: #8a2c22;
}
.surge-dot {
  margin-left: 6px;
  font-style: normal;
  font-size: 12px;
  color: #b42318;
}
.drainage-detail {
  grid-template-columns: 1fr 1fr;
  text-align: left;
}
.drainage-detail h4 {
  margin: 10px 0 6px;
  font-size: 13px;
}
.drainage-detail ul {
  margin: 0;
  padding-left: 18px;
  font-size: 12px;
  line-height: 1.8;
}
.trace-list li {
  list-style: square;
}
.muted {
  color: var(--muted);
  font-size: 12px;
}
.patrol-panel {
  margin-top: 20px;
}
.patrol-panel h3 {
  font-size: 16px;
  margin: 0 0 10px;
}
.success-text {
  color: #176a4a;
}
.detail-row td {
  background: #fafbfc;
}
select {
  font: inherit;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 8px;
  min-width: 180px;
}
@media (max-width: 900px) {
  .drainage-detail {
    grid-template-columns: 1fr;
  }
}
</style>
