/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    listArticleTemplate: function () {
      return http.get('/template_article/get_list');
    },
    editArticleTemplate: function (data) {
      return http.post('/template_article/edit', data);
    },
    syncArticleTemplate: function () {
      return http.post('/template_article/sync');
    },
    openArticleTemplateDir: function () {
      return http.post('/template_article/open');
    }
  });
})(window);
