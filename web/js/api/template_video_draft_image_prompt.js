/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    listVideoDraftImagePrompts: function () {
      return http.get('/template_video_draft_image_prompt/get_list');
    },
    importVideoDraftImagePrompts: function () {
      return http.post('/template_video_draft_image_prompt/import');
    },
    createVideoDraftImagePrompt: function (data) {
      return http.post('/template_video_draft_image_prompt/add', data);
    },
    updateVideoDraftImagePrompt: function (data) {
      return http.post('/template_video_draft_image_prompt/edit', data);
    },
    setVideoDraftImagePromptsGenerated: function (ids, generated) {
      return http.post('/template_video_draft_image_prompt/set_generated', {
        ids: ids,
        generated: generated
      });
    },
    deleteVideoDraftImagePrompts: function (ids) {
      return http.post('/template_video_draft_image_prompt/del', { ids: ids });
    },
    generateImagesFromVideoDraftPrompts: function (ids, setting, extra) {
      return http.post(
        '/template_video_draft_image_prompt/generate',
        Object.assign({ ids: ids }, setting || {}),
        Object.assign({ timeout: 120000 }, extra || {})
      );
    }
  });
})(window);
