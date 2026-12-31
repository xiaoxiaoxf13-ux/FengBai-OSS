'use strict';

const $=id=>document.getElementById(id), esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const ico={
funnel:'M3 4h18l-7 8v6l-4 2v-8z',
lock:'M6 10h12a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2z M7 10V7a5 5 0 0 1 10 0v3 M12 15v2',
down:'M6 9l6 6 6-6',sliders:'M3 7h4m4 0h10M3 17h10m4 0h4M11 7a2 2 0 1 1-4 0 2 2 0 0 1 4 0M17 17a2 2 0 1 1-4 0 2 2 0 0 1 4 0',
edit:'M15 5l4 4M4 20l4.5-1 12-12a2.8 2.8 0 0 0-4-4l-12 12L4 20z',
home:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
folder:'M3 6q0-2 2-2h5l2 3h7q2 0 2 2v9q0 2-2 2H5q-2 0-2-2z M3 10h18',
clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M12 7v5l3 2',
activity:'M2 12h5l3-8 4 16 3-8h5',stars:'M10 4q1 9 9 9-8 0-9 9-1-9-9-9 8 0 9-9z M19 1v6m-3-3h6',
monitor:'M4 3h16q2 0 2 2v11q0 2-2 2H4q-2 0-2-2V5q0-2 2-2z M12 18v3 M8 21h8',
server:'M3 4h18v6H3z M3 14h18v6H3z M6 7h1m-1 10h1',
bot:'M6 7h12q3 0 3 3v8q0 2-3 2H6q-3 0-3-2v-8q0-3 3-3 M12 7V3 M10.5 3h3 M8 12v2 M16 12v2 M10 17h4 M1 12v3 M23 12v3',
settings:'M10 2h4l.6 2.5 2 .9 2.5-1.1 2.5 3.5-1.8 2 .3 2.3 1.9 1.8-1.6 4-2.7-.3-1.8 1.6-.3 2.6h-6l-.5-2.6-2.1-1.5-2.5.4-2-4 2-2-.1-2.3-1.8-2.2 2.5-3.3 2.6 1.1 1.8-.9z M15.6 12a3.6 3.6 0 1 1-7.2 0 3.6 3.6 0 1 1 7.2 0',
add:'M5 12h14 M12 5v14',arrow:'m9 5 7 7-7 7',menu:'M3 6h18M3 12h18M3 18h18',close:'m5 5 14 14M19 5 5 19',
bell:'M4 17q2-2 2-7a6 6 0 0 1 12 0q0 5 2 7z M10 20q2 3 4 0 M12 2v2',
search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0 M15 15l6 6',
check:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M8 12l3 3 5-6',
alert:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M12 7v6 M12 16.5v.2',
play:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M10 8.5l5.5 3.5-5.5 3.5z',
calendar:'M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2 M7 3v4m10-4v4 M3 10h18 M7 14h2m3 0h2m-7 3h2',
layers:'m12 3 10 5-10 5L2 8z M2 12l10 5 10-5M2 16l10 5 10-5',bag:'M4 7h16l1 14H3z M8 10V6a4 4 0 0 1 8 0v4',
chat:'M20 10q0 7-9 7l-6 4 1-5Q2 14 2 10a9 7 0 0 1 18 0 M7 10h.1 M11 10h.1 M15 10h.1',
bars:'M4 20V10h3v10zM11 20V4h3v16zM18 20v-7h3v7z',
refresh:'M20 4v6h-6 M4 20v-6h6 M20 10A8.4 8.4 0 0 0 5 6M4 14a8.4 8.4 0 0 0 15 4',sync:'M17 2l4 4-4 4 M3 11v-1a4 4 0 0 1 4-4h14 M7 22l-4-4 4-4 M21 13v1a4 4 0 0 1-4 4H3',file:'M5 3h9l5 5v13H5z M14 3v6h5 M9 13h6 M9 17h4'};
const I=n=>'<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+ico[n]+'"/></svg>';

// Render from one snapshot. Per-run details never include a script's raw output.
const pages = {
  home:['工作台','home'], ai:['AI 自修复','stars'], sync:['同步中心','sync'],
  tasks:['任务中心','layers'], history:['运行历史','activity'],
  accounts:['账号管理','lock'], guide:['使用指南','file']
};
const labels = {success:'已完成', needs_fix:'待修复', failed:'失败', running:'运行中', interrupted:'已中断'};
let state, page, historyData, generation=0, timer, toastTimer, sending=false;
const filters={task:'',status:'',page:1};
const latest = id => state.tasks.find(t=>t.id===id);
const date = s => s ? s.slice(5,19).replace('T',' ') : '—';
const status = s => s ? `<span class="status ${s}">${labels[s]}</span>` : '<span class="muted">未运行</span>';
const btn = (key, text, value='', cls='', disabled=false) =>
  `<button type="button" class="btn ${cls}" data-act="${key}" data-key="${esc(value)}" ${disabled?'disabled':''}>${text}</button>`;
const link = (key, text) => `<a class="link row" href="#${key}">${text} ${I('arrow')}</a>`;
const title = (name,text,actions='') => `<div class="between heading wrap"><div><h1>${name}</h1><p>${text}</p></div>${actions}</div>`;
const jobType = t => t.kind==='project'?(t.mode==='replay'?'受管项目':'单次项目')+' · v'+t.number:
  t.kind==='python'?'本机 Python':t.kind==='repair'?'离线演示':'内置示例';
const trigger = run => run.trigger==='daily'?'每日计划':'手动运行';
const taskName = (kind,name) => `<span class="row job"><i class="glyph ${kind}">${I(kind==='repair'?'layers':kind==='sample'?'bars':'file')}</i><b>${esc(name)}</b></span>`;

async function api(path, body) {
  const options={cache:'no-store',signal:AbortSignal.timeout(15000)};
  if(body!==undefined){
    options.method='POST';
    options.headers={'Content-Type':'application/json','X-FengBai-Token':state.token};
    options.body=JSON.stringify(body);
  }
  const response=await fetch(path,options);
  const value=await response.json();
  if(!response.ok){
    const error=new Error(value.error||'读取失败');
    error.status=response.status;
    throw error;
  }
  return value;
}
function toast(message){
  $('toast').textContent=message;
  $('toast').hidden=false;
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>$('toast').hidden=true,3500);
}
function navigate(){
  const key=location.hash.slice(1);
  const next=Object.hasOwn(pages,key)?key:'home';
  if(page==='accounts') accounts.leave();
  $('modal').close();
  page=next;
  $('view').innerHTML='<div class="empty">正在读取…</div>';
  $('title').textContent=pages[page][0];
  document.title='枫白工作台 · '+pages[page][0];
  $('nav').innerHTML=Object.entries(pages).map(([id,[name,icon]])=>
    `<a href="#${id}" ${id===page?'aria-current="page"':''}>${I(icon)}${name}</a>`).join('');
  window.scrollTo(0,0);
  refresh();
}
async function refresh(force=true){
  const seq=++generation;
  clearTimeout(timer);
  try{
    const [fresh,hist]=await Promise.all([api('/api/state'),page==='history' ?
      api('/api/history?'+new URLSearchParams(filters)):null]);
    if(seq!==generation)return;
    const changed=!state||fresh.active!==state.active||fresh.total!==state.total||
      JSON.stringify(fresh.ai)!==JSON.stringify(state.ai)||JSON.stringify(fresh.sync)!==JSON.stringify(state.sync)||
      JSON.stringify(fresh.tasks)!==JSON.stringify(state.tasks)||JSON.stringify(fresh.days)!==JSON.stringify(state.days);
    historyData=hist;
    state=fresh;
    $('online').textContent='本机已连接';
    $('pulse').className='live';
    $('version').textContent='本机版   v'+state.version;
    $('warning').hidden=true;
    $('sync').textContent='更新于 '+state.time.slice(11,19);
    if(page==='accounts'){
      if(!$('accountsPage')){
        $('view').innerHTML='<div id="accountsPage"></div>';
        accounts.mount($('accountsPage'));
      }
    }else if(force||changed){
      $('view').innerHTML=({home,ai:aiPage,sync:syncPage,history:historyPage,tasks,guide})[page]();
    }
  }catch(error){
    if(seq!==generation)return;
    $('pulse').className='';
    $('online').textContent='连接中断';
    $('warning').textContent='读取失败。请检查本机服务并刷新。';
    $('warning').hidden=false;
    console.error(error);
  }finally{
    if(seq===generation)timer=setTimeout(()=>refresh(false),state?.active?1000:['ai','sync'].includes(page)?4000:12000);
  }
}

function summary(run){
  const d=run.detail;
  if(run.status==='running')return '正在执行…';
  if(run.status==='interrupted')return '上次退出时中断，未自动重试';
  if(run.status==='needs_fix')return '第 3 步字段不存在，前 2 步已保存';
  if(run.task.startsWith('proj-'))return d.repaired?'AI 修复 · 复用 '+d.reused+' 步 · '+d.tests+' 项测试通过':esc(d.message||'未取得回执');
  if(d.validated)return `共 ${d.total} 条 · ${d.reused?'复用 '+d.reused+' 步 · ':''}校验通过`;
  return esc(d.message||'—');
}
function steps(run){
  const pending=run?.status==='running', d=run?.detail;
  const list=(!pending&&d?.steps)||['读取第一批数据','读取第二批数据','汇总并校验'].map(name=>({name}));
  return '<ol class="steps">'+list.map((s,i)=>{
    const text=s.reused?'复用结果':s.status==='failed'?'字段缺失':s.status==='success'?(i===2?'校验通过':'已读取'):pending?'执行中':'待执行';
    return `<li class="${s.status||''}"><i>${s.status==='success'?I('check'):s.status==='failed'?I('alert'):'0'+(i+1)}</i>
      <div><b>${esc(s.name)}</b><small>${text}${s.value!=null?' · '+s.value+' 条':''}</small></div></li>`;
  }).join('')+'</ol>';
}
function diff(d){
  return `<section class="diff"><div class="between wrap"><b>${esc(d.error)}</b><code>job.py · 第 ${d.line} 行</code></div>
    <pre><del>−  ${esc(d.before)}</del><ins>+  ${esc(d.after)}</ins></pre>
    <p>第 2 批数据使用了新字段。预置修复只改这一行，继续时会核对并读取已保存的两批结果。</p></section>`;
}
function recovery(){
  const run=latest('repair').latest;
  const waiting=run?.status==='needs_fix', finished=run?.status==='success', busy=run?.status==='running';
  let heading='从断点继续运行';
  let hint='用两批模拟数据体验字段报错、修复与结果校验。全程离线，使用预置补丁。';
  if(waiting){heading='第 3 步遇到字段变更';hint='前两批结果已保存。查看字段差异，确认后只重算汇总。'}
  if(finished){heading='续跑完成，已通过校验';hint=`${summary(run)}。本次只重新执行了汇总步骤。`}
  if(busy){heading='正在运行示例';hint='正在检查步骤记录，请稍候。'}
  if(run?.status==='failed'){heading='演示未完成';hint='本次校验未通过，可以重新开始一轮演示。'}
  const action=waiting?btn('resume',I('play')+'应用示例修复并续跑',run.id,'primary'):
     btn('run',I('play')+(busy?'运行中…':run?'重新演示':'运行故障演示'),'repair','primary',busy);
  return `<article class="panel recovery">
    <div class="between wrap intro"><div><div class="eyebrow">${I('layers')} 故障演示</div><h2>${heading}</h2><p>${hint}</p></div>
    <div class="row">${finished?btn('detail','查看详情',run.id):''}${action}</div></div>
    ${steps(run)}${waiting?diff(run.detail):''}</article>`;
}
function metrics(){
  const today=Object.values(state.days).at(-1);
  const metrics=[['任务总数',state.tasks.length,'layers','tasks'],['每日计划',state.tasks.filter(t=>t.at).length,'calendar','tasks'],
    ['今日执行',Object.values(today).reduce((a,b)=>a+b,0),'play','history'],['今日完成',today.success||0,'check','history']];
  return `<div class="metrics">${metrics.map(([name,n,icon,target])=>
    `<a href="#${target}" class="metric panel"><div><small>${name}</small><b>${n}</b></div>${I(icon)}</a>`).join('')}</div>`;
}
function chart(){
  const days=Object.entries(state.days).map(([k,v])=>[k,Object.values(v).reduce((a,b)=>a+b,0),v.success||0]);
  const peak=Math.max(3,...days.map(d=>d[1]));
  const label=days.map(([d,n,ok])=>d.slice(5)+' 执行 '+n+' 次，完成 '+ok+' 次').join('。');
  return `<div class="panel chart"><div class="between"><h2>近 7 天执行</h2><span class="legend">执行　<i></i> 完成</span></div>
    <svg viewBox="0 0 350 156" role="img" aria-label="${label}">
    ${[30,63,96,129].map(y=>`<line x1="0" y1="${y}" x2="350" y2="${y}" stroke="#e6ebf2" stroke-dasharray="4 4"/>`).join('')}
    ${days.map(([k,n,ok],i)=>{
      const x=25+50*i,y=129-99*n/peak,h=99*ok/peak;
      return `<g><title>${k}　执行 ${n} 次，完成 ${ok} 次</title>
      <rect x="${x-10}" y="${y}" width="20" height="${Math.max(2,129-y)}" rx="4" fill="#ffd1c3"/>
      <rect x="${x-10}" y="${129-h}" width="20" height="${h}" rx="4" fill="#ee6546"/>
      <text x="${x}" y="${y-8}">${n}</text><text x="${x}" y="151">${i===6?'今天':k.slice(5).replace('-','/')}</text></g>`;
    }).join('')}</svg></div>`;
}
function historyTable(rows,short=false){
  if(!rows.length)return `<div class="empty">${I('activity')}<b>${short?'还没有运行记录':'没有符合条件的运行记录'}</b>
    ${short?'运行上方的故障演示，或前往任务中心执行示例。':link('tasks','前往任务中心')}</div>`;
  return `<div class="scroll"><table><thead><tr><th>任务名称</th><th>开始时间</th>${short?'':'<th>触发方式</th>'}<th>状态</th>${short?'':'<th>结果</th>'}<th>操作</th></tr></thead>
    <tbody>${rows.map(r=>`<tr><td>${esc(r.name)}</td><td>${date(r.started)}</td>${short?'':`<td>${trigger(r)}</td>`}
    <td>${status(r.status)}</td>${short?'':`<td>${summary(r)}</td>`}<td>${btn('detail',r.status==='needs_fix'?'修复':'详情',r.id,'flat')}</td></tr>`).join('')}</tbody></table></div>`;
}
function home(){
  return title('工作台',state.time.slice(0,10).replaceAll('-',' / ')+'　·　本机时间',link('tasks','管理任务'))+
    metrics()+projectOverview()+`<div class="lower"><div class="panel recent"><div class="between"><h2>最近运行</h2>${link('history','全部记录')}</div>
    ${historyTable(state.runs.slice(0,5),true)}</div>${chart()}</div>`;
}
function tasks(){
  return title('任务中心','共 '+state.tasks.length+' 个任务，计划按电脑本地时间触发。',btn('add',I('add')+'添加 Python 任务','','primary'))+
    `<div class="panel scroll"><table><thead><tr><th>任务名称</th><th>来源</th><th>每日计划</th><th>最近运行</th><th>状态</th><th>操作</th></tr></thead><tbody>
    ${state.tasks.map(t=>{
      const r=t.latest, pending=t.kind==='repair'&&r?.status==='needs_fix';
      return `<tr><td>${taskName(t.kind,t.name)}${t.reason?`<small class="problem">${esc(t.reason)}</small>`:''}</td>
      <td>${jobType(t)}</td><td>${t.kind==='repair'?'手动演示':btn('plan',I('clock')+(t.at||'设置时间'),t.id,'small',!t.ready&&!t.at)}</td>
      <td>${date(r?.started)}</td><td>${status(r?.status)}</td><td><div class="row">
      ${pending?btn('detail','查看修复',r.id,'small primary'):btn('run',I('play')+'运行',t.id,'small',!t.ready||r?.status==='running')}
      ${btn('records','记录',t.id,'flat')}</div></td></tr>`;
    }).join('')}</tbody></table></div>
    <p class="note">关闭浏览器后，后台服务仍会执行每日计划。停止服务或电脑关机期间错过的计划不会补跑。</p>`;
}
function historyPage(){
  const h=historyData, max=Math.max(1,Math.ceil(h.count/h.size));
  const option=(v,t,active)=>`<option value="${esc(v)}" ${v===active?'selected':''}>${esc(t)}</option>`;
  return title('运行历史',`共 ${h.count} 条记录 · 每次续跑沿用原运行编号`,btn('export',I('file')+'导出本页 JSON','','',!h.rows.length))+
    `<div class="panel"><div class="toolbar row wrap">
    <select id="taskFilter" aria-label="选择任务"><option value="">全部任务</option>${state.tasks.map(t=>option(t.id,t.name,filters.task)).join('')}</select>
    <select id="statusFilter" aria-label="选择状态"><option value="">全部状态</option>${Object.entries(labels).map(([k,v])=>option(k,v,filters.status)).join('')}</select>
    ${btn('reset','重置','','flat')}</div>${historyTable(h.rows)}
    <footer class="row">${btn('prev','上一页','','small',h.page<=1)}<small>${h.page} / ${max}</small>${btn('next','下一页','','small',h.page>=max)}</footer></div>`;
}

const registration=`<p>在枫白目录中打开终端，用本机命令登记你信任的 Python 文件。也可以把一个 .py 文件拖到「添加任务.cmd」上。</p>
<pre>python fengbai.py add "你的脚本.py" --name "日报整理"</pre>
<p>登记不会执行脚本。点击页面右上角「刷新」查看任务。入口文件改动后需要再次登记，并重新设置计划。</p>
<p>脚本将以当前用户权限运行，工作目录为脚本所在文件夹。只校验入口文件，依赖与数据文件由你管理。每次运行最长 300 秒。</p>`;
function guide(){
  return title('使用指南','工作台、执行机和模型均可独立配置。')+
    `<div class="guide panel"><h2>使用真实模型</h2><p>进入「AI 自修复」，在执行机上启用模型，导入库存示例并运行。故障发生后，模型只建议一行改动。测试与续跑通过后，主控从原包独立复测。验收发布只更新枫白的版本库。</p>
    <h2>把项目同步到另一台电脑</h2><p>主控安装同步依赖后，在「同步中心」绑定局域网 IP。执行端用一次性配对码和证书指纹连接，主控选中设备发布。执行端核对版本并授权后才能运行。同步包不携带账号和模型配置。</p>
    <h2>不接模型时体验断点续跑</h2><p>点击下方「运行故障演示」。第二批的字段名已经变化，汇总会抛出 KeyError。查看预置修改并续跑，两批数据无需重新读取。</p>
    <p>演示用固定样例复现故障，未调用 AI。自己的脚本按原样执行，退出码为 0 仅表示进程正常退出。</p>
    <h2>添加 Python 任务</h2>${registration}
    <h2>查看登记与撤销授权</h2><pre>python fengbai.py list
python fengbai.py remove 任务编号</pre><p>撤销只影响后续运行，历史记录会保留。更换脚本版本后，旧计划不会授权新内容。</p>
    <h2>计划与本机数据</h2><p>每日计划只在本机服务运行时生效，每项计划每天最多触发一次。错过执行时间不会补跑。故障演示需要手动确认，不能设置定时。</p>
    <p>运行 <code>python fengbai.py status</code> 查看数据目录。脚本输出只写入 <code>runs/运行编号/output.log</code>，可能包含敏感内容，请勿公开。账号库单独加密保存，任务无法通过工作台索取密码。</p></div>`+recovery();
}
const modal=$('modal');
let selectedTask;
function show(heading,body,actions=''){
  modal.innerHTML=`<div class="between"><h2 id="dialogTitle">${esc(heading)}</h2>${btn('close',I('close')+'关闭','','flat')}</div>
    <div class="dialogBody">${body}</div>${actions?`<footer class="row wrap">${actions}</footer>`:''}`;
  modal.showModal();
}
function detail(id){
  const run=[...state.runs,...(historyData?.rows||[]),...state.tasks.map(t=>t.latest)].find(r=>r?.id===id);
  if(!run)return;
  const d=run.detail;
  show(run.name,`<div class="between wrap">${status(run.status)}<small>${trigger(run)} · ${date(run.started)}</small></div>
    <p>${summary(run)}</p>${d.steps?steps(run):''}${d.before?diff(d):''}${d.project?projectDetail(d):''}
    <p>运行编号　<code>${run.id}</code></p>
    ${run.task.startsWith('job-')?'<p>请在数据目录下的 runs/运行编号/output.log 查看本机日志。正常退出仅代表进程成功结束。</p>':''}`,
    run.status==='needs_fix'?btn('resume','应用示例修复并续跑',run.id,'primary'):'');
}
function exportPage(){
  const url=URL.createObjectURL(new Blob([JSON.stringify(historyData.rows,null,2)],{type:'application/json'}));
  const a=document.createElement('a');
  a.href=url;
  a.download='fengbai-'+state.time.slice(0,10)+'-'+historyData.page+'.json';
  a.click();
  setTimeout(()=>URL.revokeObjectURL(url),2000);
}
async function send(path,body,notice){
  if(sending)return;
  sending=true;
  try{
    await api('/api/'+path,body);
    modal.close();
    toast(notice);
  }catch(error){
    toast(error.status?error.message:'未收到确认，请先核对运行历史。');
    modal.close();
  }finally{
    await refresh();
    sending=false;
  }
}
function run(t){
  return send('run',{task:t.id,revision:t.revision},'任务已提交');
}
function action(e){
  const b=e.target.closest('button[data-act]');
  if(!b||sending)return;
  const id=b.dataset.key, t=latest(id);
  switch(b.dataset.act){
    case 'run':
      if(t.kind==='project')return confirmProject(t);
      if(t.kind!=='python')return run(t);
      selectedTask=t;
      return show('运行本机脚本',`<p>确认执行 <b>${esc(t.name)}</b>？脚本将在当前用户权限下运行，可能改动本机文件和外部数据。</p>`,btn('confirmRun','确认运行','','primary'));
    case 'confirmRun': return run(selectedTask);
    case 'resume':return send('resume',{id},'已提交续跑');
    case 'detail':return detail(id);
    case 'add':return show('添加 Python 任务',registration,btn('reload','完成登记，刷新列表','','primary'));
    case 'reload':modal.close();return refresh();
    case 'close':return modal.close();
    case 'records':Object.assign(filters,{task:id,page:1,status:''});location.hash='history';return;
    case 'plan':
      selectedTask=t;
      return show('每日计划',`<h3>${esc(t.name)}</h3><label class="row">本机时间 <input id="planTime" type="time" required value="${t.at||'09:00'}"></label>
        <p>服务运行时每天最多自动执行一次，包括设置当分钟。${t.fired?'今天的计划时间已处理，新设置从明天起生效。':'错过的计划不会补跑。'}</p>`,
        (t.at?btn('disable','停用计划'):'')+btn('savePlan','保存并启用','','primary',!t.ready));
    case 'savePlan':case 'disable':{
      const disable=b.dataset.act==='disable';
      if(!disable&&!$('planTime').reportValidity())return;
      return send('schedule',{task:selectedTask.id,revision:selectedTask.revision,at:disable?'':$('planTime').value},disable?'已停用计划':'每日计划已启用');
    }
    case 'reset':Object.assign(filters,{task:'',status:'',page:1});return refresh();
    case 'prev':filters.page--;return refresh();
    case 'next':filters.page++;return refresh();
    case 'export':return exportPage();
  }
}
$('view').addEventListener('change',event=>{
  const key=({taskFilter:'task',statusFilter:'status'})[event.target.id];
  if(key){filters[key]=event.target.value;filters.page=1;refresh()}
});
document.addEventListener('click',action);
$('refresh').innerHTML=I('refresh')+'刷新';
$('refresh').onclick=()=>refresh();
window.addEventListener('hashchange',navigate);
navigate();
