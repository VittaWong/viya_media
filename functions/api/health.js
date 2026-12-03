export async function onRequestGet({ env }) {
  // env.DB 对应在 Cloudflare Pages → 设置 → Bindings 中添加的 D1 绑定变量名
  const row = await env.DB.prepare("SELECT 1 AS ok").first();
  return new Response(JSON.stringify(row), {
    headers: { "content-type": "application/json; charset=utf-8" },
  });
}
