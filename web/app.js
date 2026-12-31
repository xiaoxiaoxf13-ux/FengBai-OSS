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
chat:'M20 10q0 7-9 7l-6 4 1-5Q2 14 2 10a9 9 0 0 1 18 0 M7 10h.1 M11 10h.1 M15 10h.1',
bars:'M4 20V10h3v10zM11 20V4h3v16zM18 20v-7h3v7z',
refresh:'M20 4v6h-6 M4 20v-6h6 M20 10A8.4 8.4 0 0 0 5 6M4 14a8.4 8.4 0 0 0 15 4',sync:'M17 2l4 4-4 4 M3 11v-1a4 4 0 0 1 4-4h14 M7 22l-4-4 4-4 M21 13v1a4 4 0 0 1-4 4H3',file:'M5 3h9l5 5v13H5z M14 3v6h5 M9 13h6 M9 17h4'};
const I=n=>'<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+ico[n]+'"/></svg>';

const pages = {
  home:['工作台','home'], ai:['AI 自修复','stars'], sync:['同步中心','sync'],
  tasks:['任务中心','layers'], history:['运行历史','activity'],
  accounts:['账号管理','lock'], guide:['使用指南','file']
};
const labels = {success:'已完成', needs_fix:'待修复', failed:'失败', running:'运行中', interrupted:'已中断'};
const quickstartSnippet = `from fengbai_sdk import step, healable, validate

@step
def fetch_data():
    return [{"schema": 1, "count": 7}, {"schema": 2, "units": 13}]

@healable
def parse(rows):
    return sum(r["quantity"] if r["schema"] == 2 else r["count"] for r in rows)

@validate
def check(rows, total):
    assert len(rows) > 0 and total > 0`;

let state, page, historyData, generation=0, timer, toastTimer, sending=false;
let activePreset='rename', challengeDraft='', challengeBusy=false, lastChallenge=null, currentReportRun=null;
const filters={task:'',status:'',page:1};
const latest = id => state.tasks.find(t=>t.id===id);
const date = s => s ? s.slice(5,19).replace('T',' ') : '—';
const status = s => s ? `<span class="status ${s}">${labels[s]||esc(s)}</span>` : '<span class="muted">未运行</span>';
const btn = (key, text, value='', cls='', disabled=false) =>
  `<button type="button" class="btn ${cls}" data-act="${key}" data-key="${esc(value)}" ${disabled?'disabled':''}>${text}</button>`;
const link = (key, text) => `<a class="link row" href="#${key}">${text} ${I('arrow')}</a>`;
const title = (name,text,actions='') => `<div class="between heading wrap"><div><h1>${name}</h1><p>${text}</p></div>${actions}</div>`;
const jobType = t => t.kind==='project'?(t.mode==='replay'?'可自愈项目':'单次项目')+' · v'+t.number:
  t.kind==='python'?'本机 Python':t.kind==='repair'?'离线演示':'内置示例';
const trigger = run => run.trigger==='daily'?'每日计划':run.trigger==='interval'?'固定间隔':run.trigger==='challenge'?'自愈靶场':'手动运行';
const taskName = (kind,name) => `<span class="row job"><i class="glyph ${kind}">${I(kind==='repair'?'layers':kind==='sample'?'bars':'file')}</i><b>${esc(name)}</b></span>`;
const scheduleLabel = at => !at?'设置时间':at.startsWith('every:')?'每 '+at.slice(6).replace('m',' 分钟').replace('h',' 小时'):at;

async function api(path, body) {
  const longOp = path==='/api/challenge' || (path==='/api/projects' && body?.action==='ai_test');
  const timeoutMs = longOp ? 125000 : 20000;
  const options={cache:'no-store',signal:AbortSignal.timeout(timeoutMs)};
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
      if(page==='home' && document.activeElement?.id==='challengeJson' && !force)return;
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

function skeletonOf(value,depth=0){
  if(value===null)return 'null';
  if(typeof value==='boolean')return 'bool';
  if(typeof value==='number')return Number.isInteger(value)?'int':'float';
  if(typeof value==='string'){
    const s=value.trim();
    if(!s)return 'empty_str';
    return !Number.isNaN(Number(s))?'num_str':'str';
  }
  if(depth>=4)return 'nested';
  if(Array.isArray(value)){
    if(!value.length)return [];
    const merged={};
    for(const item of value.slice(0,12)){
      const sk=skeletonOf(item,depth+1);
      if(sk&&typeof sk==='object'&&!Array.isArray(sk)){
        for(const [k,v] of Object.entries(sk)){if(!(k in merged))merged[k]=v;}
      }
    }
    return Object.keys(merged).length?[merged]:[skeletonOf(value[0],depth+1)];
  }
  const out={};
  for(const [k,v] of Object.entries(value).slice(0,32)){
    const dyn=/\d{3,}|^[0-9a-fA-F]{12,}$|^(?:cust|customer|client|person|user|uid|oid|order|acct|account|member|buyer|seller|emp|staff|phone|tel|mail|email)[-_]/i;
    const safe=/^[a-zA-Z_][a-zA-Z0-9_]{0,31}$/.test(k)&&!dyn.test(k)?k:'<dynamic_key>';
    out[safe]=skeletonOf(v,depth+1);
  }
  return out;
}
function previewSkeleton(raw){
  try{return JSON.stringify(skeletonOf(JSON.parse(raw)),null,2);}
  catch{return '（请输入合法 JSON 数组以实时预览脱敏骨架）';}
}

function challengeCard(){
  const presets=state.challenge||[];
  const current=presets.find(p=>p.id===activePreset)||presets[0];
  if(!current)return '';
  const text=challengeDraft||current.defaultJson;
  const r=lastChallenge;
  const resultHtml=r?`<div class="challengeResult ${r.status==='success'?'ok':'err'}">
    <div class="between wrap"><b>${r.status==='success'?'✓ AI 现场自愈并续跑校验通过':'✗ '+esc(r.message)}</b>
    <div class="row wrap">${r.elapsedMs?`<span class="badge">${r.elapsedMs} ms</span>`:''}
    ${r.reused?`<span class="badge green">复用 ${r.reused} 步快照</span>`:''}
    ${r.status==='success'&&r.patch?btn('battleReport','导出脱敏战报图',r.id||'challenge','small primary'):''}</div></div>
    ${r.patch?`<div class="diff"><div class="between wrap"><b>${esc(r.patch.error)}</b><code>第 ${esc(r.patch.line)} 行</code></div>
    <pre><del>−  ${esc(r.patch.before)}</del><ins>+  ${esc(r.patch.after)}</ins></pre></div>`:''}
    ${r.status==='success'?`<p class="mt8">调用模型：${esc(r.provider||'')} ${r.model?'· '+esc(r.model):''}，业务断言校验通过。</p>`:''}
  </div>`:'';
  return `<section class="panel challengeCard">
    <div class="between wrap"><div><div class="eyebrow">${I('stars')} 3 分钟体验 · 故意搞坏它</div>
    <h2>让你的 Python 脚本学会自己修复</h2>
    <p>随便改坏模拟接口 JSON，亲眼看你配置的真实 AI 从脱敏类型骨架中推理修复并从断点续跑。</p></div>
    <div class="row wrap">${opButton('ai_config',state.ai.enabled?modelName():'配置 AI 模型','','small')}${btn('runChallenge',I('play')+(challengeBusy?'AI 修复中…':'运行真实 AI 自愈'),'','primary',challengeBusy)}</div></div>
    <div class="presets mt12">${presets.map(p=>`<button type="button" class="presetBtn ${p.id===activePreset?'active':''}" data-act="preset" data-key="${esc(p.id)}">${esc(p.title)}</button>`).join('')}</div>
    <p class="muted mt6">${esc(current.desc)}</p>
    <div class="challengeGrid">
      <div><small>模拟接口返回（可自由编辑测试）</small><textarea id="challengeJson" class="challengeEditor" spellcheck="false">${esc(text)}</textarea></div>
      <div class="skeletonBox"><div class="between"><b>🔐 脱敏骨架预览</b><span class="badge green">不发送采集原始值</span></div>
      <p>发送给模型的内容包含报错函数源码、脱敏校验结构与右侧抽象类型骨架，<code>inputs.json</code> 采集原始值留在本地：</p>
      <pre id="skeletonPreview">${esc(previewSkeleton(text))}</pre></div>
    </div>${resultHtml}</section>`;
}

function summary(run){
  const d=run.detail;
  if(run.status==='running')return '正在执行…';
  if(run.status==='interrupted')return '上次退出时中断，未自动重试';
  if(run.status==='needs_fix')return '第 3 步字段不存在，前 2 步已保存';
  if(run.task==='challenge')return d.repaired?'自愈成功 · '+esc(d.patch?.error||'')+' · 复用 '+d.reused+' 步':esc(d.message||'未完成');
  if(run.task.startsWith('proj-'))return d.repaired?'AI 修复 · 复用 '+d.reused+' 步'+(d.tests?' · '+d.tests+' 项测试通过':''):esc(d.message||'未取得回执');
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
  let heading='离线断点续跑演示';
  let hint='暂时没有模型？用预置补丁体验两批数据如何复用，全程离线。';
  if(waiting){heading='第 3 步遇到字段变更';hint='前两批结果已保存。查看字段差异，确认后只重算汇总。'}
  if(finished){heading='续跑完成，已通过校验';hint=`${summary(run)}。本次只重新执行了汇总步骤。`}
  if(busy){heading='正在运行示例';hint='正在检查步骤记录，请稍候。'}
  if(run?.status==='failed'){heading='演示未完成';hint='本次校验未通过，可以重新开始一轮演示。'}
  const action=waiting?btn('resume',I('play')+'应用示例修复并续跑',run.id,'primary'):
     btn('run',I('play')+(busy?'运行中…':run?'重新演示':'运行离线演示'),'repair','primary',busy);
  return `<article class="panel recovery">
    <div class="between wrap intro"><div><div class="eyebrow">${I('layers')} 离线演示</div><h2>${heading}</h2><p>${hint}</p></div>
    <div class="row">${finished?btn('detail','查看详情',run.id):''}${action}</div></div>
    ${steps(run)}${waiting?diff(run.detail):''}</article>`;
}
function metrics(){
  const today=Object.values(state.days).at(-1);
  const items=[['任务总数',state.tasks.length,'layers','tasks'],['定时计划',state.tasks.filter(t=>t.at).length,'calendar','tasks'],
    ['今日执行',Object.values(today).reduce((a,b)=>a+b,0),'play','history'],['今日完成',today.success||0,'check','history']];
  return `<div class="metrics">${items.map(([name,n,icon,target])=>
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
    ${short?'在上方靶场亲手搞坏 JSON 体验 AI 自愈，或前往任务中心执行任务。':link('tasks','前往任务中心')}</div>`;
  return `<div class="scroll"><table><thead><tr><th>任务名称</th><th>开始时间</th>${short?'':'<th>触发方式</th>'}<th>状态</th>${short?'':'<th>结果</th>'}<th>操作</th></tr></thead>
    <tbody>${rows.map(r=>`<tr><td>${esc(r.name)}</td><td>${date(r.started)}</td>${short?'':`<td>${trigger(r)}</td>`}
    <td>${status(r.status)}</td>${short?'':`<td>${summary(r)}</td>`}<td>${btn('detail',r.status==='needs_fix'?'修复':'详情',r.id,'flat')}</td></tr>`).join('')}</tbody></table></div>`;
}
function home(){
  return title('工作台',state.time.slice(0,10).replaceAll('-',' / ')+'　·　本机时间',link('tasks','管理任务'))+
    challengeCard()+metrics()+projectOverview()+`<div class="lower"><div class="panel recent"><div class="between"><h2>最近运行</h2>${link('history','全部记录')}</div>
    ${historyTable(state.runs.slice(0,5),true)}</div>${chart()}</div>`;
}
function tasks(){
  return title('任务中心','共 '+state.tasks.length+' 个任务，支持每日定点 / 多时间点 / 固定间隔。',btn('add',I('add')+'接入脚本 / 依赖体检','','primary'))+
    `<div class="panel scroll"><table><thead><tr><th>任务名称</th><th>来源</th><th>定时计划</th><th>最近运行</th><th>状态</th><th>操作</th></tr></thead><tbody>
    ${state.tasks.map(t=>{
      const r=t.latest, pending=t.kind==='repair'&&r?.status==='needs_fix';
      return `<tr><td>${taskName(t.kind,t.name)}${t.reason?`<small class="problem">${esc(t.reason)}</small>`:''}</td>
      <td>${jobType(t)}</td><td>${t.kind==='repair'?'手动演示':btn('plan',I('clock')+esc(scheduleLabel(t.at)),t.id,'small',!t.ready&&!t.at&&!t.active_revision)}</td>
      <td>${date(r?.started)}</td><td>${status(r?.status)}</td><td><div class="row">
      ${pending?btn('detail','查看修复',r.id,'small primary'):btn('run',I('play')+'运行',t.id,'small',!t.ready||r?.status==='running')}
      ${btn('records','记录',t.id,'flat')}</div></td></tr>`;
    }).join('')}</tbody></table></div>
    <p class="note">新版签收尚未授权时，已授权的旧版本定时计划继续正常触发。关闭浏览器后后台仍会执行计划。</p>`;
}
function historyPage(){
  const h=historyData, max=Math.max(1,Math.ceil(h.count/h.size));
  const option=(v,t,active)=>`<option value="${esc(v)}" ${v===active?'selected':''}>${esc(t)}</option>`;
  return title('运行历史',`共 ${h.count} 条记录 · 支持导出脱敏自愈战报图`,btn('export',I('file')+'导出本页 JSON','','',!h.rows.length))+
    `<div class="panel"><div class="toolbar row wrap">
    <select id="taskFilter" aria-label="选择任务"><option value="">全部任务</option>${state.tasks.map(t=>option(t.id,t.name,filters.task)).join('')}</select>
    <select id="statusFilter" aria-label="选择状态"><option value="">全部状态</option>${Object.entries(labels).map(([k,v])=>option(k,v,filters.status)).join('')}</select>
    ${btn('reset','重置','','flat')}</div>${historyTable(h.rows)}
    <footer class="row">${btn('prev','上一页','','small',h.page<=1)}<small>${h.page} / ${max}</small>${btn('next','下一页','','small',h.page>=max)}</footer></div>`;
}

function guide(){
  return title('使用指南','3 分钟体验真 AI 自愈，10 分钟接入自己的单文件 Python 脚本。')+
    `<div class="guide panel"><h2>1. 网页配置模型（无需命令行）</h2><p>在首页或「AI 自修复」点击「配置模型」，预置 DeepSeek、SiliconFlow、OpenAI、Ollama、Codex CLI。API Key 用 Windows DPAPI 加密存本机，可先「测试连接」再保存。</p>
    <h2>2. 单文件装饰器接入</h2><p>不需要创建 project.json 或测试目录，只要给函数加上 <code>@step</code>、<code>@healable</code>、<code>@validate</code>，再把脚本拖到「添加任务.cmd」上即可自动识别：</p>
    <pre>${esc(quickstartSnippet)}</pre>
    <h2>3. 脱敏类型骨架原理</h2><p>执行机只向模型发送报错转换函数源码、脱敏校验结构与抽象类型骨架（如 <code>{"units":"num_str"}</code>），<code>inputs.json</code> 中的采集原始值留在本地；发送前请仍确认函数源码本身不含敏感常量。导出战报图时默认开启脱敏模式隐藏项目名、设备名与引号内字段/注释。</p>
    <h2>4. 多机局域网同步与三合一配对码</h2><p>主控安装 <code>requirements-sync.txt</code> 后开启 HTTPS 监听，一键复制 <code>fengbai://IP:端口#指纹#配对码</code>。执行机粘贴自动填好。支持「纯转换自动热修」开关，新版待授权期间旧版定时任务不停机。</p></div>`+recovery();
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
  const canReport=Boolean(d.repaired&&d.patch);
  show(run.name,`<div class="between wrap">${status(run.status)}<small>${trigger(run)} · ${date(run.started)}</small></div>
    <p>${summary(run)}</p>${d.steps?steps(run):''}${d.before?diff(d):''}${d.project||d.patch?projectDetail(d):''}
    <p>运行编号　<code>${run.id}</code></p>
    ${run.task.startsWith('job-')?'<p>请在数据目录下的 runs/运行编号/output.log 查看本机日志。正常退出仅代表进程成功结束。</p>':''}`,
    (canReport?btn('battleReport','导出脱敏战报图',run.id,'primary'):'')+
    (run.status==='needs_fix'?btn('resume','应用示例修复并续跑',run.id,'primary'):''));
}

function redactDiffLines(text, map, counter){
  return String(text||'').split('\n').map(line=>{
    const noComment=line.replace(/#.*$/,'');
    return noComment.replace(/(['"])((?:\\.|(?!\1).)*)\1/g,(m,q,val)=>{
      if(!map.has(val))map.set(val,`${q}<field_${++counter.n}>${q}`);
      return map.get(val);
    });
  });
}

function drawBattleCanvas(canvas, info, redact){
  const ctx=canvas.getContext('2d');
  const W=canvas.width, H=canvas.height;
  const grad=ctx.createLinearGradient(0,0,W,H);
  grad.addColorStop(0,'#172133'); grad.addColorStop(1,'#24324d');
  ctx.fillStyle=grad; ctx.fillRect(0,0,W,H);
  ctx.fillStyle='rgba(238,101,70,0.16)';
  ctx.beginPath(); ctx.arc(W-90,70,180,0,Math.PI*2); ctx.fill();
  ctx.fillStyle='#ee6546'; ctx.fillRect(48,44,44,6);
  ctx.fillStyle='#f8fafc'; ctx.font='bold 30px "Segoe UI","Microsoft YaHei UI",sans-serif';
  ctx.fillText('🍁 枫白 FengBai · AI 自愈战报',48,96);
  const label=redact?'Python 自动化任务（已脱敏）':(info.name||'Python 自动化任务');
  ctx.fillStyle='#cbd5e1'; ctx.font='18px "Segoe UI","Microsoft YaHei UI",sans-serif';
  ctx.fillText(`${label}  ·  ${redact?'本机执行端':'已通过校验'}`,48,130);

  const stats=[
    ['捕获异常', info.patch?.error||'Exception'],
    ['复用快照', `${info.reused||0} 步`],
    ['修复耗时', info.elapsedMs?`${info.elapsedMs} ms`:'自动校验完成'],
    ['隐私模式', redact?'字段与注释已脱敏':'完整模式'],
  ];
  stats.forEach(([k,v],i)=>{
    const x=48+i*220, y=156;
    ctx.fillStyle='rgba(255,255,255,0.08)';
    ctx.fillRect(x,y,204,70);
    ctx.fillStyle='#94a3b8'; ctx.font='13px "Segoe UI",sans-serif'; ctx.fillText(k,x+14,y+24);
    ctx.fillStyle='#ffffff'; ctx.font='bold 18px Consolas,"Segoe UI",monospace'; ctx.fillText(String(v).slice(0,18),x+14,y+52);
  });

  const fieldMap=new Map(), counter={n:0};
  const beforeLines=(redact?redactDiffLines(info.patch?.before,fieldMap,counter):String(info.patch?.before||'').split('\n')).slice(0,2);
  const afterLines=(redact?redactDiffLines(info.patch?.after,fieldMap,counter):String(info.patch?.after||'').split('\n')).slice(0,5);

  ctx.fillStyle='#0f172a'; ctx.fillRect(48,252,W-96,198);
  ctx.fillStyle='#94a3b8'; ctx.font='13px Consolas,monospace';
  ctx.fillText(`AI REPAIR DIFF · line ${info.patch?.line||1}${redact?' · REDACTED':''}`,68,280);
  let dy=312;
  ctx.fillStyle='#ffa89b';
  for(const ln of beforeLines){ctx.fillText('−  '+ln.slice(0,72),68,dy); dy+=24;}
  ctx.fillStyle='#8de7b8';
  for(const ln of afterLines){ctx.fillText('+  '+ln.slice(0,72),68,dy); dy+=24;}

  ctx.fillStyle='#94a3b8'; ctx.font='14px "Segoe UI","Microsoft YaHei UI",sans-serif';
  ctx.fillText('✓ 业务断言通过  ·  发送报错函数与脱敏骨架，不发送采集原始值',48,494);
  ctx.fillStyle='#fca5a5'; ctx.font='bold 14px Consolas,sans-serif';
  ctx.fillText('FengBai-OSS v'+state.version,W-240,494);
}

function openBattleReport(id){
  let source=null;
  if(id==='challenge'&&lastChallenge){
    source={name:'AI 自愈靶场 · '+(lastChallenge.presetTitle||''),...lastChallenge};
  }else{
    const run=[...state.runs,...(historyData?.rows||[]),...state.tasks.map(t=>t.latest)].find(r=>r?.id===id);
    if(run)source={name:run.name,...run.detail};
    else if(lastChallenge)source={name:'AI 自愈靶场',...lastChallenge};
  }
  if(!source||!source.patch)return toast('当前记录没有可导出的修复 Diff。');
  currentReportRun=source;
  show('导出脱敏自愈战报',
    `<label class="checkRow"><input id="redactToggle" type="checkbox" checked> 分享脱敏模式（默认隐藏真实项目名与设备名）</label>
    <canvas id="reportCanvas" class="reportCanvas" width="960" height="540"></canvas>
    <p class="muted">图片完全在浏览器本地 Canvas 绘制，不上传任何数据。</p>`,
    btn('copyMdReport','复制 Markdown 战报','')+btn('downloadPng','下载 PNG 战报图','','primary'));
  drawBattleCanvas($('reportCanvas'),currentReportRun,true);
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
function openOnboarding(){
  show('接入单文件脚本 & 静态依赖体检',
    `<p><b>方式一（推荐 · 可自愈）：</b>给脚本加上 3 个装饰器，拖到 <code>添加任务.cmd</code> 或运行 <code>python fengbai.py add 脚本.py</code>：</p>
    <pre id="sdkTemplate">${esc(quickstartSnippet)}</pre>
    <div class="row">${btn('copyTemplate','复制模板','','small')}</div>
    <label class="deviceInput">方式二：粘贴 Python 源码做静态体检（不执行代码）
      <textarea id="inspectInput" rows="6" placeholder="粘贴你的 Python 脚本，自动识别 @step/@healable/@validate 与缺失依赖…"></textarea>
    </label>
    <div id="inspectOut"></div>`,
    btn('runInspect','静态检查依赖与结构','','')+btn('reload','完成登记，刷新列表','','primary'));
}
async function runInspect(){
  const source=$('inspectInput').value;
  if(!source.trim())return toast('请先粘贴 Python 脚本内容');
  try{
    const res=await api('/api/env_check',{source});
    const badges=res.dependencies.map(d=>`<span class="badge ${d.status==='missing'?'red':d.status==='installed'?'green':''}">${esc(d.name)} · ${d.status==='missing'?'缺失':d.status==='installed'?'已安装':'标准库'}</span>`).join('');
    $('inspectOut').innerHTML=`<p>Python ${esc(res.python)}（${esc(res.executable)}） · ${res.readyForAutoHeal?'<b class="textOk">✓ 已具备自愈装饰器结构</b>':'普通脚本（补齐 @step + @healable 及匹配参数可自动自愈）'}</p>
      <p>步骤: ${esc(res.steps.join(', ')||'无')} · 自愈函数: ${esc(res.healable||'无')} · 校验: ${esc(res.validator||'默认非空')}</p>
      ${res.hasTopLevelSideEffects?'<p class="textWarn">⚠ 检测到顶层执行调用，建议放进 if __name__ == "__main__": 中。</p>':''}
      <div class="depList">${badges||'<span class="muted">无外部导入依赖</span>'}</div>`;
  }catch(err){
    $('inspectOut').innerHTML=`<p class="textErr">${esc(err.message)}</p>`;
  }
}
async function action(e){
  const b=e.target.closest('button[data-act]');
  if(!b||sending)return;
  const id=b.dataset.key, t=latest(id);
  switch(b.dataset.act){
    case 'preset':{
      activePreset=id;
      const p=(state.challenge||[]).find(x=>x.id===id);
      challengeDraft=p?p.defaultJson:'';
      lastChallenge=null;
      $('view').innerHTML=home();
      return;
    }
    case 'runChallenge':{
      if(challengeBusy)return;
      challengeBusy=true;
      challengeDraft=$('challengeJson')?.value||challengeDraft;
      $('view').innerHTML=home();
      try{
        lastChallenge=await api('/api/challenge',{preset:activePreset,customJson:challengeDraft});
        if(lastChallenge.status==='success')toast('AI 已现场修复并通过校验！');
        else toast(lastChallenge.message);
      }catch(err){
        toast(err.message);
      }finally{
        challengeBusy=false;
        await refresh(true);
      }
      return;
    }
    case 'battleReport': return openBattleReport(id);
    case 'downloadPng':{
      const c=$('reportCanvas');
      c.toBlob(blob=>{
        const url=URL.createObjectURL(blob);
        const a=document.createElement('a');
        a.href=url; a.download='fengbai-repair-report.png'; a.click();
        setTimeout(()=>URL.revokeObjectURL(url),2000);
      },'image/png');
      return;
    }
    case 'copyMdReport':{
      if(!currentReportRun)return;
      const r=currentReportRun, redact=$('redactToggle')?.checked;
      const fmap=new Map(), cnt={n:0};
      const bTxt=redact?redactDiffLines(r.patch.before,fmap,cnt).join('\n'):r.patch.before;
      const aTxt=redact?redactDiffLines(r.patch.after,fmap,cnt).join('\n'):r.patch.after;
      const md=`### 🍁 枫白 AI 自愈战报\n- 任务：${redact?'Python 自动化任务（已脱敏）':r.name}\n- 捕获异常：\`${r.patch.error}\`（第 ${r.patch.line} 行）\n- 复用快照：${r.reused||0} 步${r.elapsedMs?` · 耗时 ${r.elapsedMs} ms`:''}\n\`\`\`diff\n- ${bTxt}\n+ ${aTxt}\n\`\`\`\n> 发送报错函数与脱敏骨架（不发送采集原始值），业务断言已通过。`;
      try{await navigator.clipboard.writeText(md);toast('已复制 Markdown 战报');}
      catch{toast('复制失败，请检查浏览器权限');}
      return;
    }
    case 'copyTemplate':{
      try{await navigator.clipboard.writeText(quickstartSnippet);toast('已复制单文件模板');}
      catch{toast('请手动选中复制');}
      return;
    }
    case 'runInspect': return runInspect();
    case 'run':
      if(t.kind==='project')return confirmProject(t);
      if(t.kind!=='python')return run(t);
      selectedTask=t;
      return show('运行本机脚本',`<p>确认执行 <b>${esc(t.name)}</b>？脚本将在当前用户权限下运行。</p>`,btn('confirmRun','确认运行','','primary'));
    case 'confirmRun': return run(selectedTask);
    case 'resume':return send('resume',{id},'已提交续跑');
    case 'detail':return detail(id);
    case 'add':return openOnboarding();
    case 'reload':modal.close();return refresh();
    case 'close':return modal.close();
    case 'records':Object.assign(filters,{task:id,page:1,status:''});location.hash='history';return;
    case 'plan':{
      selectedTask=t;
      const isInterval=t.at.startsWith('every:');
      return show('定时计划',`<h3>${esc(t.name)}</h3>
        <label class="deviceInput">触发模式<select id="planMode"><option value="daily" ${!isInterval?'selected':''}>每日定点（可多时间点，逗号分隔）</option><option value="interval" ${isInterval?'selected':''}>固定间隔</option></select></label>
        <div id="planDailyBox" ${isInterval?'hidden':''}><label class="deviceInput">本机时间（例：09:00 或 09:00,14:00,21:00）<input id="planTime" type="text" value="${esc(!isInterval?(t.at||'09:00'):'09:00')}" placeholder="09:00,14:00"></label></div>
        <div id="planIntervalBox" ${!isInterval?'hidden':''}><label class="deviceInput">运行间隔<select id="planEvery">${[['15m','每 15 分钟'],['30m','每 30 分钟'],['1h','每 1 小时'],['2h','每 2 小时'],['4h','每 4 小时'],['6h','每 6 小时'],['12h','每 12 小时']].map(([v,lbl])=>`<option value="every:${v}" ${t.at==='every:'+v?'selected':''}>${lbl}</option>`).join('')}</select></label></div>
        <p class="muted">新版签收未授权时，现有授权版本的定时任务继续正常运行。</p>`,
        (t.at?btn('disable','停用计划'):'')+btn('savePlan','保存并启用','','primary',!t.ready&&!t.active_revision));
    }
    case 'savePlan':case 'disable':{
      const disable=b.dataset.act==='disable';
      const at=disable?'':($('planMode').value==='interval'?$('planEvery').value:$('planTime').value.trim());
      const rev=selectedTask.ready?selectedTask.revision:(selectedTask.active_revision||selectedTask.revision);
      return send('schedule',{task:selectedTask.id,revision:rev,at},disable?'已停用计划':'定时计划已启用');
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
$('view').addEventListener('input',event=>{
  if(event.target.id==='challengeJson'){
    challengeDraft=event.target.value;
    if($('skeletonPreview'))$('skeletonPreview').textContent=previewSkeleton(challengeDraft);
  }
});
document.addEventListener('change',event=>{
  if(event.target.id==='redactToggle'&&currentReportRun&&$('reportCanvas')){
    drawBattleCanvas($('reportCanvas'),currentReportRun,event.target.checked);
  }
  if(event.target.id==='planMode'){
    const isInt=event.target.value==='interval';
    $('planDailyBox').hidden=isInt; $('planIntervalBox').hidden=!isInt;
  }
});
document.addEventListener('click',action);
$('refresh').innerHTML=I('refresh')+'刷新';
$('refresh').onclick=()=>refresh();
window.addEventListener('hashchange',navigate);
navigate();
