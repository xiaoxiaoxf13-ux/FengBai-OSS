'use strict';

// Local-only actions. A dialog keeps the exact revision the user reviewed.
const reviewNames={none:'仅运行',pending:'待验收',queued:'排队中',checking:'主控复测中',
  published:'已发布',denied:'未通过',failed:'复测失败',ai_error:'模型不可用',stale:'基线已变更'};
const deliveryNames={pending:'待签收',applied:'已签收',rejected:'未通过校验',revoked:'已撤销'};
const aiPresets=[
  {label:'DeepSeek',provider:'openai',url:'https://api.deepseek.com/v1/chat/completions',model:'deepseek-chat'},
  {label:'SiliconFlow',provider:'openai',url:'https://api.siliconflow.cn/v1/chat/completions',model:'Qwen/Qwen2.5-Coder-7B-Instruct'},
  {label:'OpenAI',provider:'openai',url:'https://api.openai.com/v1/chat/completions',model:'gpt-4.1-mini'},
  {label:'Ollama (本地)',provider:'openai',url:'http://127.0.0.1:11434/v1/chat/completions',model:'qwen2.5-coder:7b'},
  {label:'Codex CLI',provider:'codex',url:'',model:''},
];
const projects=()=>state.tasks.filter(t=>t.kind==='project');
const reach=d=>!d.revoked && Date.parse(state.time)/1000-d.last_seen<18;
const enabledDevices=()=>state.sync.devices.filter(d=>!d.revoked);
const modelName=()=>state.ai.enabled?(state.ai.provider==='codex'?'Codex CLI':'兼容接口')+(state.ai.model?' · '+esc(state.ai.model):''):'尚未启用';
const sourceLabel=id=>id==='local'?'本机':esc(state.sync.devices.find(d=>d.id===id)?.name||'执行端');
const projectLabel=id=>esc(projects().find(t=>t.project===id)?.name||id);
const opButton=(op,text,id='',type='')=>`<button type="button" class="btn ${type}" data-project="${op}" data-id="${esc(id)}">${text}</button>`;
const requestOp=(action,extra={})=>api('/api/projects',{action,...extra});
const projectKey=t=>({project:t.project,revision:t.revision});
const stamp=sec=>sec?new Date(sec*1000).toLocaleString('zh-CN',{hour12:false}):'尚未连接';

function projectOverview(){
  const devices=enabledDevices(), pending=state.sync.reports.filter(r=>r.review==='pending').length;
  return `<div class="projectOverview">
    <section class="panel launchpad"><div class="between wrap"><b class="eyebrow">${I('stars')} AI 自修复</b>
    <div class="row">${opButton('ai_config','配置模型','','small')}${link('ai','进入')}</div></div>
    <h2>${state.ai.enabled?modelName():'一键配置本机模型'}</h2>
    <p>${pending?pending+' 份修复等待主控独立复测。':'支持 DeepSeek / SiliconFlow / OpenAI / Ollama / Codex CLI，密钥 DPAPI 加密存本机。'}</p></section>
    <section class="panel launchpad"><div class="between"><b class="eyebrow">${I('sync')} 多机同步</b>${link('sync','管理')}</div>
    <h2>${devices.length?devices.filter(reach).length+' / '+devices.length+' 台执行设备在线':state.sync.peer?'已连接主控':'分发版本，追踪签收'}</h2>
    <p>${state.sync.targets.length?'已签收 '+state.sync.targets.filter(t=>t.state==='applied').length+' 项，待签收 '+state.sync.targets.filter(t=>t.state==='pending').length+' 项。':'支持三合一连接码配对，新版待授权期间旧版定时任务不停机。'}</p></section>
  </div>`;
}

function patchBox(p){
  return `<div class="diff"><div class="between wrap"><b>${esc(p.error)}</b><code>modules/job.py · 第 ${esc(p.line)} 行</code></div>
    <pre><del>−  ${esc(p.before)}</del><ins>+  ${esc(p.after)}</ins></pre></div>`;
}
function projectDetail(d){
  return `<p>${d.version?'v'+esc(d.version)+' · ':''}${d.invoked?'执行机调用 '+esc(d.provider||'AI'):'未调用模型'}${d.validated?' · 业务校验通过':''}</p>
    ${d.repaired&&d.patch?patchBox(d.patch)+`<p>完成 ${d.completed} 步，复用 ${d.reused} 步${d.tests?'，项目测试 '+d.tests+' 项通过':''}。</p>`:''}
    ${d.digest?`<small>版本摘要　<code>${esc(d.digest)}</code></small>`:''}`;
}

function projectRows(delivery){
  const rows=projects().filter(t=>delivery||t.mode==='replay');
  return `<section class="panel projectBlock"><div class="between wrap"><h2>${delivery?'项目版本':'受管项目'}</h2>
    <div class="row wrap">${opButton('import','导入项目','','small')}${opButton('sample',I('add')+'导入库存示例','','small')}</div></div>
    ${rows.length?rows.map(t=>`<div class="projectRow">
    <div><b>${esc(t.name)}</b>　<small>v${t.number} · ${t.local?'本机':'已签收'}${t.has_candidate?' · 运行中 v'+t.active_number:''}</small>
    <p>${t.mode==='replay'?'可重放':'只运行一次'} · ${t.ready?'已授权':'待本机授权'} · ${t.latest?
      '最近运行'+(t.latest.detail.version?' v'+t.latest.detail.version:'')+' · '+summary(t.latest):esc(t.reason_version)}</p>
    ${!t.local&&t.mode==='replay'?`<p><span class="badge ${t.auto_hotfix?'green':''}">${t.auto_hotfix?'已开启纯转换自动热修':'手动授权切换'}</span></p>`:''}</div>
    <div class="row wrap">
    ${!t.local&&t.mode==='replay'?opButton('hotfix',t.auto_hotfix?'关闭热修':'开启自动热修',t.id,'small'):''}
    ${opButton('inspect','版本详情',t.id,'small')}
    ${delivery&&t.local?opButton('publish',I('sync')+'选择设备发布',t.id,'primary small'):''}
    ${!t.ready?opButton('authorize','授权此版本',t.id,'primary small'):
      !delivery||!t.local?btn('run',I('play')+(t.latest?.status==='running'?'运行中':'运行'),t.id,'small',t.latest?.status==='running'):''}
    </div></div>`).join(''):'<p class="hint">导入随包的库存示例，或拖入带 @step / @healable 的单文件脚本即可体验。</p>'}</section>`;
}

function reports(){
  const items=state.sync.reports;
  return `<section class="panel projectBlock"><div class="between wrap"><h2>运行回执与主控验收</h2><small>最近 40 条</small></div>
    ${items.length?items.map(r=>`<div class="projectRow">
    <div><b>${projectLabel(r.project)}</b>　<small>v${r.version} · ${sourceLabel(r.device)}</small>
    <p>${stamp(r.created)}　${r.result.repaired?'AI 已修复 · 复用 '+r.result.reused+' 步 · '+r.result.tests+' 项测试通过':r.result.status==='success'?'执行成功':'运行失败'}</p></div>
    <div class="row wrap"><span class="status ${r.review==='published'?'success':r.review==='pending'?'needs_fix':''}">${reviewNames[r.review]||esc(r.review)}</span>
    ${r.result.patch?opButton('report','查看修复',r.id,'small'):''}</div></div>`).join(''):'<p class="hint">本机项目及已配对执行端回传的结果将显示在这里。</p>'}</section>`;
}
function aiPage(){
  return title('AI 自修复','零样本类型骨架提取 + 单文件装饰器 + 网页可视化模型配置。')+
    `<div class="projectOverview"><section class="panel launchpad"><div class="between wrap"><b class="eyebrow">${I('stars')} 执行机模型</b>
    <div class="row wrap">${opButton('ai_config','配置 / 测试模型','','primary small')}${state.ai.enabled?opButton('ai_off','停用','','small'):''}</div></div>
    <h2>${modelName()}</h2><p>${esc(state.ai.reason||(state.ai.hasKey?'本机已通过 DPAPI 加密保存 API Key。':'支持网页直接配置 DeepSeek、SiliconFlow、OpenAI、Ollama 或 Codex CLI。'))}</p></section>
    <section class="panel launchpad"><div class="between wrap"><b class="eyebrow">${I('check')} 主控策略</b>${opButton('automatic',state.sync.automatic?'关闭自动发布':'开启自动发布','','small')}</div>
    <h2>${state.sync.automatic?'自动验收并发布':'逐条确认发布'}</h2><p>主控从原始发布包独立复测，自动发布只向原接收范围推送新版。执行机未授权新版时，旧版定时任务照常运行。</p></section></div>
    ${projectRows(false)}${reports()}
    <div class="hint"><p>点击「配置 / 测试模型」即可免命令行接入大模型；修复时只发送函数源码与脱敏类型骨架（不含真实业务数据）。</p>
    <p>没有模型时可前往「使用指南」体验离线预置补丁。</p></div>`;
}
function syncPage(){
  const s=state.sync, l=s.listener;
  return title('同步中心','按设备分发不可变项目版本。支持三合一配对码、不停机更新与离线回执保留。')+
    `<div class="projectOverview"><section class="panel launchpad"><div class="between wrap"><b class="eyebrow">${I('server')} 本机作为主控</b>
    <div class="row wrap">${l.active?opButton('stop','停止监听','','small')+opButton('invite','生成配对码','','primary small'):opButton('listen','开启同步','','primary small')}</div></div>
    <h2>${l.active?esc(l.url):'未开启监听'}</h2><p>${esc(s.listenerError||'仅同步接口对配对设备开放。工作台管理界面仍限本机访问。')}</p></section>
    <section class="panel launchpad"><div class="between wrap"><b class="eyebrow">${I('monitor')} 本机作为执行端</b>
    ${s.peer?opButton('leave','解除配对','','small'):opButton('pair','连接主控','','small')}</div>
    <h2>${s.peer?esc(s.peer.name):'等待配对'}</h2>
    <p>${esc(s.problem||(s.peer?s.peer.url+' · 上次连接 '+stamp(s.lastContact):'粘贴主控生成的三合一连接码即可自动填好地址、指纹与配对码。'))}</p>
    ${s.queued?`<p>待回传 ${s.queued} 条</p>`:''}</section></div>
    <section class="panel projectBlock"><h2>执行设备</h2>
    ${enabledDevices().map(d=>`<div class="projectRow"><div><b>${esc(d.name)}</b>　<small>${reach(d)?'在线':'离线'} · ${stamp(d.last_seen)}</small></div>
      ${opButton('revoke','撤销设备',d.id,'small')}</div>`).join('')||'<p class="hint">尚未添加执行设备。首次启用主控需安装 cryptography 依赖。</p>'}</section>
    ${projectRows(true)}
    <section class="panel projectBlock"><h2>设备签收</h2>
    ${s.targets.map(r=>`<div class="projectRow"><div><b>${projectLabel(r.project)}</b>　<small>v${r.version} · ${sourceLabel(r.device)}</small>
      <p>${stamp(r.updated)} · ${esc(r.digest.slice(0,14))}</p></div>
      <span class="status ${r.state==='applied'?'success':'needs_fix'}">${deliveryNames[r.state]}</span></div>`).join('')||'<p class="hint">发布后可以在这里查看各设备的签收状态。</p>'}</section>${reports()}`;
}

function confirmProject(t){
  selectedTask=t;
  const policy=t.mode==='replay'?
    (state.ai.enabled?'遇到受支持的故障或断言失败时，执行机将向 '+modelName()+' 发送转换函数代码与脱敏类型骨架（不含真实业务数据）。':'未启用模型。出现异常时任务将停止，不会自动修复。'):
    '项目按普通入口执行，出现故障不会自动重试。';
  show('运行项目 v'+t.number,`<h3>${esc(t.name)}</h3><p>${policy}</p><p>程序以本机用户权限运行。请仅执行可信项目。</p>`,btn('confirmRun','确认运行','','primary'));
}
let performOp;
function promptProject(name,body,button,callback){
  performOp=callback;
  show(name,body+'<p role="alert" id="opError"></p>',opButton('confirm',button,'','primary'));
}
function fieldInput(id,name,placeholder='',value='',type='text',required=true){
  return `<label class="deviceInput">${name}<input id="${id}" type="${type}" placeholder="${esc(placeholder)}" value="${esc(value)}" autocomplete="off" ${required?'required':''}></label>`;
}

function readAiDraft(){
  const provider=$('aiProvider').value;
  return {
    provider,
    url:$('aiUrl').value.trim(),
    model:$('aiModel').value.trim(),
    apiKey:$('aiKey').value.trim(),
    keepKey:Boolean($('aiKeepKey')?.checked && !$('aiKey').value.trim()),
  };
}
function updateAiFields(){
  const isOpenai=$('aiProvider').value==='openai';
  $('aiOpenaiBox').hidden=!isOpenai;
}
function openAiConfig(){
  const cur=state.ai;
  const body=`<div class="presets">${aiPresets.map((p,i)=>`<button type="button" class="presetBtn" data-ai-preset="${i}">${esc(p.label)}</button>`).join('')}</div>
    <label class="deviceInput">模型提供方<select id="aiProvider">
      <option value="openai" ${cur.provider==='openai'||cur.provider==='off'?'selected':''}>OpenAI 兼容接口（DeepSeek / SiliconFlow / Ollama 等）</option>
      <option value="codex" ${cur.provider==='codex'?'selected':''}>本机 Codex CLI ${cur.codexAvailable?'(已检测到)':'(未检测到)'}</option>
      <option value="off">关闭 AI</option>
    </select></label>
    <div id="aiOpenaiBox" class="dialogBody noPad">
      ${fieldInput('aiUrl','接口地址（完整 /chat/completions）','https://api.deepseek.com/v1/chat/completions',cur.url||'https://api.deepseek.com/v1/chat/completions','text',false)}
      ${fieldInput('aiModel','模型名称','deepseek-chat',cur.model||'','text',false)}
      ${fieldInput('aiKey','API Key（留空则保留同地址已有密钥，或用于免密 Ollama）',cur.hasKey?'已加密保存本机，修改地址须重新填写':'sk-...', '','password',false)}
      ${cur.hasKey?'<label class="checkRow"><input id="aiKeepKey" type="checkbox" checked> 保留本机已加密保存的 API Key（仅限原接口地址）</label>':''}
    </div>
    <p class="muted">🔐 API Key 通过 Windows DPAPI 加密存本机；修复请求发送报错函数源码、脱敏校验结构与类型骨架（不发送采集原始值）。</p>
    <p id="aiTestResult" role="status"></p>`;
  promptProject('配置 AI 模型',body,'保存并启用',async ()=>{
    const draft=readAiDraft();
    await requestOp('ai_save',draft);
  });
  const foot=modal.querySelector('footer');
  foot.insertAdjacentHTML('afterbegin',opButton('ai_test','测试连接','','')+(cur.hasKey||cur.enabled?opButton('ai_clear','清除本机配置','','flat'):''));
  updateAiFields();
}

function parsePairingCode(raw){
  const text=raw.trim();
  const m=text.match(/^fengbai:\/\/([0-9.]+:[0-9]+)#([0-9a-fA-F:]{64,95})#([0-9a-fA-F]{24})$/);
  if(!m)return false;
  $('hubUrl').value='https://'+m[1];
  $('peerPin').value=m[2].replaceAll(':','').toLowerCase();
  $('peerCode').value=m[3].toUpperCase();
  return true;
}

async function projectAction(op,id){
  const t=projects().find(x=>x.id===id);
  const val=key=>$(key).value.trim();
  const ask=(name,text,label,fn)=>promptProject(name,'<p>'+text+'</p>',label,fn);
  if(op==='confirm'){
    if(![...modal.querySelectorAll('input[required]')].every(el=>el.reportValidity()))return;
    await performOp();
    modal.close();toast('操作已提交。');await refresh();return;
  }
  if(op==='ai_config')return openAiConfig();
  if(op==='ai_test'){
    const out=$('aiTestResult');
    out.textContent='正在发送轻量探测请求…';
    out.className='textWeak';
    try{
      const res=await requestOp('ai_test',readAiDraft());
      out.textContent=`✓ 连接成功：${res.provider}${res.model?' · '+res.model:''}（${res.latencyMs} ms）`;
      out.className='textOk';
    }catch(err){
      out.textContent='✗ '+err.message;
      out.className='textErr';
    }
    return;
  }
  if(op==='ai_clear'){
    await requestOp('ai_clear');
    modal.close();toast('已清除本机保存的模型配置与密钥。');await refresh();return;
  }
  if(op==='sample'){
    await requestOp('sample');await refresh();toast('库存示例已就绪，未执行。');return;
  }
  if(op==='import')return show('导入可信项目',`<p>在枫白目录中执行以下命令：</p>
    <pre>python fengbai.py project "项目目录"</pre><p>也可直接用单文件装饰器脚本（参考 examples/quickstart_heal.py）拖到「添加任务.cmd」。</p>`);
  if(op==='ai_off')return ask('停用模型','将停用后续模型调用和自动发布。','停用',()=>requestOp('ai_off'));
  if(op==='automatic'){
    const enabled=!state.sync.automatic;
    return ask(enabled?'开启自动验收并发布':'关闭自动发布',enabled?'主控将独立复测待验收修改，通过后自动发布给原设备范围。':'后续修复需手动确认复测和发布。','确认',()=>requestOp('automatic',{enabled}));
  }
  if(op==='hotfix'){
    const enabled=!t.auto_hotfix;
    return ask(enabled?'开启纯转换自动热修':'关闭自动热修',
      enabled?'当主控推送新版本且仅修改 transform() 纯变换逻辑时，本机独立验证 AST 边界后自动切换运行版本；其他变更仍需人工授权。':'后续所有新版本均需人工点击授权切换。',
      '确认',()=>requestOp('auto_hotfix',{project:t.project,enabled}));
  }
  if(op==='listen')return promptProject('开启主控同步',
    `<p>先运行 <code>python -m pip install -r requirements-sync.txt</code>。填写本机私有 IPv4 地址（127.0.0.1 仅限同机测试）。</p>
    ${fieldInput('host','本机 IPv4 地址','192.168.1.10')}${fieldInput('port','HTTPS 端口','','18777')}
    <p>开启后将在服务重启时恢复监听。请仅在可信局域网使用。</p>`,'开启监听',()=>requestOp('listen',{host:val('host'),port:Number(val('port'))}));
  if(op==='stop')return ask('停止监听','停止后设备暂时无法签收，已配对信息保留。','停止监听',()=>requestOp('stop'));
  if(op==='invite'){
    const l=state.sync.listener, result=await requestOp('invite');
    const hostPort=l.url.replace(/^https:\/\//,'').replace(/\/$/,'');
    const bundle=`fengbai://${hostPort}#${l.pin}#${result.code}`;
    return show('三合一配对码',`<div class="pairBox"><p><b>一键复制给执行机（5 分钟内一次有效）</b></p>
      <pre id="bundleCode">${esc(bundle)}</pre>${opButton('copy_bundle','复制连接码','','small primary')}</div>
      <p>或手动核对三项：</p><p>主控地址</p><pre>${esc(l.url)}</pre><p>SHA-256 指纹</p><pre>${esc(l.pin)}</pre>
      <p>配对码 · ${stamp(result.expires)} 过期</p><pre>${esc(result.code)}</pre>`);
  }
  if(op==='copy_bundle'){
    try{await navigator.clipboard.writeText($('bundleCode').textContent);toast('已复制三合一配对码');}
    catch{toast('请手动选中复制');}
    return;
  }
  if(op==='pair'){
    promptProject('连接主控',
      fieldInput('pairBundle','快捷粘贴三合一配对码（可选）','fengbai://192.168.1.10:18777#...#...','','text',false)+
      fieldInput('peerName','本机设备名')+fieldInput('hubUrl','主控 HTTPS 地址')+
      fieldInput('peerPin','SHA-256 证书指纹')+fieldInput('peerCode','一次性配对码')+
      '<p>请通过可信渠道传递配对码。签收后仍需本机授权或开启纯转换自动热修。</p>','确定连接',
      ()=>requestOp('pair',{name:val('peerName'),url:val('hubUrl'),pin:val('peerPin'),code:val('peerCode')}));
    return;
  }
  if(op==='leave')return ask('解除配对','移除本机配对凭据，未上传回执保留在本机。','解除配对',()=>requestOp('leave'));
  if(op==='revoke')return ask('撤销设备','只阻止后续同步，执行端已签收文件不受影响。','确认撤销',()=>requestOp('revoke',{device:id}));
  if(op==='report'){
    const r=state.sync.reports.find(r=>r.id===id);
    const body=patchBox(r.result.patch)+`<p>${sourceLabel(r.device)} · v${r.version} · ${r.result.tests} 项测试通过 · 复用 ${r.result.reused} 步</p>`;
    if(['pending','failed','ai_error'].includes(r.review))return promptProject('复测并发布修复',body,'复测并发布',()=>requestOp('review',{id}));
    return show(reviewNames[r.review]||r.review,body);
  }
  if(!t)throw Error('项目已变化，请刷新。');
  const key=projectKey(t);
  const header=`<b>${esc(t.name)} · v${t.number}</b><code>${esc(t.digest)}</code>`;
  if(op==='inspect'){
    const data=await requestOp('versions',{project:t.project});
    const old=data.versions.filter(v=>v.version<t.number);
    const versions=t.local&&old.length?`<p>历史版本</p>${old.map(v=>`<div class="between"><span>v${v.version} · ${esc(v.reason)} · ${stamp(v.created)}</span>${opButton('restore','回滚为新版',t.id+'|'+t.revision+'|'+v.version,'small')}</div>`).join('')}`:'';
    return show('版本详情',header+`<p>文件清单：</p><pre>${esc(t.files.join('\n'))}</pre>${versions}`,
      opButton(t.ready?'disable':'authorize',t.ready?'停用本机授权':'授权此版本',t.id,'primary'));
  }
  if(op==='disable'||op==='authorize'){
    const allow=op==='authorize';
    return promptProject(allow?'授权此版本运行':'停用本机授权',header+
      (allow?'<p>允许此版本以当前用户权限运行。授权后定时任务会自动切到此版本。</p>':'<p>停止后续执行，不影响当前在跑任务。</p>'),
      '确认',()=>requestOp(op,key));
  }
  if(op==='publish'){
    const peers=enabledDevices();
    if(!peers.length)return show('尚未配对设备','<p>请先开启主控同步并生成三合一配对码。</p>');
    return promptProject('选择设备发布',header+
      `<p>本次同步以下文件：</p><pre>${esc(t.files.join('\n'))}</pre>
      ${peers.map(d=>`<label class="row"><input type="checkbox" name="target" value="${esc(d.id)}">${esc(d.name)} · ${reach(d)?'在线':'离线'}</label>`).join('')}`,
      '发布并等待签收',()=>{
        const devices=[...modal.querySelectorAll('[name=target]:checked')].map(el=>el.value);
        if(!devices.length)throw Error('至少选择一台设备。');
        return requestOp('publish',{...key,devices});
      });
  }
}
function syncKeepKeyWithUrl(){
  const keep=$('aiKeepKey'), urlEl=$('aiUrl');
  if(!keep||!urlEl)return;
  if(urlEl.value.trim()!==(state.ai.url||'').trim()){
    keep.checked=false;
  }
}
document.addEventListener('change',event=>{
  if(event.target.id==='aiProvider')updateAiFields();
});
document.addEventListener('input',event=>{
  if(event.target.id==='aiUrl')syncKeepKeyWithUrl();
  if(event.target.id==='pairBundle'&&parsePairingCode(event.target.value)){
    toast('已自动解析三合一配对码');
  }
});
document.addEventListener('click',async event=>{
  const presetBtn=event.target.closest('[data-ai-preset]');
  if(presetBtn){
    const p=aiPresets[Number(presetBtn.dataset.aiPreset)];
    $('aiProvider').value=p.provider;
    if(p.provider==='openai'){$('aiUrl').value=p.url;$('aiModel').value=p.model;}
    syncKeepKeyWithUrl();
    updateAiFields();
    return;
  }
  const b=event.target.closest('[data-project]');
  if(!b||sending)return;
  const {project:op,id}=b.dataset;
  b.disabled=true;
  try{
    if(op==='restore'){
      const [task,revision,version]=id.split('|');
      const t=latest(task);
      if(t?.revision!==revision)throw Error('已出现新版本，请重新核对。');
      promptProject('确认回滚',`<p>使用 v${Number(version)} 的代码建立一个新版本。</p>`,'确认回滚',
        ()=>requestOp('restore',{...projectKey(t),version:Number(version)}));
      return;
    }
    await projectAction(op,id);
  }catch(error){
    if($('opError')&&modal.open)$('opError').textContent=error.message;
    else {modal.close();toast(error.message)}
  }finally{b.disabled=false}
});
