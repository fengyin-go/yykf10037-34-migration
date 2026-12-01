import { request } from './client'

/** 事件换号对照联一行。 */
export interface EventNumberMapping {
  id: number
  stable_event_no: string
  disaster_event_id: number
  source_county: string
  legacy_event_no: number
  disaster_name: string
  import_credential: string
  status: string
}

/** 存量旧队伍出动记录一行。 */
export interface LegacyTeamDeploy {
  id: number
  source_county: string
  legacy_event_no: number
  队伍名称: string
  出动人数: number | null
  import_credential: string
  source_confirmed: boolean
  status: string
  disaster_event_id: number | null
  mapping_id: number | null
  migrated_at: string | null
  verify_note: string
}

export interface LegacyEventInput {
  source_county: string
  legacy_event_no: number
  disaster_name: string
  import_credential: string
  disaster_type?: string
  location?: string
  occurred_at?: string
}

export interface LegacyDeployInput {
  source_county: string
  legacy_event_no: number
  队伍名称: string
  import_credential: string
  source_confirmed: boolean
  出动人数?: number
}

export interface LegacyLookupResult {
  ok: boolean
  来源签发地: string
  legacy_event_no: number
  stable_event_no: string
  disaster_event_id: number
  disaster_name: string
  import_credential: string
  migrated_count: number
  pending_count: number
  legacy_deploys: Array<{
    legacy_deploy_id: number
    队伍名称: string
    status: string
    disaster_event_id: number | null
    import_credential: string
  }>
  current_team_deploys: Array<{
    team_deploy_id: number
    队伍名称: string
    status: string
    stable_event_no: string
  }>
  message: string
}

async function postJson(path: string, body: unknown): Promise<unknown> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  return await response.json()
}

async function getJson(path: string): Promise<unknown> {
  const response = await request(path)
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}))
    throw new Error(detail.detail ?? `接口返回 ${response.status}`)
  }
  return await response.json()
}

/** 导入旧灾害事件，建立稳定编号与对照联（幂等）。 */
export function importLegacyEvent(input: LegacyEventInput): Promise<unknown> {
  return postJson('/api/event-migration/legacy-events', input)
}

/** 导入旧队伍出动；来源不足自动置待核。 */
export function importLegacyDeploy(input: LegacyDeployInput): Promise<unknown> {
  return postJson('/api/event-migration/legacy-deploys', input)
}

/** 按对照联迁移全部待迁移存量出动；待核记录跳过。 */
export async function migrateLegacyRecords(): Promise<{
  migrated_deploys: number
  mappings_used: number
  skipped_pending: unknown[]
  message: string
}> {
  return (await postJson('/api/event-migration/migrate', {})) as never
}

/** 待核单补核后继续办理。 */
export function verifyPendingDeploy(
  legacyDeployId: number,
  sourceCounty: string,
  legacyEventNo: number,
  verifyNote: string,
): Promise<unknown> {
  return postJson(`/api/event-migration/legacy-deploys/${legacyDeployId}/verify`, {
    source_county: sourceCounty,
    legacy_event_no: legacyEventNo,
    verify_note: verifyNote,
  })
}

/** 旧号兼容查询：必须带签发地，避免重号歧义。 */
export async function lookupLegacyEvent(
  sourceCounty: string,
  legacyEventNo: number,
): Promise<LegacyLookupResult> {
  const query = new URLSearchParams({
    source_county: sourceCounty,
    legacy_event_no: String(legacyEventNo),
  })
  return (await getJson(`/api/event-migration/legacy-lookup?${query}`)) as LegacyLookupResult
}

/** 出具完整事件换号对照联。 */
export async function listMappings(): Promise<{ items: EventNumberMapping[]; total: number }> {
  return (await getJson('/api/event-migration/mappings')) as never
}

/** 列出存量旧出动，可按状态过滤。 */
export async function listLegacyDeploys(
  status?: string,
): Promise<{ items: LegacyTeamDeploy[]; total: number }> {
  const query = status ? `?status=${encodeURIComponent(status)}` : ''
  return (await getJson(`/api/event-migration/legacy-deploys${query}`)) as never
}
