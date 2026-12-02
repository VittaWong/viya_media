/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    getXhsAccount: function () {
      return http.get('/xhs_account/get');
    },
    editXhsAccount: function (payload) {
      return http.post('/xhs_account/edit', payload || {});
    },
    openXhsAccountLogin: function (id) {
      return http.post('/xhs_account/open_login', { id: id || '' }, { timeout: 120000 });
    },
    saveXhsAccountLogin: function (id) {
      return http.post('/xhs_account/save_login', { id: id || '' }, { timeout: 60000 });
    }
  });
})(window);
