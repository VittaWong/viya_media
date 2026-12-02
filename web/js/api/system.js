/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;

  Object.assign(api, {
    restartServer: function () {
      var base = global.VIYA_API_BASE || '/api';
      return fetch(base + '/system/restart', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' }
      }).catch(function () {
        return null;
      });
    }
  });
})(window);
