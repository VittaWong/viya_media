export default {
  async fetch(request, env) {
    const { pathname } = new URL(request.url);

    if (pathname === "/api/health") {
      const row = await env.DB.prepare("SELECT 1 AS ok").first();
      return new Response(JSON.stringify(row), {
        headers: { "content-type": "application/json; charset=utf-8" },
      });
    }

    return env.ASSETS.fetch(request);
  },
};
