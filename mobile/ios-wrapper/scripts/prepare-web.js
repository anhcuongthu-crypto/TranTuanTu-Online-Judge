const fs = require('node:fs');
const path = require('node:path');

const root = path.resolve(__dirname, '..');
const www = path.join(root, 'www');
fs.mkdirSync(www, { recursive: true });
fs.copyFileSync(path.join(root, 'src', 'index.html'), path.join(www, 'index.html'));
console.log('Prepared TranTu OJ WebView entry point.');
