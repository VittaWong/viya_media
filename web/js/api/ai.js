/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    generate: function (payload) {
      return http.post('/ai/generate', payload, { timeout: 180000 });
    }
  });
})(window);
