/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    listImages: function () {
      return http.get('/content_image/get_list');
    },
    deleteImages: function (ids) {
      return http.post('/content_image/del', { ids: ids });
    }
  });
})(window);
