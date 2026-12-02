(function (global) {
  // file:// / Qt WebEngine 直开页面时没有同源 /api，改打本地 8787
  if (!global.VIYA_API_BASE) {
    global.VIYA_API_BASE =
      location.protocol === 'file:' ? 'http://127.0.0.1:8787/api' : '/api';
  }

  // 模板按模块目录：pages/home.html 或 pages/{common|video|image|music|article|setting}/xxx.html
  var PAGES = [
    'home',
    // common
    'common/common-layout',
    // video
    'video/video-preview',
    'video/video-toolbar',
    'video/video-index',
    'video/video-main-content',
    'video/video-tab-rules',
    'video/video-tab-cover',
    'video/video-tab-template',
    'video/video-tab-voice',
    'video/video-tab-subtitle',
    'video/video-tab-dedup',
    'video/video-text-table',
    'video/video-table',
    'video/video-text-dialog',
    'video/video-text-batch-dialog',
    'video/video-text-ai-dialog',
    // videoAI（AI 视频）
    'videoAI/video-ai-toolbar',
    'videoAI/video-ai-index',
    'videoAI/video-ai-text-table',
    'videoAI/video-ai-text-dialog',
    'videoAI/video-ai-text-batch-dialog',
    'videoAI/video-ai-tab-rules',
    // videoDraft（剪映草稿）
    'videoDraft/video-draft-toolbar',
    'videoDraft/video-draft-index',
    'videoDraft/video-draft-main-content',
    'videoDraft/video-draft-preview',
    'videoDraft/video-draft-tab-rules',
    'videoDraft/video-draft-image-table',
    // image
    'image/image-toolbar',
    'image/image-index',
    'image/image-main-content',
    'image/image-preview',
    'image/image-table-prompt',
    'image/image-prompt-dialog',
    'image/image-tab-rule',
    'image/image-tab-template',
    'image/image-tab-dedup',
    'image/image-tab-comfyui',
    'image/image-tab-account',
    'image/image-tab-organize',
    'image/image-tab-publish',
    'image/image-tab-pan',
    // imageMaterial
    'imageMaterial/image-material-index',
    'imageMaterial/image-table',
    // imageDraftPrompt
    'imageDraftPrompt/image-draft-prompt-index',
    'imageDraftPrompt/image-draft-prompt-table',
    'imageDraftPrompt/image-draft-comfyui',
    // music
    'music/music-toolbar',
    'music/music-index',
    'music/music-main-content',
    'music/music-table',
    'music/music-text-table',
    'music/music-text-dialog',
    // article
    'article/article-toolbar',
    'article/article-index',
    'article/article-main-content',
    'article/article-table',
    'article/article-dialog',
    'article/article-person-table',
    'article/article-person-dialog',
    'article/article-person-thing-dialog',
    'article/article-type-table',
    'article/article-keyword-table',
    'article/article-refer-table',
    'article/article-hot-table',
    'article/article-template-setting',
    // 工具
    'tool/json-parser',
    'tool/base64-tool',
    'tool/red-base64',
    'tool/file-converter',
    'tool/batch-rename',
    'tool/qr-parser',
    'tool/screenshot-generator/screenshot-generator',
    'tool/screenshot-generator/template/status-bar',
    'tool/screenshot-generator/template/title',
    'tool/screenshot-generator/template/capsule',
    'tool/screenshot-generator/template/dashboard',
    'tool/screenshot-generator/template/cover-income',
    'tool/screenshot-generator/template/native-income',
    'tool/screenshot-generator/template/incentive-income',
    // setting
    'setting/setting-toolbar',
    'setting/setting-index'
  ];

  var GLOBAL_SCRIPTS = [
    'js/dict.js',
    'js/vendor/base64.js',
    'pages/tool/screenshot-generator/template/shot-data.js'
  ];

  var API_SCRIPTS = [
    'js/api/http.js',
    'js/api/config.js',
    'js/api/system.js',
    'js/api/dict.js',
    'js/api/action.js',
    'js/api/llm_voice.js',
    'js/api/ai.js',
    'js/api/content_video_text.js',
    'js/api/content_video_ai.js',
    'js/api/content_article.js',
    'js/api/content_article_person.js',
    'js/api/content_ai_draw.js',
    'js/api/xhs_account.js',
    'js/api/content_video.js',
    'js/api/content_image.js',
    'js/api/content_music.js',
    'js/api/content_video_image.js',
    'js/api/content_music_text.js',
    'js/api/template_video_text.js',
    'js/api/template_music_prompt.js',
    'js/api/template_video_draft.js',
    'js/api/template_image_prompt.js',
    'js/api/template_video_draft_image_prompt.js',
    'js/api/template_article.js'
  ];

  var INLINE_STORE_SCRIPTS = [
    'inline-store:workspace.js',
    'inline-store:material.js',
    'inline-store:video_ai.js',
    'inline-store:article.js',
    'inline-store:video_setting.js',
    'inline-store:draft_setting.js',
    'inline-store:image_setting.js',
    'inline-store:action.js',
    'inline-store:setting.js',
    'inline-store:dict.js',
    'inline-store:music.js',
    'inline-store:index.js'
  ];

  // 路由需要在 API、store 和页面组件初始化后再挂载应用。
  var SCRIPTS = GLOBAL_SCRIPTS.concat(API_SCRIPTS, INLINE_STORE_SCRIPTS, ['js/router.js']);

  var templateCache = {};
  var injectedStyles = {};
  var pageScripts = {};
  var storeScripts = Object.create(null);

  function pageBase() {
    var href = location.href.replace(/[#?].*$/, '');
    if (/index\.html$/i.test(href)) {
      return href.replace(/index\.html$/i, 'pages/');
    }
    if (href.charAt(href.length - 1) !== '/') {
      href += '/';
    }
    return href + 'pages/';
  }

  function injectStyle(name, css) {
    if (!css || injectedStyles[name]) return;
    injectedStyles[name] = true;
    try {
      var style = document.createElement('style');
      style.setAttribute('data-viya-tpl', name);
      style.type = 'text/css';
      style.appendChild(document.createTextNode(css));
      (document.head || document.documentElement).appendChild(style);
    } catch (e) {
      console.warn('[ViyaTemplates] inject style failed', name, e);
    }
  }

  /**
   * 仅做字符串级规范化，绝不能用 innerHTML/outerHTML。
   * 浏览器 HTML 解析器不认 Vue 自闭合自定义标签。
   */
  function normalizeTemplate(html, name) {
    var text = String(html || '').replace(/^\uFEFF/, '');

    var styles = [];
    text = text.replace(/<style\b[^>]*>([\s\S]*?)<\/style>/gi, function (_, css) {
      styles.push(String(css || '').trim());
      return '';
    });
    var scripts = [];
    text = text.replace(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi, function (_, attrs, code) {
      var store = /\bdata-viya-store\s*=\s*(["'])([^"']+)\1/i.exec(attrs);
      if (store) {
        if (PAGES.indexOf(name) === -1) throw new Error('非法 store 模板: ' + name);
        if (Object.prototype.hasOwnProperty.call(storeScripts, store[2])) {
          throw new Error('重复的 store 脚本: ' + store[2]);
        }
        storeScripts[store[2]] = String(code || '');
      } else {
        scripts.push(String(code || ''));
      }
      return '';
    });
    text = text.replace(/<!--[\s\S]*?-->/g, '');
    if (scripts.length) pageScripts[name || 'anon'] = scripts.join('\n');
    text = text.trim();

    if (styles.length) {
      injectStyle(name || 'anon', styles.join('\n'));
    }
    return text;
  }

  function assetVersion() {
    var v = global.VIYA_ASSET_VERSION;
    if (v && String(v).indexOf('__ASSET') !== 0) return String(v);
    return '0';
  }

  function loadTemplate(name) {
    if (templateCache[name]) return Promise.resolve(templateCache[name]);
    var embedded = global.__VIYA_TEMPLATES__;
    if (embedded && Object.prototype.hasOwnProperty.call(embedded, name)) {
      var embeddedHtml = normalizeTemplate(embedded[name], name);
      templateCache[name] = embeddedHtml;
      return Promise.resolve(embeddedHtml);
    }
    var url = pageBase() + name + '.html?v=' + encodeURIComponent(assetVersion());
    return fetchTextOnce(url, false).then(function (text) {
      if (!text && location.protocol === 'file:') {
        throw new Error(
          'file:// 下无法读取模板（Chromium 限制）。请通过本地 HTTP 打开：' + url
        );
      }
      var html = normalizeTemplate(text, name);
      if (!html) {
        throw new Error('模板为空: ' + url);
      }
      templateCache[name] = html;
      return html;
    });
  }

  function loadTemplates(names) {
    var chain = Promise.resolve();
    names.forEach(function (name) {
      chain = chain.then(function () {
        return loadTemplate(name);
      });
    });
    return chain.then(function () {
      return templateCache;
    });
  }

  function templateFrom(name) {
    if (!templateCache[name]) {
      throw new Error('模板未加载: pages/' + name + '.html');
    }
    return templateCache[name];
  }

  global.ViyaTemplates = {
    load: loadTemplate,
    loadAll: loadTemplates,
    get: templateFrom,
    cache: templateCache,
    pageBase: pageBase,
    normalize: normalizeTemplate
  };

  function setStatus(text) {
    var el = document.getElementById('app');
    if (!el) return;
    if (document.getElementById('app-root')) return;
    el.innerHTML =
      '<div style="padding:24px;color:#6b7280;font-family:sans-serif;line-height:1.6">' +
      text +
      '</div>';
  }

  function showFatal(err) {
    var el = document.getElementById('app');
    var msg = (err && err.message) || String(err);
    var stack = (err && err.stack) || '';
    var base = pageBase() || '(unknown)';
    if (el) {
      el.innerHTML =
        '<div style="padding:32px;font-family:sans-serif;color:#b91c1c;line-height:1.6">' +
        '<h2 style="margin:0 0 12px">页面启动失败</h2>' +
        '<pre style="white-space:pre-wrap;background:#fef2f2;padding:12px;border-radius:8px">' +
        msg +
        (stack ? '\n\n' + stack : '') +
        '</pre>' +
        '<p style="color:#6b7280">模板目录：' +
        base +
        '</p>' +
        '<p style="color:#6b7280">当前地址：' +
        location.href +
        '</p>' +
        '<p style="color:#6b7280">纯前端模式请确认 js/offline-bundle.js 存在；API 模式请确认本地服务（8787）正常。</p>' +
        '</div>';
    }
    console.error(err);
  }

  function withTimeout(promise, ms, label) {
    return new Promise(function (resolve, reject) {
      var done = false;
      var timer = setTimeout(function () {
        if (done) return;
        done = true;
        reject(new Error('超时(' + ms + 'ms): ' + label));
      }, ms);
      promise.then(
        function (v) {
          if (done) return;
          done = true;
          clearTimeout(timer);
          resolve(v);
        },
        function (e) {
          if (done) return;
          done = true;
          clearTimeout(timer);
          reject(e);
        }
      );
    });
  }

  function delay(ms) {
    return new Promise(function (resolve) {
      setTimeout(resolve, ms);
    });
  }

  function fetchTextOnce(url, bustCache) {
    var full = url;
    if (bustCache) {
      full = url + (url.indexOf('?') === -1 ? '?' : '&') + 'v=' + Date.now();
    }
    return withTimeout(
      new Promise(function (resolve, reject) {
        var xhr = new XMLHttpRequest();
        xhr.open('GET', full, true);
        try {
          xhr.setRequestHeader('Cache-Control', 'no-cache');
        } catch (e) { }
        xhr.onreadystatechange = function () {
          if (xhr.readyState !== 4) return;
          if (xhr.status === 0 || (xhr.status >= 200 && xhr.status < 300)) {
            resolve(xhr.responseText || '');
          } else {
            reject(new Error('HTTP ' + xhr.status + ' ' + full));
          }
        };
        xhr.onerror = function () {
          reject(new Error('网络错误 ' + full));
        };
        xhr.ontimeout = function () {
          reject(new Error('XHR 超时 ' + full));
        };
        try {
          xhr.timeout = 10000;
        } catch (e2) { }
        xhr.send();
      }),
      12000,
      full
    );
  }

  function fetchText(url) {
    return fetchTextOnce(url, true).catch(function (e1) {
      return delay(200).then(function () {
        return fetchTextOnce(url, true).catch(function (e2) {
          throw new Error(
            ((e2 && e2.message) || e2) +
            '（重试后仍失败；首次：' +
            ((e1 && e1.message) || e1) +
            '）'
          );
        });
      });
    });
  }

  var ckeditorPromise = null;
  global.ViyaLoadCKEditor = function () {
    if (global.CKEDITOR) return Promise.resolve();
    if (!ckeditorPromise) {
      ckeditorPromise = new Promise(function (resolve, reject) {
        var script = document.createElement('script');
        script.src = 'js/vendor/ckeditor/ckeditor.js?v=' + encodeURIComponent(assetVersion());
        script.onload = function () { resolve(); };
        script.onerror = function () {
          ckeditorPromise = null;
          script.remove();
          reject(new Error('文章编辑器加载失败，请重试'));
        };
        document.head.appendChild(script);
      });
    }
    return ckeditorPromise;
  };

  function runScript(src) {
    var storePrefix = 'inline-store:';
    var isStore = src.indexOf(storePrefix) === 0;
    var storeName = isStore ? src.slice(storePrefix.length) : '';
    if (isStore && !Object.prototype.hasOwnProperty.call(storeScripts, storeName)) {
      return Promise.reject(new Error('内联 store 脚本未找到: ' + storeName));
    }
    var embeddedScripts = global.__VIYA_SCRIPTS__;
    var codePromise = isStore
      ? Promise.resolve(storeScripts[storeName])
      : embeddedScripts && Object.prototype.hasOwnProperty.call(embeddedScripts, src)
        ? Promise.resolve(embeddedScripts[src])
        : fetchText(src);
    return codePromise.then(function (code) {
      if (!code || !String(code).trim()) {
        throw new Error('脚本为空: ' + src);
      }
      return new Promise(function (resolve, reject) {
        var scriptError = null;
        function onScriptError(event) {
          scriptError = event.error || new Error(event.message || '未知脚本错误');
        }
        global.addEventListener('error', onScriptError);
        try {
          var s = document.createElement('script');
          s.type = 'text/javascript';
          s.setAttribute('data-viya-src', src);
          s.text = code + '\n//# sourceURL=' + src + '\n';
          (document.body || document.documentElement).appendChild(s);
          if (scriptError) throw scriptError;
          setTimeout(function () {
            resolve();
          }, 0);
        } catch (e) {
          var err = new Error(
            '脚本执行失败: ' + src + ' — ' + ((e && e.message) || e)
          );
          err.stack = (e && e.stack) || '';
          reject(err);
        } finally {
          global.removeEventListener('error', onScriptError);
        }
      });
    });
  }

  function loadScripts(list) {
    var chain = Promise.resolve();
    list.forEach(function (src, i) {
      chain = chain.then(function () {
        setStatus(
          '正在加载业务脚本… (' +
          (i + 1) +
          '/' +
          list.length +
          ')<br/><span style="color:#94a3b8">' +
          src +
          '</span>'
        );
        if (src === 'js/router.js') {
          Object.keys(pageScripts).forEach(function (name) {
            try {
              new Function(pageScripts[name])();
            } catch (e) {
              throw new Error('页面脚本执行失败: pages/' + name + '.html — ' + ((e && e.message) || e));
            }
          });
        }
        return runScript(src);
      });
    });
    return chain;
  }

  function start() {
    if (typeof Vue === 'undefined') {
      showFatal(new Error('Vue 未加载，请检查 js/vendor/vue.js'));
      return;
    }

    setStatus('正在加载页面模板…');
    var t0 = Date.now();
    loadTemplates(PAGES)
      .then(function () {
        setStatus(
          '模板已就绪（' +
          (Date.now() - t0) +
          'ms），开始加载业务脚本…'
        );
        return loadScripts(SCRIPTS);
      })
      .then(function () {
        if (!document.getElementById('app-root')) {
          setStatus(
            '业务脚本已执行，但界面未挂载（#app-root 不存在）。请查看控制台 Vue 错误。'
          );
          console.warn('[start] app-root missing after scripts');
        }
      })
      .catch(showFatal);
  }

  setTimeout(start, 80);
})(window);
