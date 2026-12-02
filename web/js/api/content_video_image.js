/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    listVideoImages: function () {
      return http.get('/content_video_image/get_list');
    },
    deleteVideoImages: function (paths) {
      return http.post('/content_video_image/del', { ids: paths });
    }
  });
})(window);
