import { handleApi } from './api/index.js'

export default {
  async fetch(request, env) {
    const url = new URL(request.url)
    if (url.pathname.startsWith('/api')) {
      return handleApi(request, env, url)
    }
    return env.ASSETS.fetch(request)
  },
}
