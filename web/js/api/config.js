/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    getAppInfo: function () {
      return http.get('/config/get_app_info');
    },
    getConfigList: function () {
      return http.get('/config/get_list');
    },
    saveCatalogPaths: function (paths) {
      return http.post('/config/edit_paths', { paths: paths });
    },
    resetCatalogPaths: function () {
      return http.post('/config/reset_paths');
    },
    getConfig: function () {
      return http.get('/config/get');
    },
    editConfig: function (payload) {
      return http.post('/config/edit', payload || {});
    },
    resetComfyuiSetting: function () {
      return http.post('/config/reset_comfyui');
    },
    openDirectory: function (payload) {
      return http.post('/config/open', payload);
    },
    getMaterialCounts: function () {
      return http.get('/config/get_counts');
    }
  });
})(window);
