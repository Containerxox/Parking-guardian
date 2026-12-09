// 사용법: node sizes.js <출력폴더> ; js/css/전체 raw·gzip 바이트 (소스맵 제외 / 포함 분리)
const fs=require('fs'),path=require('path'),zlib=require('zlib');
const root=process.argv[2];let rows=[];
(function walk(d){for(const f of fs.readdirSync(d)){const p=path.join(d,f);fs.statSync(p).isDirectory()?walk(p):rows.push(p)}})(root);
let o={};for(const p of rows){const b=fs.readFileSync(p);const map=p.endsWith('.map');const ext=map?'map':path.extname(p).slice(1)||'other';
const k=['js','css','map'].includes(ext)?ext:'other';o[k]??={n:0,raw:0,gz:0};o[k].n++;o[k].raw+=b.length;o[k].gz+=map?0:zlib.gzipSync(b).length}
for(const p of rows.filter(p=>/\.(js|css)$/.test(p)))console.log(path.relative(root,p),fs.statSync(p).size,zlib.gzipSync(fs.readFileSync(p)).length);
console.log(JSON.stringify(o));
