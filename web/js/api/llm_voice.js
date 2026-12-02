/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    previewVoice: function (payload) {
      return http.post('/llm_voice/preview', payload);
    }
  });
})(window);
