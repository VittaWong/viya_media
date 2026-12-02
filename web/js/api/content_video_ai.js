/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    listVideoAiScripts: function () {
      return api.http.get('/content_video_ai/get_list');
    },
    importVideoAiScripts: function () {
      return api.http.post('/content_video_ai/import');
    },
    createVideoAiScript: function (data) {
      return api.http.post('/content_video_ai/add', data);
    },
    updateVideoAiScript: function (id, data) {
      return api.http.post('/content_video_ai/edit', Object.assign({ id: id }, data));
    },
    setVideoAiScriptsEnabled: function (ids, enabled) {
      return api.http.post('/content_video_ai/set_enabled', { ids: ids, enabled: enabled });
    },
    setVideoAiScriptsGenerated: function (ids, generated) {
      return api.http.post('/content_video_ai/set_generated', { ids: ids, enabled: generated });
    },
    setVideoAiScriptsVideoGenerated: function (ids, generated) {
      return api.http.post('/content_video_ai/set_video_generated', { ids: ids, enabled: generated });
    },
    generateVideoAiScripts: function (ids, setting, extra) {
      return http.post(
        '/content_video_ai/generate_image',
        Object.assign({ ids: ids }, setting || {}),
        Object.assign({ timeout: 120000 }, extra || {})
      );
    },
    generateVideoAiVideos: function (ids, setting, extra) {
      return http.post(
        '/content_video_ai/generate_video',
        Object.assign({ ids: ids }, setting || {}),
        Object.assign({ timeout: 120000 }, extra || {})
      );
    },
    deleteVideoAiScript: function (id) {
      return api.http.post('/content_video_ai/del', { id: id });
    }
  });
})(window);
