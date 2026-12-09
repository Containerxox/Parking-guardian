// 사용법: node timeit.js <로그파일> <명령...> ; 걸린 초를 stdout 으로
const {spawnSync}=require('child_process');const fs=require('fs');
const [log,...cmd]=process.argv.slice(2);
const s=process.hrtime.bigint();
const r=spawnSync(cmd.join(' '),{shell:true,env:{...process.env,CI:'false'},encoding:'utf8',maxBuffer:1<<28});
const t=Number(process.hrtime.bigint()-s)/1e9;
fs.writeFileSync(log,(r.stdout||'')+(r.stderr||''));
console.log(t.toFixed(2)+'s exit='+r.status);
