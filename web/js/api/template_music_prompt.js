/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    getMusicTemplate: function () {
      return http.get('/template_music_prompt/get_list');
    },
    saveMusicTemplate: function (list) {
      return http.post('/template_music_prompt/edit', { list: list || [] });
    }
  });
})(window);
