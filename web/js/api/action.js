/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    startVideoAction: function (payload) {
      return http.post('/action/add_video', payload);
    },
    startDraftAction: function (payload) {
      return http.post('/action/add_draft', payload);
    },
    startImageAction: function (payload) {
      return http.post('/action/add_image', payload);
    },
    startMusicAction: function (payload) {
      return http.post('/action/add_music', payload);
    },
    getAction: function (actionId) {
      return http.get('/action/get', { params: { id: actionId } });
    },
    cancelAction: function (actionId) {
      return http.post('/action/cancel', { id: actionId });
    }
  });
})(window);
