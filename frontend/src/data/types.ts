/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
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
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

/** 排水设施轮次内的清疏凭据、回涌、转办单与轨迹结构。 */
export type CleaningEvidence = {
  凭据号: string
  清疏时间: string
  签字班次: string
  清疏人: string
  签字时间: string
}

export type SurgeRecord = {
  回涌单号: string
  发现时间: string
  发现班次: string
  登记时间: string
  处置状态: string
  处置时间: string | null
  处置班次: string | null
  关联转办单: string
  续办状态: string | null
}

export type ReferralOrder = {
  转办单号: string
  回涌单号: string
  设施编号: string
  轮次号: number
  发现时间: string
  发现班次: string
  可办班次: string
  单据状态: string
  处置时间: string | null
  续办标记: string | null
}

export type RoundTrace = {
  动作: string
  时间: string
  班次: string
  说明: string
}

export type DrainageRow = EntryRow & {
  设施编号: string
  轮次号: number
  上一轮编号: number | null
  可入场班次: string | null
  清疏凭据: CleaningEvidence[]
  回涌记录: SurgeRecord[]
  转办单: ReferralOrder[]
  轮次轨迹: RoundTrace[]
  复查信息: { 复查时间: string; 复查班次: string } | null
}

export type PatrolRow = EntryRow & {
  巡查编号?: string
  巡查路线?: string
  发现异常?: string
  转办单号?: string
  来源?: string
  处置状态?: string
  处置班次?: string
  处置时间?: string
}
