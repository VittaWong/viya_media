/* global ViyaApi */
(function (global) {
  var api = global.ViyaApi;
  var http = api.http;

  Object.assign(api, {
    listArticleTypes: function () {
      return http.get('/content_article_type/get_list');
    },
    createArticleType: function (data) {
      return http.post('/content_article_type/add', data);
    },
    updateArticleType: function (id, data) {
      return http.post('/content_article_type/edit', Object.assign({ id: id }, data));
    },
    deleteArticleType: function (id) {
      return http.post('/content_article_type/del', { id: id });
    },
    listArticlePersons: function () {
      return http.get('/content_article_person/get_list');
    },
    importArticlePersons: function () {
      return http.post('/content_article_person/import');
    },
    createArticlePerson: function (data) {
      return http.post('/content_article_person/add', data);
    },
    updateArticlePerson: function (id, data) {
      return http.post('/content_article_person/edit', Object.assign({ id: id }, data));
    },
    deleteArticlePerson: function (id) {
      return http.post('/content_article_person/del', { id: id });
    },
    listArticlePersonThings: function (personId) {
      return http.get('/content_article_person_thing/get_list', { params: { person_id: personId } });
    },
    createArticlePersonThing: function (data) {
      return http.post('/content_article_person_thing/add', data);
    },
    updateArticlePersonThing: function (id, data) {
      return http.post('/content_article_person_thing/edit', Object.assign({ id: id }, data));
    },
    deleteArticlePersonThing: function (id) {
      return http.post('/content_article_person_thing/del', { id: id });
    },
    listArticleThingImportFiles: function () {
      return http.get('/content_article_person_thing/import_list');
    },
    importArticleThings: function (personId, records) {
      return http.post('/content_article_person_thing/import_confirm', { person_id: personId, records: records });
    },
    deleteArticleThingImportFiles: function (files) {
      return http.post('/content_article_person_thing/import_del', { files: files });
    },
    generatePersonas: function (personIds) {
      return http.post('/content_article_person/generate_persona', { person_ids: personIds });
    },
    listArticleKeywords: function (params) {
      return http.get('/content_keyword/get_list', { params: params || {} });
    },
    createArticleKeyword: function (data) {
      return http.post('/content_keyword/add', data);
    },
    updateArticleKeyword: function (id, data) {
      return http.post('/content_keyword/edit', Object.assign({ id: id }, data));
    },
    deleteArticleKeyword: function (id) {
      return http.post('/content_keyword/del', { id: id });
    },
    deleteArticleKeywords: function (ids) {
      return http.post('/content_keyword/del_batch', { person_ids: ids });
    },
    importArticleKeywords: function (typeId, records) {
      return http.post('/content_keyword/import', { type_id: typeId, records: records });
    },
    listArticleHotCategories: function () {
      return http.get('/content_article_hot/get_categories');
    },
    listArticleHots: function (params) {
      return http.get('/content_article_hot/get_list', { params: params || {} });
    },
    fetchArticleHots: function (payload) {
      return http.post('/content_article_hot/fetch', payload || {}, { timeout: 90000 });
    },
    listArticleRefers: function (params) {
      return http.get('/content_article_refer/get_list', { params: params || {} });
    },
    addArticleRefers: function (links) {
      return http.post('/content_article_refer/add', { links: links });
    },
    updateArticleRefer: function (data) {
      return http.post('/content_article_refer/edit', data);
    },
    deleteArticleRefer: function (id) {
      return http.post('/content_article_refer/del', { id: id });
    },
    deleteArticleRefers: function (ids) {
      return http.post('/content_article_refer/del_batch', { ids: ids });
    },
    fetchArticleReferContent: function (ids) {
      return http.post('/content_article_refer/fetch_content', { ids: ids });
    },
    getSkillPrompt: function (path) {
      return http.post('/skill/prompt', { path: path });
    },
    importArticleReferOutlines: function (ids, skillPrompt) {
      return http.post('/content_article_refer/import_outline', {
        ids: ids,
        skill_prompt: skillPrompt || ''
      }, { timeout: 180000 });
    },
    writeArticlesByRefer: function (ids, skillPrompt, personPrompt) {
      return http.post('/content_article_refer/write_article', {
        ids: ids,
        skill_prompt: skillPrompt || '',
        person_prompt: personPrompt || ''
      }, { timeout: 600000 });
    },
    writeArticlesByReferStream: function (ids, skillPrompt, personPrompt, onEvent) {
      var headers = api.getHeaders ? api.getHeaders() : { 'Content-Type': 'application/json' };
      headers['Content-Type'] = 'application/json';
      return fetch('/api/content_article_refer/write_article_stream', {
        method: 'POST',
        headers: headers,
        body: JSON.stringify({
          ids: ids,
          skill_prompt: skillPrompt || '',
          person_prompt: personPrompt || ''
        })
      }).then(function (response) {
        if (!response.ok || !response.body) {
          return response.text().then(function (text) {
            throw new Error(text || ('请求失败：' + response.status));
          });
        }
        var reader = response.body.getReader();
        var decoder = new TextDecoder('utf-8');
        var buffer = '';
        function pump() {
          return reader.read().then(function (result) {
            if (result.done) {
              if (buffer.trim()) dispatch(buffer);
              return;
            }
            buffer += decoder.decode(result.value, { stream: true });
            var lines = buffer.split('\n');
            buffer = lines.pop();
            lines.forEach(dispatch);
            return pump();
          });
        }
        function dispatch(line) {
          line = line.trim();
          if (!line) return;
          var payload;
          try { payload = JSON.parse(line); } catch (error) { return; }
          if (onEvent) onEvent(payload);
        }
        return pump();
      });
    }
  });
})(window);
