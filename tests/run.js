'use strict';
// Run each file in a fresh process. No package manager, browser download or data fetch here.
const fs = require('node:fs');
const path = require('node:path');
const {spawnSync} = require('node:child_process');
const root = path.resolve(__dirname, '..');
const flags = new Set(process.argv.slice(2));
for (const flag of flags) if (!['--demo','--full','--ui','--python'].includes(flag)) throw Error('Unknown test flag '+flag);
if ((flags.has('--ui') && flags.has('--python')) || (flags.has('--demo') && flags.has('--full'))) {
  throw Error('Use one snapshot and one suite per run.');
}
const local = fs.existsSync(path.join(root,'web','data','rent.js')) &&
              fs.existsSync(path.join(root,'data','observations.json'));
const demo = !flags.has('--full') && (flags.has('--demo') || process.env.RENT_DEMO==='1' || !local);
if (!demo && !local) throw Error('缺少完整快照，公开仓库请运行 npm run test:demo。');
const work = path.join(root, 'work');
fs.mkdirSync(work, {recursive:true});
const env = {...process.env, PYTHONUTF8:'1', TMPDIR:work, TMP:work, TEMP:work};
if (demo) env.RENT_DEMO='1'; else delete env.RENT_DEMO;
const python = env.RENT_PYTHON || (process.platform==='win32'?'python':'python3');
const run = (cmd,args) => {
  console.log('\n>',path.basename(cmd),...args);
  const job = spawnSync(cmd,args,{cwd:root,stdio:'inherit',env});
  if (job.error) throw job.error;
  if (job.status!==0) process.exit(job.status || 1);
};
const files = fs.readdirSync(__dirname).sort();
const publicTests = new Set(['areas.cjs','areas-unit.cjs','dualmaps-unit.cjs','statistics.cjs','transit.cjs',
                             'map.cjs','quality.cjs','demo.cjs','public.cjs']);
console.log(demo ? 'Public example' : 'Local snapshot', env.RENT_BROWSER || (process.platform==='win32'?'msedge':'chromium'));
if (demo || files.includes('demo.cjs')) run(python,['-B','scripts/demo.py']);
if (!flags.has('--ui')) {
  const patterns=demo ? files.filter(f=>f.startsWith('test_')&&f.endsWith('.py')&&f!=='test_data.py') : ['test*.py'];
  for(const pattern of patterns) {
    if (demo && !files.includes(pattern)) throw Error('Missing public suite '+pattern);
    run(python,['-B','-m','unittest','discover','-s','tests','-p',pattern,'-v']);
  }
}
if (!flags.has('--python')) {
  const scripts=files.filter(f=>f.endsWith('.cjs') && (!demo || publicTests.has(f)));
  if (!scripts.length || (demo && !scripts.includes('demo.cjs'))) throw Error('Missing browser suite');
  for (const name of scripts) run(process.execPath,[path.join('tests',name)]);
  console.log('\n'+scripts.length+' JavaScript suites passed.');
}
