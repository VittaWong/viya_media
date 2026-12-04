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

async function configMap(env) {
  const rows = await all(env, 'SELECT key, value FROM config')
  const result = {}
  for (const row of rows) {
    result[row.key] = parseJson(row.value)
  }
  return result
}

async function handleConfig(request, env, action) {
  if (action === 'get_app_info') {
    return json({ name: APP_NAME, version: APP_VERSION })
  }

  if (action === 'get_list') {
    const rows = await all(env, 'SELECT key, label, value, updated_at FROM config ORDER BY key')
    const list = rows.map((row) => ({
      key: row.key,
      label: row.label || '',
      value: parseJson(row.value),
      updated_at: row.updated_at || '',
    }))
    return json({ list, counts: list.length })
  }

  if (action === 'get') {
    return json(await configMap(env))
  }

  if (action === 'edit') {
    const body = await readBody(request)
    const keys = Object.keys(body)
    if (!keys.length) return fail('请提供要保存的配置')
    for (const key of keys) {
      const value = body[key]
      const serialized = typeof value === 'string' ? value : JSON.stringify(value)
      const existing = await first(env, 'SELECT label FROM config WHERE key = ?', [key])
      await run(
        env,
        'INSERT OR REPLACE INTO config (key, label, value, updated_at) VALUES (?, ?, ?, datetime("now"))',
        [key, existing?.label || key, serialized],
      )
    }
    return json(await configMap(env), '配置已保存')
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
  if (action === 'get_draft_template_sequence') return json(['random'])
  return fail('字典接口不存在', 404)
}

async function genericCrud(request, env, resource, action, method) {
  if (!ALLOWED_TABLES.has(resource)) return fail('接口不存在', 404)
  const table = quote(resource)
  const cols = await columns(env, resource)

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
    const sql = `INSERT OR REPLACE INTO ${table} (${keys.map(quote).join(',')}) VALUES (${placeholders})`
    const result = await run(env, sql, keys.map((key) => body[key]))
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
    const placeholders = ids.map(() => '?').join(',')
    await run(
      env,
      `UPDATE ${table} SET enabled = ?, updated_at = datetime("now") WHERE id IN (${placeholders})`,
      [body.enabled ? 1 : 0, ...ids],
    )
    return json({ updated: ids.length }, `已将 ${ids.length} 条记录设为${body.enabled ? '启用' : '不启用'}`)
  }

  if (method === 'GET') {
    const row = await first(env, `SELECT * FROM ${table} LIMIT 1`)
    return json(row || {})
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
  const action = parts[2] || ''

  if (resource === 'config') return handleConfig(request, env, action)
  if (resource === 'dict') return handleDict(request, env, action, url)
  return genericCrud(request, env, resource, action, method)
}
