/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    getCopywritingTemplate: function () {
      return http.get('/template_video_text/get_list');
    },
    saveCopywritingTemplate: function (templates) {
      return http.post('/template_video_text/edit', { template: templates });
    }
  });
})(window);
