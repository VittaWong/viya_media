/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    listImagePrompts: function () {
      return http.get('/template_image_prompt/get_list');
    },
    importImagePrompts: function () {
      return http.post('/template_image_prompt/import');
    },
    createImagePrompt: function (data) {
      return http.post('/template_image_prompt/add', data);
    },
    updateImagePrompt: function (data) {
      return http.post('/template_image_prompt/edit', data);
    },
    setImagePromptsGenerated: function (ids, generated) {
      return http.post('/template_image_prompt/set_generated', { ids: ids, generated: generated });
    },
    deleteImagePrompts: function (ids) {
      return http.post('/template_image_prompt/del', { ids: ids });
    },
    generateImagesFromPrompts: function (ids, setting, extra) {
      return http.post(
        '/template_image_prompt/generate',
        Object.assign({ ids: ids }, setting || {}),
        Object.assign({ timeout: 120000 }, extra || {})
      );
    }
  });
})(window);
