const fs = require('fs');
const path = require('path');

const WEB = __dirname;
const PAGES_DIR = path.join(WEB, 'pages');
const JS_DIR = path.join(WEB, 'js');

function walk(dir, ext) {
  const out = [];
  for (const name of fs.readdirSync(dir)) {
    const full = path.join(dir, name);
    const stat = fs.statSync(full);
    if (stat.isDirectory()) {
      out.push(...walk(full, ext));
    } else if (path.extname(name).toLowerCase() === ext) {
      out.push(path.relative(WEB, full).replace(/\\/g, '/'));
    }
  }
  return out;
}

const templates = {};
for (const rel of walk(PAGES_DIR, '.html')) {
  const key = rel.replace(/^pages\//, '').replace(/\.html$/i, '');
  templates[key] = fs.readFileSync(path.join(WEB, rel), 'utf8');
}

const scripts = {};
for (const rel of walk(JS_DIR, '.js')) {
  if (rel.indexOf('js/vendor/') === 0 && rel !== 'js/vendor/base64.js') continue;
  if (rel === 'js/start.js' || rel === 'js/offline-bundle.js') continue;
  scripts[rel] = fs.readFileSync(path.join(WEB, rel), 'utf8');
}
for (const rel of walk(PAGES_DIR, '.js')) {
  scripts[rel] = fs.readFileSync(path.join(WEB, rel), 'utf8');
}

const output =
  '/* 由 build-offline.js 自动生成，请勿手改 */\n' +
  'window.__VIYA_TEMPLATES__ = ' + JSON.stringify(templates) + ';\n' +
  'window.__VIYA_SCRIPTS__ = ' + JSON.stringify(scripts) + ';\n';

fs.writeFileSync(path.join(JS_DIR, 'offline-bundle.js'), output, 'utf8');
console.log(
  '已生成 js/offline-bundle.js：' +
  Object.keys(templates).length + ' 个模板，' +
  Object.keys(scripts).length + ' 个脚本'
);
