/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    listScripts: function () {
      return http.get('/content_video_text/get_list');
    },
    importScripts: function () {
      return http.post('/content_video_text/import');
    },
    createScript: function (data) {
      return http.post('/content_video_text/add', data);
    },
    updateScript: function (id, data) {
      return http.post('/content_video_text/edit', Object.assign({ id: id }, data));
    },
    setScriptsEnabled: function (ids, enabled) {
      return http.post('/content_video_text/set_enabled', { ids: ids, enabled: enabled });
    },
    deleteScript: function (id) {
      return http.post('/content_video_text/del', { id: id });
    }
  });
})(window);
