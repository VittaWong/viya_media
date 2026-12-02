/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    getVideoDraftTemplate: function () {
      return http.get('/template_video_draft/get_list');
    },
    saveVideoDraftTemplate: function (templates) {
      return http.post('/template_video_draft/edit', { template: templates });
    }
  });
})(window);
