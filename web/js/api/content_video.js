/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    listVideos: function () {
      return http.get('/content_video/get_list');
    },
    deleteVideos: function (ids) {
      return http.post('/content_video/del', { ids: ids });
    }
  });
})(window);
