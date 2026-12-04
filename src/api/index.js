import { DICT_OPTIONS } from './dict-options.js'

const APP_NAME = 'Viya 批量创作'
const APP_VERSION = '0.4.0'

const ALLOWED_TABLES = new Set([
  'config',
  'content_video_text',
  'content_video_ai',
  'content_article',
  'content_article_type',
  'content_article_person',
  'content_article_person_thing',
  'content_keyword',
  'content_article_refer',
  'content_article_hot',
  'content_music_text',
  'content_ai_draw',
  'template_music_prompt',
  'template_video_draft',
  'template_image_prompt',
  'template_video_draft_image_prompt',
  'template_article',
  'template_video_text',
  'cache_material_snapshots',
  'cache_media_durations',
  'content_image',
  'content_music',
  'content_video_image',
  'content_video',
  'content_video_draft_image',
])

const CATALOG_LABELS = {
  video_text_dir: '文案目录',
  video_dir: '视频目录',
  music_dir: '音乐目录',
  image_dir: '图片目录',
  video_image_dir: '视频图片目录',
  music_text_dir: '歌词目录',
  video_export_dir: '视频导出目录',
  image_export_dir: '图片导出目录',
  music_export_dir: '音乐导出目录',
  draft_dir: '剪映草稿目录',
  publish_dir: '发布目录',
}

const CATALOG_ALIASES = {
  文案目录: 'video_text_dir',
  视频目录: 'video_dir',
  音乐目录: 'music_dir',
  图片目录: 'image_dir',
  视频图片目录: 'video_image_dir',
  歌词目录: 'music_text_dir',
  视频导出目录: 'video_export_dir',
  图片导出目录: 'image_export_dir',
  音乐导出目录: 'music_export_dir',
  剪映草稿目录: 'draft_dir',
  发布目录: 'publish_dir',
}

const DEFAULT_CATALOG_PATHS = {
  video_text_dir: String.raw`H:\viya_media\source\文案`,
  video_dir: String.raw`H:\viya_media\source\视频`,
  music_dir: String.raw`H:\viya_media\source\音乐`,
  image_dir: String.raw`H:\viya_media\source\图片`,
  video_image_dir: String.raw`H:\viya_media\source\video_draft_image`,
  music_text_dir: String.raw`H:\viya_media\source\歌词`,
  video_export_dir: String.raw`H:\viya_media\导出\视频`,
  image_export_dir: String.raw`H:\viya_media\导出\图片`,
  music_export_dir: String.raw`H:\viya_media\source\歌曲`,
  draft_dir: String.raw`H:\JianyingPro Drafts`,
  publish_dir: String.raw`H:\同步盘\素材\AI绘图`,
}

const DEFAULT_COMFYUI_SETTING = {
  width: 1080,
  height: 1920,
  batch_size: 1,
  comfyui_path: String.raw`F:\comfyUI\ComfyUI`,
  output_path: String.raw`H:\viya_media\source\视频图片`,
  create_folder: true,
}

const CORS_HEADERS = {
  'access-control-allow-origin': '*',
  'access-control-allow-headers': 'content-type',
  'access-control-allow-methods': 'GET,POST,OPTIONS',
}

function json(data, message = '', code = 200, status = 200) {
  return new Response(JSON.stringify({ code, message, data }), {
    status,
    headers: {
      'content-type': 'application/json; charset=utf-8',
      ...CORS_HEADERS,
    },
  })
}

function fail(message, status = 400, data = null) {
  return json(data, message, status, status)
}

function quote(name) {
  return `"${String(name).replace(/"/g, '""')}"`
}

function parseJson(value) {
  if (value === null || value === undefined) return ''
  try {
    return JSON.parse(String(value))
  } catch {
    return String(value)
  }
}

function serialize(value) {
  if (typeof value === 'string') return value
  return JSON.stringify(value)
}

function bind(statement, params) {
  return params.length ? statement.bind(...params) : statement
}

async function all(env, sql, params = []) {
  const result = await bind(env.DB.prepare(sql), params).all()
  return result.results || []
}

async function first(env, sql, params = []) {
  return bind(env.DB.prepare(sql), params).first()
}

async function run(env, sql, params = []) {
  return bind(env.DB.prepare(sql), params).run()
}

async function readBody(request) {
  try {
    const body = await request.json()
    return body && typeof body === 'object' ? body : {}
  } catch {
    return {}
  }
}

async function columns(env, table) {
  const rows = await all(env, `PRAGMA table_info(${table})`)
  return rows.map((row) => row.name)
}

function chunk(items, size = 90) {
  const result = []
  for (let index = 0; index < items.length; index += size) {
    result.push(items.slice(index, index + size))
  }
  return result
}

async function saveSetting(env, key, value, label = '') {
  const existing = await first(env, 'SELECT label FROM config WHERE key = ?', [key])
  const finalLabel = label || CATALOG_LABELS[key] || existing?.label || String(key)
  await run(
    env,
    'INSERT OR REPLACE INTO config (key, label, value, updated_at) VALUES (?, ?, ?, datetime("now"))',
    [String(key), finalLabel, serialize(value)],
  )
}

async function deleteSetting(env, key) {
  await run(env, 'DELETE FROM config WHERE key = ?', [String(key)])
}

async function rawConfigValue(env, key) {
  const row = await first(env, 'SELECT value FROM config WHERE key = ?', [key])
  return row ? parseJson(row.value) : null
}

async function configList(env) {
  const rows = await all(env, 'SELECT key, label, value, updated_at FROM config ORDER BY key')
  const list = rows.map((row) => ({
    key: row.key,
    label: row.label || '',
    value: parseJson(row.value),
    updated_at: row.updated_at || '',
  }))
  return { list, counts: list.length }
}

async function configMap(env) {
  const rows = await all(env, 'SELECT key, value FROM config')
  const result = {}
  for (const row of rows) {
    if (row.key === 'xhs_account') {
      result[row.key] = publicXhsAccount(normalizeXhsAccount(parseJson(row.value)))
    } else {
      result[row.key] = parseJson(row.value)
    }
  }
  return result
}

function accountSlug(value) {
  const text = String(value || '')
    .trim()
    .replace(/[^\p{L}\p{N}_-]/gu, '-')
    .replace(/^[-_]+|[-_]+$/g, '')
  return text || 'account'
}

function defaultXhsAccount() {
  return {
    current_id: 'default',
    list: [{ id: 'default', name: '默认帐号', remark: '', storage_state: {} }],
  }
}

function normalizeXhsAccount(raw) {
  const data = raw && typeof raw === 'object' ? raw : {}
  const source = Array.isArray(data.list) && data.list.length ? data.list : defaultXhsAccount().list
  const seen = new Set()
  const list = []
  for (let index = 0; index < source.length; index += 1) {
    const item = source[index]
    if (!item || typeof item !== 'object') continue
    const name = String(item.name || '').trim() || `帐号${index + 1}`
    let id = accountSlug(item.id || name)
    if (seen.has(id)) id = `${id}-${index + 1}`
    seen.add(id)
    const storage = item.storage_state && typeof item.storage_state === 'object' ? item.storage_state : {}
    list.push({ id, name, remark: String(item.remark || '').trim(), storage_state: storage })
  }
  const finalList = list.length ? list : defaultXhsAccount().list
  let currentId = String(data.current_id || '').trim()
  if (!finalList.some((item) => item.id === currentId)) currentId = finalList[0].id
  return { current_id: currentId, list: finalList }
}

function publicXhsAccount(setting) {
  const normalized = normalizeXhsAccount(setting)
  return {
    current_id: normalized.current_id,
    list: normalized.list.map((item) => ({
      id: item.id,
      name: item.name,
      remark: item.remark,
      logged_in: Boolean(item.storage_state && Array.isArray(item.storage_state.cookies) && item.storage_state.cookies.length),
    })),
  }
}

async function getXhsAccount(env) {
  return normalizeXhsAccount(await rawConfigValue(env, 'xhs_account'))
}

async function setXhsAccount(env, raw) {
  const incoming = normalizeXhsAccount(raw)
  const existing = await getXhsAccount(env)
  const existingMap = new Map(existing.list.map((item) => [item.id, item]))
  for (const item of incoming.list) {
    if (item.storage_state && Array.isArray(item.storage_state.cookies) && item.storage_state.cookies.length) continue
    const old = existingMap.get(item.id)
    if (old && old.storage_state) item.storage_state = old.storage_state
  }
  await saveSetting(env, 'xhs_account', incoming, '小红书帐号')
  return incoming
}

function normalizeDrawId(value) {
  const text = String(value ?? '').trim()
  if (!text) return ''
  if (/^\d+$/.test(text)) return text.padStart(5, '0')
  return text
}

function videoAiIdFromRef(value) {
  const prefix = 'db://content_video_ai/'
  const text = String(value ?? '').trim()
  if (text.startsWith(prefix)) return text.slice(prefix.length)
  if (/^\d+$/.test(text)) return text
  return ''
}

async function updateByIds(env, table, field, ids, value) {
  let updated = 0
  for (const part of chunk(ids.map(String))) {
    if (!part.length) continue
    const placeholders = part.map(() => '?').join(',')
    const result = await run(
      env,
      `UPDATE ${quote(table)} SET ${quote(field)} = ?, updated_at = datetime("now") WHERE id IN (${placeholders})`,
      [value, ...part],
    )
    updated += Number(result.meta?.changes || 0)
  }
  return updated
}

async function deleteByIds(env, table, ids) {
  let deleted = 0
  for (const part of chunk(ids.map(String))) {
    if (!part.length) continue
    const placeholders = part.map(() => '?').join(',')
    const result = await run(env, `DELETE FROM ${quote(table)} WHERE id IN (${placeholders})`, part)
    deleted += Number(result.meta?.changes || 0)
  }
  return deleted
}

function sequenceKey(materialType) {
  return materialType === 'video' ? 'draft_template_index_video' : 'draft_template_index_image'
}

async function templateSequence(env, materialType) {
  const resolved = materialType === 'video' ? 'video' : 'image'
  const value = await rawConfigValue(env, sequenceKey(resolved))
  const template = typeof value === 'string' && value.trim() ? value.trim() : ''
  const numeric = Number(value)
  const index = Number.isInteger(numeric) && numeric >= 0 ? numeric : 0
  return {
    index,
    position: template ? index + 1 : 0,
    total: template ? 1 : 0,
    template,
    material_type: resolved,
  }
}

function normalizeCatalogKey(key) {
  return CATALOG_ALIASES[String(key)] || String(key)
}

async function handleConfig(request, env, action) {
  if (action === 'get_app_info') {
    return json({ name: APP_NAME, version: APP_VERSION })
  }

  if (action === 'get_list') {
    return json(await configList(env))
  }

  if (action === 'get') {
    return json(await configMap(env))
  }

  if (action === 'edit') {
    const body = await readBody(request)
    const keys = Object.keys(body)
    if (!keys.length) return fail('请提供要保存的配置')
    for (const key of keys) await saveSetting(env, key, body[key])
    return json(await configMap(env), '配置已保存')
  }

  if (action === 'edit_paths') {
    const body = await readBody(request)
    const paths = body.paths && typeof body.paths === 'object' ? body.paths : body
    const entries = Object.entries(paths)
    if (!entries.length) return fail('请提供要保存的目录配置')
    for (const [rawKey, rawValue] of entries) {
      const key = normalizeCatalogKey(rawKey)
      if (!(key in DEFAULT_CATALOG_PATHS)) continue
      await saveSetting(env, key, String(rawValue ?? ''), CATALOG_LABELS[key])
    }
    await deleteSetting(env, 'catalog_paths')
    return json(await configList(env), '目录配置已保存')
  }

  if (action === 'reset_paths') {
    for (const [key, value] of Object.entries(DEFAULT_CATALOG_PATHS)) {
      await saveSetting(env, key, value, CATALOG_LABELS[key])
    }
    await deleteSetting(env, 'catalog_paths')
    return json(await configList(env), '已恢复默认目录配置')
  }

  if (action === 'reset_comfyui') {
    await saveSetting(env, 'comfyui_setting', DEFAULT_COMFYUI_SETTING, 'ComfyUI 生图设置')
    return json(await configMap(env), '已恢复默认 ComfyUI 生图设置')
  }

  if (action === 'get_counts') {
    const names = [
      'content_video_text', 'content_video_ai', 'content_article',
      'content_keyword', 'content_ai_draw', 'template_music_prompt',
    ]
    const result = {}
    for (const name of names) {
      const row = await first(env, `SELECT COUNT(*) AS n FROM ${quote(name)}`)
      result[name] = row?.n || 0
    }
    return json(result)
  }

  return fail('配置接口不存在', 404)
}

async function handleDict(request, env, action, url) {
  if (action === 'get_options') return json(DICT_OPTIONS)
  if (action === 'get_default_video_setting') return json({})
  if (action === 'get_default_image_setting') return json({})

  if (action === 'get_draft_template_sequence') {
    return json(await templateSequence(env, url.searchParams.get('material_type') || ''))
  }

  if (action === 'edit_draft_template_sequence') {
    const body = await readBody(request)
    const template = String(body.template || '').trim()
    if (!template) return fail('请选择模板')
    const materialType = body.material_type === 'video' ? 'video' : 'image'
    await saveSetting(env, sequenceKey(materialType), template, '剪映模板顺序')
    return json(await templateSequence(env, materialType), '当前模板顺序已更新')
  }

  return fail('字典接口不存在', 404)
}

async function handleXhs(request, env, action) {
  if (action === 'get') {
    return json(publicXhsAccount(await getXhsAccount(env)))
  }
  if (action === 'edit') {
    const body = await readBody(request)
    const setting = await setXhsAccount(env, body)
    return json(publicXhsAccount(setting), '帐号设置已保存')
  }
  return fail('小红书帐号接口不存在', 404)
}

async function genericCrud(request, env, resource, action, method) {
  if (!ALLOWED_TABLES.has(resource)) return fail('接口不存在', 404)
  const table = quote(resource)
  const cols = await columns(env, resource)

  if (resource === 'content_article' && (action === 'image_generated/set' || action === 'cdn_uploaded/set')) {
    const body = await readBody(request)
    const ids = Array.isArray(body.ids) ? body.ids : []
    if (!ids.length) return fail('请选择要设置的文章')
    const field = action === 'image_generated/set' ? 'image_generated' : 'cdn_uploaded'
    const updated = await updateByIds(env, resource, field, ids, body.enabled ? 1 : 0)
    const status = action === 'image_generated/set'
      ? (body.enabled ? '已生成' : '未生成')
      : (body.enabled ? '已上传' : '未上传')
    const suffix = action === 'image_generated/set' ? '图片' : 'CDN'
    return json({ updated }, `已将 ${updated} 篇文章标记为${status}${suffix}`)
  }

  if (action === 'del_batch' && ['content_keyword', 'content_article_refer'].includes(resource)) {
    const body = await readBody(request)
    const ids = Array.isArray(body.ids) ? body.ids : (Array.isArray(body.person_ids) ? body.person_ids : [])
    if (!ids.length) return fail('请选择要删除的记录')
    const deleted = await deleteByIds(env, resource, ids)
    const label = resource === 'content_keyword' ? '条关键词' : '条仿文'
    return json({ deleted }, `已删除 ${deleted} ${label}`)
  }

  if (resource === 'content_ai_draw' && action === 'set_generated') {
    const body = await readBody(request)
    const ids = (Array.isArray(body.ids) ? body.ids : []).map(normalizeDrawId).filter(Boolean)
    if (!ids.length) return fail('请选择要更新的图片提示词')
    const updated = await updateByIds(env, resource, 'generated', ids, body.generated ? 1 : 0)
    return json({ updated }, '状态已更新')
  }

  if (resource === 'content_ai_draw' && action === 'set_flag') {
    const body = await readBody(request)
    const ids = (Array.isArray(body.ids) ? body.ids : []).map(normalizeDrawId).filter(Boolean)
    if (!ids.length) return fail('请选择要更新的图片提示词')
    const field = String(body.field || '').trim()
    if (!['generated', 'xiaohongshu', 'product'].includes(field)) return fail('不支持的状态字段')
    const updated = await updateByIds(env, resource, field, ids, body.value ? 1 : 0)
    return json({ updated }, '状态已更新')
  }

  if (resource === 'content_video_ai' && (action === 'set_generated' || action === 'set_video_generated')) {
    const body = await readBody(request)
    const ids = (Array.isArray(body.ids) ? body.ids : []).map(videoAiIdFromRef).filter(Boolean)
    if (!ids.length) return fail('请选择要设置的文案')
    const field = action === 'set_generated' ? 'image_generated' : 'video_generated'
    const updated = await updateByIds(env, resource, field, ids, body.enabled ? 1 : 0)
    const status = body.enabled ? '已生成' : '未生成'
    const message = action === 'set_video_generated'
      ? `已将 ${updated} 条文案标记为${status}视频`
      : `已将 ${updated} 条文案标记为${status}`
    return json({ updated }, message)
  }

  if (
    ['template_image_prompt', 'template_video_draft_image_prompt'].includes(resource) &&
    action === 'set_generated'
  ) {
    const body = await readBody(request)
    const ids = (Array.isArray(body.ids) ? body.ids : []).map(String)
    if (!ids.length) return fail('请选择要更新的提示词')
    await updateByIds(env, resource, 'generated', ids, body.generated ? 1 : 0)
    const list = await all(env, `SELECT * FROM ${table} ORDER BY rowid`)
    return json(list, '状态已更新')
  }

  if (action === 'get_list') {
    let rows = await all(env, `SELECT * FROM ${table} ORDER BY rowid DESC LIMIT 500`)
    if (resource === 'content_video_text') {
      rows = rows.map((row) => ({
        id: row.id,
        name: row.title,
        title: row.title,
        content: row.content,
        voiceover: row.voiceover,
        comment: row.comment,
        subtitle1: row.subtitle1,
        subtitle2: row.subtitle2,
        enabled: row.enabled,
      }))
    }
    return json({ list: rows, counts: rows.length })
  }

  if (action === 'get') {
    const body = await readBody(request)
    if (body.id === undefined || body.id === null || body.id === '') return fail('请提供 id')
    const row = await first(env, `SELECT * FROM ${table} WHERE id = ? LIMIT 1`, [body.id])
    if (!row) return fail('记录不存在', 404)
    return json(row)
  }

  if (action === 'add') {
    const body = await readBody(request)
    const now = new Date().toISOString().replace('T', ' ').slice(0, 19)
    if (cols.includes('created_at') && !body.created_at) body.created_at = now
    if (cols.includes('updated_at') && !body.updated_at) body.updated_at = now
    const keys = cols.filter((key) => key !== 'rowid' && body[key] !== undefined)
    if (!keys.length) return fail('没有可写入的字段')
    const placeholders = keys.map(() => '?').join(',')
    const result = await run(env, `INSERT OR REPLACE INTO ${table} (${keys.map(quote).join(',')}) VALUES (${placeholders})`, keys.map((key) => body[key]))
    return json({ id: body.id ?? result.meta?.last_row_id ?? null }, '已添加')
  }

  if (action === 'edit') {
    const body = await readBody(request)
    if (body.id === undefined || body.id === null || body.id === '') return fail('请提供 id')
    if (cols.includes('updated_at')) body.updated_at = new Date().toISOString().replace('T', ' ').slice(0, 19)
    const keys = cols.filter((key) => !['rowid', 'id'].includes(key) && body[key] !== undefined)
    if (!keys.length) return fail('没有可更新的字段')
    const sql = `UPDATE ${table} SET ${keys.map((key) => `${quote(key)} = ?`).join(',')} WHERE id = ?`
    await run(env, sql, [...keys.map((key) => body[key]), body.id])
    return json({ id: body.id }, '已更新')
  }

  if (action === 'del') {
    const body = await readBody(request)
    if (body.id === undefined || body.id === null || body.id === '') return fail('请提供 id')
    await run(env, `DELETE FROM ${table} WHERE id = ?`, [body.id])
    return json({}, '已删除')
  }

  if (action === 'set_enabled') {
    const body = await readBody(request)
    const ids = Array.isArray(body.ids) ? body.ids : []
    if (!ids.length) return fail('请选择要设置的记录')
    const updated = await updateByIds(env, resource, 'enabled', ids, body.enabled ? 1 : 0)
    return json({ updated }, `已将 ${updated} 条记录设为${body.enabled ? '启用' : '不启用'}`)
  }

  return fail('接口不存在', 404)
}

export async function handleApi(request, env, url) {
  const method = request.method
  if (method === 'OPTIONS') {
    return new Response(null, { status: 204, headers: CORS_HEADERS })
  }

  const parts = url.pathname.split('/').filter(Boolean)
  if (parts[0] !== 'api') return fail('Not Found', 404)

  if (parts.length === 1 || parts[1] === 'health') {
    return json({ name: APP_NAME, version: APP_VERSION })
  }

  const resource = parts[1]
  const action = parts.slice(2).join('/')

  if (resource === 'config') return handleConfig(request, env, action)
  if (resource === 'dict') return handleDict(request, env, action, url)
  if (resource === 'xhs_account') return handleXhs(request, env, action)
  return genericCrud(request, env, resource, action, method)
}
