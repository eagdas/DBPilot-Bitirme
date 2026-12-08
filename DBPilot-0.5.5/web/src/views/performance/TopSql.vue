<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { message } from 'ant-design-vue'
import {
  addTopSqlExclusion,
  getPlanChanges,
  getPlanTree,
  getPlanXml,
  getPlans,
  getTopSqlExclusions,
  getTopSqlHistory,
  removeTopSqlExclusion,
  type PlanChangeBoardItem,
  type PlanTreeNode as PlanTreeNodeModel,
  type PlanVersionsResult,
  type TopSqlExclusion,
  type TopSqlHistoryItem,
  type TopSqlHistoryMetric,
  type TopSqlHistoryResult,
} from '../../api/topSql'
import EllipsisText from '../../components/EllipsisText.vue'
import PlanTreeNode from '../../components/PlanTreeNode.vue'
import SqlDetailModal from '../../components/SqlDetailModal.vue'
import SqlText from '../../components/SqlText.vue'
import { useInstanceDatabases } from '../../composables/useInstanceDatabases'
import { fitColumnWidth, TIME_COL_W } from '../../utils/fitColumnWidth'
import { fmtFixed, fmtMsUnit, fmtNum, fmtPct, fmtPercent, fmtTime } from '../../utils/format'
import { CAP, useEngineCaps } from '../../api/engine'

// 实例来自顶栏全局上下文：首载/切换 → 重拉库列表 + 重查总榜（计划变更榜随实例清空重查）
const { instanceId, dbOptions, dbName, dbLoading, init } = useInstanceDatabases(async () => {
  await fetch()
  changes.value = []
})

// 引擎守卫（能力矩阵）：计划快照仅有计划缓存数据源的引擎——隐藏「计划变更」tab 与「计划」入口
const { cap } = useEngineCaps()
const noPlan = computed(() => cap(CAP.queryPlanSnapshot) === 'none')

/** 历史页（总榜）：metric 是排序口径（总耗时/平均耗时/执行次数/CPU/逻辑读），默认总耗时。
 *  对齐阿里云：无时间筛选，保留期内全部差值聚合成单一总榜。 */
const metric = ref<TopSqlHistoryMetric>('total')
const topN = ref(10)
const excludeSystemDb = ref(false)
const result = ref<TopSqlHistoryResult>()
const loading = ref(false)

async function fetch() {
  if (instanceId.value === undefined) return
  loading.value = true
  try {
    result.value = await getTopSqlHistory(instanceId.value, {
      db: dbName.value ?? '',
      metric: metric.value,
      topN: topN.value,
      excludeSystemDb: excludeSystemDb.value,
    })
  } finally {
    loading.value = false
  }
}

// ---------- 执行计划分析 ----------
/** 外层页签：SQL 总榜 / 计划变更 */
const activeTab = ref('rank')
const changes = ref<PlanChangeBoardItem[]>([])
const changesLoading = ref(false)

async function fetchChanges() {
  if (noPlan.value || instanceId.value === undefined) return
  changesLoading.value = true
  try {
    changes.value = await getPlanChanges(instanceId.value, { topN: 100 })
  } finally {
    changesLoading.value = false
  }
}

// 切到无计划快照的引擎：停在「计划变更」tab 或计划弹窗开着时重置（防残留，切回支持引擎由 tab 回调重查）
watch(noPlan, (v) => {
  if (!v) return
  activeTab.value = 'rank'
  planOpen.value = false
  planResult.value = undefined
  planTree.value = []
  planXml.value = null
})

function onTabChange(key: string | number) {
  if (key === 'changes' && changes.value.length === 0 && !changesLoading.value) fetchChanges()
}

/** 倍数 tag 颜色：>1 变慢红、<1 变快绿、NULL 灰 */
function ratioColor(r?: number | null) {
  if (r == null) return 'default'
  return r > 1 ? 'red' : r < 1 ? 'green' : 'default'
}
function ratioText(r?: number | null) {
  return r == null ? '-' : `${fmtFixed(r)}x`
}
/** old_exec_count < 10 → "样本少"灰标（均值倍数参考性弱） */
function lowSample(c: PlanChangeBoardItem) {
  return c.oldExecCount != null && c.oldExecCount < 10
}

// 计划弹窗（SQL 行"计划"入口 / 变更榜"查看计划"入口）
const planOpen = ref(false)
const planLoading = ref(false)
const planResult = ref<PlanVersionsResult>()
const planFp = ref('')
const planDetailTab = ref('versions')
const selectedPlanId = ref<number>()
const planTree = ref<PlanTreeNodeModel[]>([])
const planXml = ref<string | null>(null)
const treeLoading = ref(false)

async function showPlan(fingerprint: string) {
  if (instanceId.value === undefined) return
  planFp.value = fingerprint
  planOpen.value = true
  planLoading.value = true
  planDetailTab.value = 'versions'
  planResult.value = undefined
  planTree.value = []
  planXml.value = null
  try {
    // 不按库过滤：同指纹跨库计划版本一并展示
    planResult.value = await getPlans(instanceId.value, { fingerprint })
    const first = planResult.value.items[0]
    if (first) await selectPlan(first.planId)
  } finally {
    planLoading.value = false
  }
}

/** 选中计划版本：hasXml 才拉树与原文（驱逐/超 1MB 未留存） */
async function selectPlan(planId: number) {
  selectedPlanId.value = planId
  planTree.value = []
  planXml.value = null
  if (instanceId.value === undefined) return
  const ver = planResult.value?.items.find(x => x.planId === planId)
  if (!ver?.hasXml) return
  treeLoading.value = true
  try {
    planTree.value = await getPlanTree(instanceId.value, planId)
    planXml.value = await getPlanXml(instanceId.value, planId)
  } finally {
    treeLoading.value = false
  }
}

/** 当前选中版本是否可看树/XML */
const selectedHasXml = computed(() => planResult.value?.items.find(x => x.planId === selectedPlanId.value)?.hasXml ?? false)

/** 文本计划（引擎不给 XML 时的 dm_exec_text_query_plan 兜底）：本身即缩进树形，直接等宽渲染 */
const isTextPlan = computed(() => !!planXml.value && !planXml.value.trimStart().startsWith('<'))

async function copyFingerprint(fp: string) {
  try {
    await navigator.clipboard.writeText(fp)
    message.success('Parmak izi kopyalandı.')
  } catch {
    message.error('Kopyalama başarısız. Metni seçip elle kopyalayın.')
  }
}

const detailOpen = ref(false)
const detailSql = ref('')
/** 详情弹窗行：总榜行（含 executionCount）或计划变更行（含 old/new 指标） */
const detailRow = ref<TopSqlHistoryItem | PlanChangeBoardItem>()
const detailRankRow = computed(() =>
  detailRow.value != null && 'executionCount' in detailRow.value ? detailRow.value : null)
const detailChangeRow = computed(() =>
  detailRow.value != null && !('executionCount' in detailRow.value) ? detailRow.value : null)

function showDetail(row: TopSqlHistoryItem) {
  detailRow.value = row
  detailSql.value = row.sqlText || '(Şablon henüz toplanmadı. İlk ölçüm şablondan önce kaydedilmiş olabilir. Daha sonra yeniden deneyin veya parmak iziyle arayın.)'
  detailOpen.value = true
}

/** 计划变更榜 SQL 点击：弹全文详情（计划入口走行尾"查看计划"） */
function showChangeDetail(c: PlanChangeBoardItem) {
  detailRow.value = c
  detailSql.value = c.sqlText || `(Şablon toplanmadı. Parmak izi ${c.fingerprint.slice(0, 16)}…)`
  detailOpen.value = true
}

// 指纹黑名单：排除操作跨实例全局生效，历史查询 NOT EXISTS 同样隐藏
const exclusions = ref<TopSqlExclusion[]>([])
const exclusionOpen = ref(false)
const exclusionLoading = ref(false)

async function loadExclusions() {
  exclusionLoading.value = true
  try {
    exclusions.value = await getTopSqlExclusions()
  } finally {
    exclusionLoading.value = false
  }
}

async function exclude(row: TopSqlHistoryItem) {
  // sqlText 可能未采集（模板早于首条差值落库）：不设防的 .slice 会同步抛错，
  // ActionButton 对 reject 静默处理 → 表现为"点排除没反应"（无请求无提示）
  await addTopSqlExclusion(row.fingerprint, (row.sqlText ?? '').slice(0, 100))
  message.success('Tüm örneklerde hariç tutuldu.')
  await Promise.all([fetch(), loadExclusions()])
}

async function restore(id: number) {
  await removeTopSqlExclusion(id)
  message.success('Yeniden gösteriliyor.')
  await Promise.all([fetch(), loadExclusions()])
}

// 列宽自适应：库列按当前数据最长库名量宽
const dbColW = computed(() => fitColumnWidth((result.value?.items ?? []).map(i => i.dbName), { min: 95 }))
const changeDbColW = computed(() => fitColumnWidth(changes.value.map(c => c.dbName), { min: 90 }))

onMounted(async () => {
  loadExclusions()
  // 默认"全部库"（composable 口径）+ 首屏自动查询
  await init()
})
</script>

<template>
  <div class="page">
    <a-card>
      <!-- 工具栏（实例在顶栏全局选择，页内不再重复） -->
      <div class="toolbar" style="margin-bottom: 16px">
        <span>Veritabanı</span>
        <a-select
          v-model:value="dbName"
          style="width: 200px"
          placeholder="Veritabanı seçin"
          :loading="dbLoading"
          :options="dbOptions"
          @change="fetch"
        />
        <a-tooltip title="Tüm veritabanları görünümünde master, model, msdb ve tempdb sorgularını hariç tutar.">
          <a-switch
            v-model:checked="excludeSystemDb"
            checked-children="Sistem veritabanlarını hariç tut"
            un-checked-children="Sistem veritabanları dahil"
            :disabled="!!dbName"
            @change="fetch"
          />
        </a-tooltip>
        <span>Sıralama</span>
        <a-select
          v-model:value="metric"
          style="width: 130px"
          :options="[
            { value: 'total', label: 'Toplam süre' },
            { value: 'avg', label: 'Ortalama süre' },
            { value: 'count', label: 'Çalıştırma sayısı' },
            { value: 'cpu', label: 'CPU kullanımı' },
            { value: 'reads', label: 'Mantıksal okuma' },
          ]"
          @change="fetch"
        />
        <span>Sonuç sayısı </span>
        <a-select v-model:value="topN" style="width: 80px" :options="[10, 20, 50].map(n => ({ value: n, label: n }))" @change="fetch" />
        <a-button type="primary" :loading="loading" @click="fetch">Yenile</a-button>
        <a @click="exclusionOpen = true">Hariç tutulanlar {{ exclusions.length }}</a>
      </div>

      <a-tabs v-model:active-key="activeTab" @change="onTabChange">
        <a-tab-pane key="rank" tab="Genel sorgu sıralaması">
      <a-alert
        v-if="result && result.items.length === 0"
        type="info"
        show-icon
        style="margin-bottom: 16px"
        message="Henüz değişim verisi yok. Toplama dakikada bir çalışır. Yeniden başlatmadan sonraki ilk tur referans oluşturur. Saklama süresi TopSqlDeltaDays ayarıyla belirlenir."
      />

      <!-- 列宽约定：带占比尾巴的四列（执行次数/总耗时/总CPU/逻辑读）按「主值 ~12 字符 + "| 45.67%" 尾巴」
           预算 150px 单行放下；scroll.x 基数 = 各定宽列之和 1638（48+380+150×4+95×3+90×3+145），随列宽同步改 -->
      <a-table
        :data-source="result?.items ?? []"
        :row-key="(r: any) => `${r.dbName ?? ''}.${r.fingerprint}`"
        :pagination="false"
        :scroll="{ x: 1673 + dbColW + TIME_COL_W * 2 }"
        size="small"
      >
        <a-table-column title="Sıra" :width="48" align="center" fixed="left">
          <template #default="{ index }">{{ index + 1 }}</template>
        </a-table-column>
        <a-table-column title="SQL ifadesi" :width="380" fixed="left">
          <template #default="{ record }">
            <a style="word-break: break-all" :title="record.sqlText || `Parmak izi ${record.fingerprint}`" @click="showDetail(record)">{{ (record.sqlText || `(Parmak izi ${record.fingerprint.slice(0, 16)}…)`).slice(0, 120) }}</a>
          </template>
        </a-table-column>
        <a-table-column title="Veritabanı" :width="dbColW" ellipsis>
          <template #default="{ record }">{{ record.dbName ?? '-' }}</template>
        </a-table-column>
        <a-table-column title="Çalıştırma sayısı" data-index="executionCount" :width="150" :sorter="(a: any, b: any) => a.executionCount - b.executionCount">
          <template #default="{ record }">
            <div :title="`${fmtNum(record.executionCount)} (Toplamdaki pay ${fmtPercent(record.executionCountPercent ?? 0, 2)})`">
              {{ fmtNum(record.executionCount) }}
              <span class="text-tertiary">{{ fmtPct(record.executionCountPercent) }}</span>
            </div>
          </template>
        </a-table-column>
        <a-table-column title="Toplam süre" data-index="totalElapsedMs" :width="150" :sorter="(a: any, b: any) => a.totalElapsedMs - b.totalElapsedMs">
          <template #default="{ record }">
            <div :title="`Toplam süre ${fmtMsUnit(record.totalElapsedMs)} (Toplamdaki pay ${fmtPercent(record.totalElapsedPercent ?? 0, 2)})`">
              <span :style="metric === 'total' ? 'font-weight: 600' : ''">{{ fmtMsUnit(record.totalElapsedMs) }}</span>
              <span class="text-tertiary">{{ fmtPct(record.totalElapsedPercent) }}</span>
            </div>
          </template>
        </a-table-column>
        <a-table-column title="Ortalama süre" data-index="avgElapsedMs" :width="95" :sorter="(a: any, b: any) => a.avgElapsedMs - b.avgElapsedMs">
          <template #default="{ text }">
            <span :style="metric === 'avg' ? 'font-weight: 600' : ''">{{ fmtMsUnit(text) }}</span>
          </template>
        </a-table-column>
        <a-table-column title="En uzun süre" data-index="maxElapsedMs" :width="95" :sorter="(a: any, b: any) => a.maxElapsedMs - b.maxElapsedMs">
          <template #default="{ text }">{{ fmtMsUnit(text) }}</template>
        </a-table-column>
        <a-table-column title="Toplam CPU" data-index="totalCpuMs" :width="150" :sorter="(a: any, b: any) => a.totalCpuMs - b.totalCpuMs">
          <template #default="{ record }">
            <div :title="`Toplam CPU ${fmtMsUnit(record.totalCpuMs)} (Toplamdaki pay ${fmtPercent(record.totalCpuPercent ?? 0, 2)})`">
              {{ fmtMsUnit(record.totalCpuMs) }}
              <span class="text-tertiary">{{ fmtPct(record.totalCpuPercent) }}</span>
            </div>
          </template>
        </a-table-column>
        <a-table-column title="Ortalama CPU" data-index="avgCpuMs" :width="95" :sorter="(a: any, b: any) => a.avgCpuMs - b.avgCpuMs">
          <template #default="{ text }">{{ fmtMsUnit(text) }}</template>
        </a-table-column>
        <a-table-column title="Mantıksal okuma" data-index="totalLogicalReads" :width="150" :sorter="(a: any, b: any) => a.totalLogicalReads - b.totalLogicalReads">
          <template #default="{ record }">
            <div :title="`Mantıksal okuma ${fmtNum(record.totalLogicalReads)} (Toplamdaki pay ${fmtPercent(record.logicalReadsPercent ?? 0, 2)})`">
              {{ fmtNum(record.totalLogicalReads) }}
              <span class="text-tertiary">{{ fmtPct(record.logicalReadsPercent) }}</span>
            </div>
          </template>
        </a-table-column>
        <a-table-column title="Fiziksel okuma" data-index="totalPhysicalReads" :width="90" :sorter="(a: any, b: any) => a.totalPhysicalReads - b.totalPhysicalReads">
          <template #default="{ text }">{{ fmtNum(text) }}</template>
        </a-table-column>
        <a-table-column title="Toplam yazma" data-index="totalWrites" :width="90" :sorter="(a: any, b: any) => a.totalWrites - b.totalWrites">
          <template #default="{ text }">{{ fmtNum(text) }}</template>
        </a-table-column>
        <a-table-column title="İlk görülme" :width="TIME_COL_W">
          <template #default="{ record }">{{ fmtTime(record.firstSeenUtc) }}</template>
        </a-table-column>
        <a-table-column title="Son çalıştırma" :width="TIME_COL_W">
          <template #default="{ record }">{{ fmtTime(record.lastSeenUtc) }}</template>
        </a-table-column>
        <a-table-column title="İşlemler" :width="180" fixed="right">
          <template #default="{ record }">
            <a-space>
              <a-tooltip :title="record.fingerprint">
                <a @click="copyFingerprint(record.fingerprint)">Parmak izi</a>
              </a-tooltip>
              <a v-if="!noPlan" @click="showPlan(record.fingerprint)">Plan</a>
              <a-popconfirm
                title="Bu sorgu tüm örneklerde hariç tutulsun mu?"
                ok-text="Hariç tut"
                @confirm="exclude(record)"
              >
                <a class="danger-link">Hariç tut</a>
              </a-popconfirm>
            </a-space>
          </template>
        </a-table-column>
      </a-table>
        </a-tab-pane>

        <a-tab-pane v-if="!noPlan" key="changes" tab="Plan değişikliği">
          <a-alert
            v-if="!changesLoading && changes.length === 0"
            type="info"
            show-icon
            style="margin-bottom: 16px"
            message="Plan değişikliği yok. Toplama 5 dakikada bir çalışır. İlk tur referans oluşturur. Aynı parmak izi için plan özeti (plan_hash) değiştiğinde olay kaydedilir."
          />
          <a-table
            :data-source="changes"
            :row-key="(r: any) => r.id"
            :loading="changesLoading"
            :pagination="false"
            :scroll="{ x: 1240 + changeDbColW + TIME_COL_W }"
            size="small"
          >
            <a-table-column title="Değişiklik zamanı" :width="TIME_COL_W" fixed="left">
              <template #default="{ record }">{{ fmtTime(record.changedAtUtc) }}</template>
            </a-table-column>
            <a-table-column title="SQL ifadesi" :width="360">
              <template #default="{ record }">
                <a :title="record.sqlText || `Parmak izi ${record.fingerprint}`" @click="showChangeDetail(record)">{{ (record.sqlText || `(Parmak izi ${record.fingerprint.slice(0, 16)}…)`).slice(0, 100) }}</a>
              </template>
            </a-table-column>
            <a-table-column title="Veritabanı" :width="changeDbColW" ellipsis>
              <template #default="{ record }">{{ record.dbName ?? '-' }}</template>
            </a-table-column>
            <a-table-column title="Ortalama süre (önce → sonra)" :width="180">
              <template #default="{ record }">{{ fmtMsUnit(record.oldAvgElapsedMs) }} → {{ fmtMsUnit(record.newAvgElapsedMs) }}</template>
            </a-table-column>
            <a-table-column title="Kat" :width="130">
              <template #default="{ record }">
                <a-space :size="4">
                  <a-tag :color="ratioColor(record.elapsedRatio)">{{ ratioText(record.elapsedRatio) }}</a-tag>
                  <a-tag v-if="lowSample(record)" color="default">Az örnek</a-tag>
                </a-space>
              </template>
            </a-table-column>
            <a-table-column title="Ortalama CPU (önce → sonra)" :width="150">
              <template #default="{ record }">{{ fmtMsUnit(record.oldAvgWorkerMs) }} → {{ fmtMsUnit(record.newAvgWorkerMs) }}</template>
            </a-table-column>
            <a-table-column title="Ortalama mantıksal okuma (önce → sonra)" :width="160">
              <template #default="{ record }">{{ record.oldAvgReads == null ? '-' : fmtNum(record.oldAvgReads) }} → {{ record.newAvgReads == null ? '-' : fmtNum(record.newAvgReads) }}</template>
            </a-table-column>
            <a-table-column title="Plan özeti (önce → sonra)" :width="170">
              <template #default="{ record }">
                <span :title="`${record.oldPlanHash ?? ''} → ${record.newPlanHash}`" style="font-family: consolas, monospace; font-size: 12px">{{ (record.oldPlanHash ?? '').slice(0, 8) }} → {{ record.newPlanHash.slice(0, 8) }}</span>
              </template>
            </a-table-column>
            <a-table-column title="İşlemler" :width="90" fixed="right">
              <template #default="{ record }">
                <a @click="showPlan(record.fingerprint)">Planı göster</a>
              </template>
            </a-table-column>
          </a-table>
        </a-tab-pane>
      </a-tabs>

      <!-- SQL 详情弹窗 -->
      <SqlDetailModal
        v-model:open="detailOpen"
        :title="detailRow ? `Parmak izi ${detailRow.fingerprint.slice(0, 16)}…` : ''"
        :sql="detailSql"
      >
        <template #meta>
          <template v-if="detailChangeRow">
            {{ detailChangeRow.dbName ?? '-' }}  |  Değişiklik {{ fmtTime(detailChangeRow.changedAtUtc) }}  |  Ortalama süre {{ fmtMsUnit(detailChangeRow.oldAvgElapsedMs) }} → {{ fmtMsUnit(detailChangeRow.newAvgElapsedMs) }}  |  Çalıştırma sayısı {{ detailChangeRow.oldExecCount ?? '-' }} → {{ detailChangeRow.newExecCount ?? '-' }}
          </template>
          <template v-else-if="detailRankRow">
            {{ detailRankRow.dbName ?? '-' }}  |  Çalıştırma {{ fmtNum(detailRankRow.executionCount) }} kez  |  Toplam süre {{ fmtMsUnit(detailRankRow.totalElapsedMs) }}  |  Ortalama {{ fmtMsUnit(detailRankRow.avgElapsedMs) }}  |  En yüksek {{ fmtMsUnit(detailRankRow.maxElapsedMs) }}  |  Mantıksal okuma {{ fmtNum(detailRankRow.totalLogicalReads) }}
          </template>
        </template>
      </SqlDetailModal>

      <!-- 指纹黑名单管理弹窗 -->
      <a-modal v-model:open="exclusionOpen" title="Hariç tutulan sorgular (tüm örnekler)" :width="720" :footer="null">
        <a-table
          :data-source="exclusions"
          :row-key="(r: any) => r.id"
          :loading="exclusionLoading"
          :pagination="false"
          :scroll="{ x: 640 }"
          size="small"
        >
          <a-table-column title="Parmak izi" :width="150">
            <template #default="{ record }"><EllipsisText :text="record.fingerprint" viewer-title="Parmak izi" mono /></template>
          </a-table-column>
          <a-table-column title="SQL parçası">
            <template #default="{ record }"><EllipsisText :text="record.sqlHead" viewer-title="SQL parçası" /></template>
          </a-table-column>
          <a-table-column title="Hariç tutma zamanı" :width="TIME_COL_W">
            <template #default="{ record }">{{ fmtTime(record.createdAt) }}</template>
          </a-table-column>
          <a-table-column title="İşlemler" :width="80">
            <template #default="{ record }">
              <a-popconfirm title="Bu sorgu yeniden gösterilsin mi?" ok-text="Geri yükle" @confirm="restore(record.id)">
                <a>Geri yükle</a>
              </a-popconfirm>
            </template>
          </a-table-column>
        </a-table>
      </a-modal>

      <!-- 执行计划弹窗（版本与变更 / 计划树 / XML 原文） -->
      <a-modal
        v-model:open="planOpen"
        :title="`Yürütme planı  |  Parmak izi ${planFp.slice(0, 16)}…`"
        :width="1000"
        :footer="null"
      >
        <a-spin :spinning="planLoading || treeLoading">
          <a-tabs v-model:active-key="planDetailTab">
            <a-tab-pane key="versions" tab="Plan sürümleri ve değişiklikler">
              <template v-if="planResult">
                <div v-if="planResult.changes.length === 0" class="text-tertiary" style="margin-bottom: 8px">
                  Plan değişikliği kaydı yok. İlk örnek referans olarak kullanılır.
                </div>
                <a-table
                  v-if="planResult.changes.length > 0"
                  :data-source="planResult.changes"
                  :row-key="(r: any) => r.id"
                  :pagination="false"
                  size="small"
                  style="margin-bottom: 16px"
                >
                  <a-table-column title="Değişiklik zamanı" :width="TIME_COL_W">
                    <template #default="{ record }">{{ fmtTime(record.changedAtUtc) }}</template>
                  </a-table-column>
                  <a-table-column title="Plan özeti (önce → sonra)" :width="150">
                    <template #default="{ record }">
                      <span :title="`${record.oldPlanHash ?? ''} → ${record.newPlanHash}`" style="font-family: consolas, monospace; font-size: 12px">{{ (record.oldPlanHash ?? '').slice(0, 8) }} → {{ record.newPlanHash.slice(0, 8) }}</span>
                    </template>
                  </a-table-column>
                  <a-table-column title="Ortalama süre" :width="120">
                    <template #default="{ record }">{{ fmtMsUnit(record.oldAvgElapsedMs) }} → {{ fmtMsUnit(record.newAvgElapsedMs) }}</template>
                  </a-table-column>
                  <a-table-column title="Ortalama CPU" :width="120">
                    <template #default="{ record }">{{ fmtMsUnit(record.oldAvgWorkerMs) }} → {{ fmtMsUnit(record.newAvgWorkerMs) }}</template>
                  </a-table-column>
                  <a-table-column title="Ortalama mantıksal okuma" :width="130">
                    <template #default="{ record }">{{ record.oldAvgReads == null ? '-' : fmtNum(record.oldAvgReads) }} → {{ record.newAvgReads == null ? '-' : fmtNum(record.newAvgReads) }}</template>
                  </a-table-column>
                  <a-table-column title="Çalıştırma sayısı" :width="120">
                    <template #default="{ record }">{{ record.oldExecCount ?? '-' }} → {{ record.newExecCount ?? '-' }}</template>
                  </a-table-column>
                </a-table>

                <div style="font-weight: 600; margin-bottom: 8px">Plan sürümleri (ağaç veya XML için satıra tıklayın)</div>
                <a-table
                  :data-source="planResult.items"
                  :row-key="(r: any) => r.planId"
                  :pagination="false"
                  size="small"
                  :custom-row="(r: any) => ({ onClick: () => { planDetailTab = 'tree'; selectPlan(r.planId) } })"
                  :row-class-name="(r: any) => (r.planId === selectedPlanId ? 'ant-table-row-selected' : '')"
                >
                  <a-table-column title="Derleme zamanı" :width="TIME_COL_W">
                    <template #default="{ record }">{{ fmtTime(record.compileTimeUtc) }}</template>
                  </a-table-column>
                  <a-table-column title="Plan özeti" :width="120">
                    <template #default="{ record }">
                      <span :title="record.queryPlanHash" style="font-family: consolas, monospace; font-size: 12px">{{ record.queryPlanHash.slice(0, 10) }}…</span>
                    </template>
                  </a-table-column>
                  <a-table-column title="Çalıştırma sayısı" data-index="executionCount" :width="90">
                    <template #default="{ text }">{{ fmtNum(text) }}</template>
                  </a-table-column>
                  <a-table-column title="Ortalama süre" :width="90">
                    <template #default="{ record }">{{ fmtMsUnit(record.avgElapsedMs) }}</template>
                  </a-table-column>
                  <a-table-column title="Ortalama CPU" :width="90">
                    <template #default="{ record }">{{ fmtMsUnit(record.avgWorkerMs) }}</template>
                  </a-table-column>
                  <a-table-column title="Ortalama mantıksal okuma" :width="100">
                    <template #default="{ record }">{{ record.avgReads == null ? '-' : fmtNum(record.avgReads) }}</template>
                  </a-table-column>
                  <a-table-column title="İlk görülme" :width="TIME_COL_W">
                    <template #default="{ record }">{{ fmtTime(record.firstSeenUtc) }}</template>
                  </a-table-column>
                  <a-table-column title="Son görülme" :width="TIME_COL_W">
                    <template #default="{ record }">{{ fmtTime(record.lastSeenUtc) }}</template>
                  </a-table-column>
                  <a-table-column title="Plan" :width="70">
                    <template #default="{ record }">{{ record.hasXml ? 'Arşiv' : '-' }}</template>
                  </a-table-column>
                </a-table>
              </template>
            </a-tab-pane>

            <a-tab-pane key="tree" tab="Plan ağacı">
              <!-- 空态分开报：计划未留存（无法解析）/ 树解析为空（可切 XML 原文）；文本计划直接展示 -->
              <a-alert
                v-if="!treeLoading && !selectedHasXml"
                type="info"
                show-icon
                message="Plan arşivlenmedi. Önbellekten kaldırılmış veya 1 MB sınırını aşmış olabilir. Listeden başka bir sürüm seçin."
              />
              <div
                v-else-if="isTextPlan"
                class="plan-text"
              ><pre>{{ planXml }}</pre></div>
              <a-alert
                v-else-if="!treeLoading && planTree.length === 0"
                type="info"
                show-icon
                message="Plan ağacı oluşturulamadı. Kaydedilen XML’i Ham XML sekmesinde görebilirsiniz."
              />
              <div v-else style="max-height: 480px; overflow: auto; background: var(--bg-body); padding: 8px; border-radius: 6px">
                <PlanTreeNode v-for="(t, i) in planTree" :key="i" :node="t" />
              </div>
            </a-tab-pane>

            <a-tab-pane key="xml" tab="Ham XML">
              <a-alert v-if="!selectedHasXml" type="info" show-icon message="Plan arşivlenmedi. Önbellekten kaldırılmış veya 1 MB sınırını aşmış olabilir." />
              <SqlText v-else-if="planXml" :text="planXml" :max-height="480" />
              <a-alert v-else type="info" show-icon message="Listeden bir plan sürümü seçin." />
            </a-tab-pane>
          </a-tabs>
        </a-spin>
      </a-modal>
    </a-card>
  </div>
</template>

<style scoped>
/* 文本计划（无 XML 时的 text_query_plan 兜底）：等宽保留缩进，即树形展示 */
.plan-text {
  max-height: 480px;
  overflow: auto;
  background: var(--bg-body);
  padding: 8px;
  border-radius: 6px;
}

.plan-text pre {
  margin: 0;
  font-family: consolas, monospace;
  font-size: 12px;
}

/* 危险操作链接（排除 SQL） */
.danger-link {
  color: var(--danger-text);
}
</style>
