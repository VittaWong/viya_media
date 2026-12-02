/* global axios, ELEMENT, VIYA_API_BASE */
(function (global) {
  var Message = ELEMENT.Message;

  var http = axios.create({
    baseURL: global.VIYA_API_BASE || '/api',
    timeout: 30000
  });

  http.interceptors.response.use(
    function (response) {
      var payload = response.data;
      if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
        return payload;
      }
      return { message: '', data: payload };
    },
    function (error) {
      if (axios.isCancel(error)) return Promise.reject(error);
      var data = error.response && error.response.data;
      var msg =
        (data && (data.message || data.detail)) ||
        error.message ||
        '网络错误';
      Message.error(typeof msg === 'string' ? msg : JSON.stringify(msg));
      return Promise.reject(error);
    }
  );

  global.ViyaApi = global.ViyaApi || {};
  global.ViyaApi.http = http;
})(window);
