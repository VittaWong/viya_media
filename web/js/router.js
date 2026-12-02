/* global Vue, VueRouter, ELEMENT, ViyaStore */
(function () {
  Vue.use(ELEMENT, { size: 'mini' });
  if (ELEMENT.Dialog && ELEMENT.Dialog.props && ELEMENT.Dialog.props.closeOnClickModal) {
    ELEMENT.Dialog.props.closeOnClickModal.default = false;
  }
  if (ELEMENT.MessageBox && ELEMENT.MessageBox.setDefaults) {
    ELEMENT.MessageBox.setDefaults({ closeOnClickModal: false });
  }
  Vue.use(VueRouter);
  Vue.config.productionTip = false;

  var router = new VueRouter({
    mode: 'hash',
    routes: [
      {
        path: '/',
        component: { template: '<common-layout></common-layout>' },
        children: [
          {
            path: '',
            name: 'home',
            component: { template: '<common-home></common-home>' }
          },
          {
            path: 'video',
            name: 'video',
            component: { template: '<video-index></video-index>' }
          },
          {
            path: 'videoDraft',
            name: 'videoDraft',
            component: { template: '<video-draft-index></video-draft-index>' }
          },
          { path: 'video_draft', redirect: 'videoDraft' },
          {
            path: 'videoAI',
            name: 'videoAI',
            component: { template: '<video-ai-index></video-ai-index>' }
          },
          {
            path: 'image',
            name: 'image',
            component: { template: '<image-index></image-index>' }
          },
          {
            path: 'imageMaterial',
            name: 'imageMaterial',
            component: { template: '<image-material-index></image-material-index>' }
          },
          {
            path: 'imageDraftPrompt',
            name: 'imageDraftPrompt',
            component: { template: '<image-draft-prompt-index></image-draft-prompt-index>' }
          },
          {
            path: 'music',
            name: 'music',
            component: { template: '<music-index></music-index>' }
          },
          { path: 'song', redirect: 'music' },
          {
            path: 'article',
            name: 'article',
            component: { template: '<article-index></article-index>' }
          },
          {
            path: 'jsonParser',
            name: 'jsonParser',
            component: { template: '<json-parser></json-parser>' }
          },
          {
            path: 'base64Tool',
            name: 'base64Tool',
            component: { template: '<base64-tool></base64-tool>' }
          },
          {
            path: 'redBase64',
            name: 'redBase64',
            component: { template: '<red-base64></red-base64>' }
          },
          {
            path: 'fileConverter',
            name: 'fileConverter',
            component: { template: '<file-converter></file-converter>' }
          },
          {
            path: 'batchRename',
            name: 'batchRename',
            component: { template: '<batch-rename></batch-rename>' }
          },
          {
            path: 'qrParser',
            name: 'qrParser',
            component: { template: '<qr-parser></qr-parser>' }
          },
          {
            path: 'screenshotGenerator',
            name: 'screenshotGenerator',
            component: { template: '<screenshot-generator></screenshot-generator>' }
          },
          {
            path: 'setting',
            name: 'setting',
            component: { template: '<setting-index></setting-index>' }
          },
          { path: 'settings', redirect: 'setting' }
        ]
      },
      {
        path: '/workspace/:page?',
        redirect: function (to) {
          var page = to.params.page;
          if (!page) return '/';
          if (page === 'video_draft') return '/videoDraft';
          if (page === 'song') return '/music';
          if (page === 'settings') return '/setting';
          return '/' + page;
        }
      },
      { path: '*', redirect: '/' }
    ]
  });

  new Vue({
    el: '#app',
    router: router,
    store: ViyaStore,
    template: '<div id="app-root" class="app-root"><router-view></router-view></div>'
  });
})();
