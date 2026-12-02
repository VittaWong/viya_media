/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    listMusicTexts: function () {
      return http.get('/content_music_text/get_list');
    },
    importMusicTexts: function () {
      return http.post('/content_music_text/import');
    },
    readMusicTextsContent: function (ids) {
      return http.post('/content_music_text/get_content', { ids: ids });
    },
    deleteMusicTexts: function (ids) {
      return http.post('/content_music_text/del', { ids: ids });
    },
    updateMusicText: function (data) {
      return http.post('/content_music_text/edit', data);
    },
    createMusicText: function (data) {
      return http.post('/content_music_text/add', data);
    }
  });
})(window);
