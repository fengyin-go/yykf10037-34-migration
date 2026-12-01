<template>
  <section class="page migration-page">
    <header class="page-head">
      <div>
        <h2>事件换号迁移</h2>
        <p class="page-desc">
          跨县合并后旧编号重号治理：旧事件换发全局唯一稳定编号并出具对照联；存量出动按来源迁移，
          来源不足保留待核不并同名灾害；旧号查询带签发地兼容回查。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="run-migrate" type="button" @click="runMigrate">
          执行存量迁移
        </button>
        <button class="btn" type="button" @click="reload">刷新</button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">换号对照联</span>
        <strong class="stat-value">{{ mappings.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">存量出动记录</span>
        <strong class="stat-value">{{ legacyDeploys.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待核（来源不足）</span>
        <strong class="stat-value">{{ pendingCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已迁移</span>
        <strong class="stat-value">{{ migratedCount }}</strong>
      </article>
    </div>

    <p v-if="message" class="page-foot" :class="{ 'error-text': hasError }">{{ message }}</p>

    <div class="migration-grid">
      <!-- 导入旧事件 -->
      <form class="panel" @submit.prevent="submitLegacyEvent">
        <h3>① 导入县旧灾害事件（建稳定编号/对照联）</h3>
        <label class="create-field"><span>签发地（县）</span>
          <input v-model="eventForm.source_county" data-testid="event-county" required />
        </label>
        <label class="create-field"><span>旧事件编号</span>
          <input v-model.number="eventForm.legacy_event_no" data-testid="event-legacy-no" type="number" required />
        </label>
        <label class="create-field"><span>灾害名称</span>
          <input v-model="eventForm.disaster_name" data-testid="event-name" required />
        </label>
        <label class="create-field"><span>原导入凭据</span>
          <input v-model="eventForm.import_credential" data-testid="event-credential" required />
        </label>
        <button class="btn primary" type="submit">导入并换号</button>
      </form>

      <!-- 导入旧出动 -->
      <form class="panel" @submit.prevent="submitLegacyDeploy">
        <h3>② 导入存量队伍出动</h3>
        <label class="create-field"><span>签发地（县）</span>
          <input v-model="deployForm.source_county" data-testid="deploy-county" required />
        </label>
        <label class="create-field"><span>旧事件编号</span>
          <input v-model.number="deployForm.legacy_event_no" data-testid="deploy-legacy-no" type="number" required />
        </label>
        <label class="create-field"><span>队伍名称</span>
          <input v-model="deployForm.队伍名称" data-testid="deploy-team" required />
        </label>
        <label class="create-field"><span>原导入凭据</span>
          <input v-model="deployForm.import_credential" data-testid="deploy-credential" required />
        </label>
        <label class="create-field checkbox">
          <input v-model="deployForm.source_confirmed" data-testid="deploy-confirmed" type="checkbox" />
          <span>来源已确定（不勾则登记为待核，保留旧记录）</span>
        </label>
        <button class="btn primary" type="submit">登记旧出动</button>
      </form>

      <!-- 旧号兼容回查 -->
      <form class="panel" @submit.prevent="submitLookup">
        <h3>③ 旧编号兼容回查（带签发地）</h3>
        <label class="create-field"><span>签发地（县）</span>
          <input v-model="lookupForm.source_county" data-testid="lookup-county" required />
        </label>
        <label class="create-field"><span>旧事件编号</span>
          <input v-model.number="lookupForm.legacy_event_no" data-testid="lookup-no" type="number" required />
        </label>
        <button class="btn primary" type="submit">回查来源与新号</button>

        <div v-if="lookupResult" class="lookup-result" data-testid="lookup-result">
          <p>{{ lookupResult.message }}</p>
          <dl>
            <dt>稳定事件编号</dt><dd>{{ lookupResult.stable_event_no }}</dd>
            <dt>来源签发地</dt><dd>{{ lookupResult.来源签发地 }}</dd>
            <dt>原导入凭据</dt><dd>{{ lookupResult.import_credential }}</dd>
            <dt>历史出动（已迁移/待核）</dt>
            <dd>{{ lookupResult.migrated_count }} / {{ lookupResult.pending_count }}</dd>
          </dl>
          <ul class="lookup-list">
            <li v-for="d in lookupResult.current_team_deploys" :key="d.team_deploy_id">
              调度单#{{ d.team_deploy_id }} {{ d.队伍名称 }}（{{ d.status }}，{{ d.stable_event_no }}）
            </li>
          </ul>
        </div>
      </form>
    </div>

    <h3 class="section-title">事件换号对照联</h3>
    <table class="data-table" data-testid="mapping-table">
      <thead>
        <tr>
          <th>稳定事件编号</th><th>签发地</th><th>旧编号</th><th>灾害名称</th>
          <th>新事件ID</th><th>原导入凭据</th><th>状态</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="m in mappings" :key="m.id">
          <td>{{ m.stable_event_no }}</td>
          <td>{{ m.source_county }}</td>
          <td>{{ m.legacy_event_no }}</td>
          <td>{{ m.disaster_name }}</td>
          <td>{{ m.disaster_event_id }}</td>
          <td>{{ m.import_credential }}</td>
          <td>{{ m.status }}</td>
        </tr>
        <tr v-if="!mappings.length">
          <td colspan="7" class="empty-state">暂无对照联，先导入县旧灾害事件</td>
        </tr>
      </tbody>
    </table>

    <h3 class="section-title">存量队伍出动记录</h3>
    <table class="data-table" data-testid="legacy-table">
      <thead>
        <tr>
          <th>ID</th><th>签发地</th><th>旧编号</th><th>队伍名称</th><th>凭据</th>
          <th>迁移状态</th><th>归属事件</th><th>补核办理</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="d in legacyDeploys" :key="d.id" :data-status="d.status">
          <td>{{ d.id }}</td>
          <td>{{ d.source_county }}</td>
          <td>{{ d.legacy_event_no }}</td>
          <td>{{ d.队伍名称 }}</td>
          <td>{{ d.import_credential }}</td>
          <td>{{ d.status }}</td>
          <td>{{ d.disaster_event_id ?? '—' }}</td>
          <td>
            <button
              v-if="d.status === '待核'"
              class="link"
              type="button"
              :data-testid="`verify-${d.id}`"
              @click="openVerify(d)"
            >
              来源补核
            </button>
            <span v-else class="muted">已办理</span>
          </td>
        </tr>
        <tr v-if="!legacyDeploys.length">
          <td colspan="8" class="empty-state">暂无存量出动记录</td>
        </tr>
      </tbody>
    </table>

    <div v-if="verifyTarget" class="modal-backdrop" data-testid="verify-modal">
      <form class="modal" @submit.prevent="submitVerify">
        <h3>来源补核（记录 #{{ verifyTarget.id }}）</h3>
        <label class="create-field"><span>确认签发地（县）</span>
          <input v-model="verifyForm.source_county" data-testid="verify-county" required />
        </label>
        <label class="create-field"><span>确认旧事件编号</span>
          <input v-model.number="verifyForm.legacy_event_no" data-testid="verify-no" type="number" required />
        </label>
        <label class="create-field"><span>补核说明</span>
          <input v-model="verifyForm.verify_note" data-testid="verify-note" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="verifyTarget = null">取消</button>
          <button class="btn primary" type="submit">补核并继续办理</button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  importLegacyDeploy,
  importLegacyEvent,
  listLegacyDeploys,
  listMappings,
  lookupLegacyEvent,
  migrateLegacyRecords,
  verifyPendingDeploy,
  type EventNumberMapping,
  type LegacyLookupResult,
  type LegacyTeamDeploy,
} from '@/api/event-migration'

const mappings = ref<EventNumberMapping[]>([])
const legacyDeploys = ref<LegacyTeamDeploy[]>([])
const message = ref('')
const hasError = ref(false)
const lookupResult = ref<LegacyLookupResult | null>(null)

const eventForm = reactive({
  source_county: '', legacy_event_no: 1, disaster_name: '', import_credential: '',
})
const deployForm = reactive({
  source_county: '', legacy_event_no: 1, 队伍名称: '', import_credential: '', source_confirmed: false,
})
const lookupForm = reactive({ source_county: '', legacy_event_no: 1 })

const verifyTarget = ref<LegacyTeamDeploy | null>(null)
const verifyForm = reactive({ source_county: '', legacy_event_no: 1, verify_note: '' })

const pendingCount = computed(
  () => legacyDeploys.value.filter((d) => d.status === '待核').length,
)
const migratedCount = computed(
  () => legacyDeploys.value.filter((d) => d.status === '已迁移').length,
)

function notify(text: string, isError = false) {
  message.value = text
  hasError.value = isError
}

async function reload() {
  try {
    const [mappingData, legacyData] = await Promise.all([
      listMappings(),
      listLegacyDeploys(),
    ])
    mappings.value = mappingData.items
    legacyDeploys.value = legacyData.items
  } catch (error) {
    notify(error instanceof Error ? error.message : '迁移数据读取失败', true)
  }
}

async function submitLegacyEvent() {
  try {
    const result = await importLegacyEvent({ ...eventForm })
    notify((result as { message: string }).message)
    await reload()
  } catch (error) {
    notify(error instanceof Error ? error.message : '旧事件导入失败', true)
  }
}

async function submitLegacyDeploy() {
  try {
    const result = await importLegacyDeploy({
      source_county: deployForm.source_county,
      legacy_event_no: Number(deployForm.legacy_event_no),
      队伍名称: deployForm.队伍名称,
      import_credential: deployForm.import_credential,
      source_confirmed: deployForm.source_confirmed,
    })
    notify((result as { message: string }).message)
    await reload()
  } catch (error) {
    notify(error instanceof Error ? error.message : '旧出动登记失败', true)
  }
}

async function runMigrate() {
  try {
    const result = await migrateLegacyRecords()
    notify(result.message)
    await reload()
  } catch (error) {
    notify(error instanceof Error ? error.message : '迁移执行失败', true)
  }
}

async function submitLookup() {
  try {
    lookupResult.value = await lookupLegacyEvent(
      lookupForm.source_county,
      Number(lookupForm.legacy_event_no),
    )
    notify(lookupResult.value.message)
  } catch (error) {
    lookupResult.value = null
    notify(error instanceof Error ? error.message : '旧号回查失败', true)
  }
}

function openVerify(row: LegacyTeamDeploy) {
  verifyTarget.value = row
  verifyForm.source_county = row.source_county === '未知县' ? '' : row.source_county
  verifyForm.legacy_event_no = row.legacy_event_no
  verifyForm.verify_note = ''
}

async function submitVerify() {
  if (!verifyTarget.value) return
  try {
    const result = await verifyPendingDeploy(
      verifyTarget.value.id,
      verifyForm.source_county,
      Number(verifyForm.legacy_event_no),
      verifyForm.verify_note,
    )
    notify((result as { message: string }).message)
    verifyTarget.value = null
    await reload()
  } catch (error) {
    notify(error instanceof Error ? error.message : '补核失败', true)
  }
}

onMounted(reload)
</script>

<style scoped>
.migration-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}
.panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 14px;
}
.panel h3 {
  margin: 0 0 10px;
  font-size: 14px;
}
.section-title {
  font-size: 15px;
  margin: 18px 0 8px;
}
.checkbox {
  display: flex;
  align-items: center;
  gap: 6px;
}
.checkbox input {
  width: auto;
}
.checkbox span {
  margin: 0;
}
.lookup-result {
  margin-top: 12px;
  border-top: 1px solid var(--border);
  padding-top: 10px;
  font-size: 13px;
}
.lookup-result dl {
  display: grid;
  grid-template-columns: 130px 1fr;
  gap: 4px 8px;
  margin: 8px 0;
}
.lookup-result dt {
  color: var(--muted);
}
.lookup-result dd {
  margin: 0;
}
.lookup-list {
  margin: 8px 0 0;
  padding-left: 18px;
}
.muted {
  color: var(--muted);
  font-size: 12px;
}
</style>
