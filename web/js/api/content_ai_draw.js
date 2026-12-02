/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    listContentAiDraw: function (filters) {
      var params = {};
      var source = filters && typeof filters === 'object' && !Array.isArray(filters)
        ? filters
        : { generated: filters };
      ['generated', 'xiaohongshu', 'product'].forEach(function (key) {
        var value = source[key];
        if (value !== undefined && value !== null && value !== 'all') {
          params[key] = value;
        }
      });
      return http.get('/content_ai_draw/get_list', { params: params });
    },
    importContentAiDraw: function () {
      return http.post('/content_ai_draw/import');
    },
    createContentAiDraw: function (data) {
      return http.post('/content_ai_draw/add', data);
    },
    updateContentAiDraw: function (data) {
      return http.post('/content_ai_draw/edit', data);
    },
    setContentAiDrawGenerated: function (ids, generated) {
      return http.post('/content_ai_draw/set_generated', { ids: ids, generated: generated });
    },
    setContentAiDrawFlag: function (ids, field, value) {
      return http.post('/content_ai_draw/set_flag', { ids: ids, field: field, value: value });
    },
    deleteContentAiDraw: function (ids) {
      return http.post('/content_ai_draw/del', { ids: ids });
    },
    generateImagesFromContentAiDraw: function (ids, setting, extra) {
      return http.post(
        '/content_ai_draw/generate',
        Object.assign({ ids: ids }, setting || {}),
        Object.assign({ timeout: 120000 }, extra || {})
      );
    },
    publishContentAiDraw: function (ids, extra) {
      extra = extra || {};
      return http.post(
        '/content_ai_draw/publish',
        { ids: ids, image_path: extra.image_path || '', title: extra.title || '', content: extra.content || '', tag: extra.tag || '' },
        Object.assign({ timeout: 300000 }, extra.cancelToken ? { cancelToken: extra.cancelToken } : {})
      );
    },
    uploadContentAiDrawPan: function (ids, extra) {
      extra = extra || {};
      return http.post(
        '/content_ai_draw/upload_pan',
        { ids: ids, cookie: extra.cookie || '' },
        Object.assign({ timeout: 180000 }, extra.cancelToken ? { cancelToken: extra.cancelToken } : {})
      );
    }
  });
})(window);
