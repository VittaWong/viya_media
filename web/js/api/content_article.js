/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    listArticle: function () {
      return http.get('/content_article/get_list');
    },
    createArticle: function (data) {
      return http.post('/content_article/add', data);
    },
    getArticle: function (id) {
      return http.post('/content_article/get', { id: id });
    },
    updateArticle: function (id, data) {
      return http.post('/content_article/edit', Object.assign({ id: id }, data));
    },
    deleteArticle: function (id) {
      return http.post('/content_article/del', { id: id });
    },
    setArticleImageGenerated: function (ids, enabled) {
      return http.post('/content_article/image_generated/set', { ids: ids, enabled: enabled });
    },
    setArticleCdnUploaded: function (ids, enabled) {
      return http.post('/content_article/cdn_uploaded/set', { ids: ids, enabled: enabled });
    },
    generateArticleImages: function (items) {
      return http.post('/content_article/generate_image', { items: items });
    },
    uploadArticleCdn: function (ids) {
      return http.post('/content_article/upload_cdn', { ids: ids });
    }
  });
})(window);
