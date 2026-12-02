/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    listMusic: function () {
      return http.get('/content_music/get_list');
    },
    listAudio: function () {
      return http.get('/content_music/get_list_audio');
    },
    deleteMusic: function (ids) {
      return http.post('/content_music/del', { ids: ids });
    }
  });
})(window);
