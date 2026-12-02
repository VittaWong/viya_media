/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    getDictOptions: function () {
      return http.get('/dict/get_options');
    },
    getDraftTemplateSequence: function (materialType) {
      var query = materialType ? '?material_type=' + encodeURIComponent(materialType) : '';
      return http.get('/dict/get_draft_template_sequence' + query);
    },
    setDraftTemplateSequence: function (template, materialType) {
      return http.post('/dict/edit_draft_template_sequence', { template: template, material_type: materialType || '' });
    },
    openDraftTemplateDir: function () {
      return http.post('/dict/open_draft_template_dir');
    },
    getDefaultVideoSetting: function () {
      return http.get('/dict/get_default_video_setting');
    },
    getDefaultImageSetting: function () {
      return http.get('/dict/get_default_image_setting');
    }
  });
})(window);
