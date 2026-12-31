'use strict';

// Local-only actions. A dialog keeps the exact revision the user reviewed.
const reviewNames={none:'仅运行',pending:'待验收',queued:'排队中',checking:'主控复测中',
  published:'已发布',denied:'未通过',failed:'复测失败',ai_error:'模型不可用',stale:'基线已变更'};
const deliveryNames={pending:'待签收',applied:'已签收',rejected:'未通过校验',revoked:'已撤销'};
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
    <section class="panel launchpad"><div class="between"><b class="eyebrow">${I('stars')} AI 自修复</b>${link('ai','进入')}</div>
    <h2>${state.ai.enabled?modelName():'在报错的电脑上修复'}</h2>
    <p>${pending?pending+' 份修复等待主控独立复测。':'受管项目出错后，由执行机的模型提出修改，验证通过再从断点继续。'}</p></section>
    <section class="panel launchpad"><div class="between"><b class="eyebrow">${I('sync')} 多机同步</b>${link('sync','管理')}</div>
    <h2>${devices.length?devices.filter(reach).length+' / '+devices.length+' 台执行设备在线':state.sync.peer?'已连接主控':'分发版本，追踪签收'}</h2>
    <p>${state.sync.targets.length?'已签收 '+state.sync.targets.filter(t=>t.state==='applied').length+' 项，待签收 '+state.sync.targets.filter(t=>t.state==='pending').length+' 项。':'主控选择接收设备。执行端主动拉取并校验版本，签收与运行分别授权。'}</p></section>
  </div>`;
}

function patchBox(p){
  return `<div class="diff"><div class="between wrap"><b>${esc(p.error)}</b><code>modules/job.py · 第 ${esc(p.line)} 行</code></div>
    <pre><del>−  ${esc(p.before)}</del><ins>+  ${esc(p.after)}</ins></pre></div>`;
}
function projectDetail(d){
  return `<p>v${d.version} · ${d.invoked?'执行机调用 '+esc(d.provider):'未调用模型'}${d.validated?' · 业务校验通过':''}</p>
    ${d.repaired?patchBox(d.patch)+`<p>完成 ${d.completed} 步，复用 ${d.reused} 步，项目测试 ${d.tests} 项通过。</p>`:''}
    <small>版本摘要　<code>${esc(d.digest)}</code></small>`;
}

function projectRows(delivery){
  const rows=projects().filter(t=>delivery||t.mode==='replay');
  return `<section class="panel projectBlock"><div class="between wrap"><h2>${delivery?'项目版本':'受管项目'}</h2>
    <div class="row wrap">${opButton('import','导入项目','','small')}${opButton('sample',I('add')+'导入库存示例','','small')}</div></div>
    ${rows.length?rows.map(t=>`<div class="projectRow">
    <div><b>${esc(t.name)}</b>　<small>v${t.number} · ${t.local?'本机':'已签收'}</small>
    <p>${t.mode==='replay'?'可重放':'只运行一次'} · ${t.ready?'已授权':'待本机授权'} · ${t.latest?
      '最近运行'+(t.latest.detail.version?' v'+t.latest.detail.version:'')+' · '+summary(t.latest):esc(t.reason_version)}</p></div>
    <div class="row wrap">
    ${opButton('inspect','版本详情',t.id,'small')}
    ${delivery&&t.local?opButton('publish',I('sync')+'选择设备发布',t.id,'primary small'):''}
    ${!t.ready?opButton('authorize','授权此版本',t.id,'primary small'):
      !delivery||!t.local?btn('run',I('play')+(t.latest?.status==='running'?'运行中':'运行'),t.id,'small',t.latest?.status==='running'):''}
    </div></div>`).join(''):'<p class="hint">导入随包的库存示例即可体验。登记和签收不会启动任务。</p>'}</section>`;
}

function reports(){
  const items=state.sync.reports;
  return `<section class="panel projectBlock"><div class="between wrap"><h2>运行回执与主控验收</h2><small>最近 40 条</small></div>
    ${items.length?items.map(r=>`<div class="projectRow">
    <div><b>${projectLabel(r.project)}</b>　<small>v${r.version} · ${sourceLabel(r.device)}</small>
    <p>${stamp(r.created)}　${r.result.repaired?'AI 已修复 · 复用 '+r.result.reused+' 步 · '+r.result.tests+' 项测试通过':r.result.status==='success'?'执行成功':'运行失败'}</p></div>
    <div class="row wrap"><span class="status ${r.review==='published'?'success':r.review==='pending'?'needs_fix':''}">${reviewNames[r.review]}</span>
    ${r.result.patch?opButton('report','查看修复',r.id,'small'):''}</div></div>`).join(''):'<p class="hint">本机项目及已配对执行端回传的结果将显示在这里。</p>'}</section>`;
}
function aiPage(){
  return title('AI 自修复','执行机修复运行副本，主控从原始发布包独立复测。')+
    `<div class="projectOverview"><section class="panel launchpad"><div class="between wrap"><b class="eyebrow">${I('stars')} 执行机模型</b>
    ${state.ai.enabled?opButton('ai_off','停用','','small'):opButton('codex','启用本机 Codex','','primary small')}</div>
    <h2>${modelName()}</h2><p>${esc(state.ai.reason||'模型配置在当前电脑生效。仅在受管项目出现支持的错误时请求修改，普通脚本不自动重跑。')}</p></section>
    <section class="panel launchpad"><div class="between wrap"><b class="eyebrow">${I('check')} 主控策略</b>${opButton('automatic',state.sync.automatic?'关闭自动发布':'开启自动发布','','small')}</div>
    <h2>${state.sync.automatic?'自动验收并发布':'逐条确认发布'}</h2><p>主控检查修改范围并重跑项目测试。自动发布还需要主控模型同意，只向原接收范围推送新版。</p></section></div>
    ${projectRows(false)}${reports()}
    <div class="hint"><p>初次使用请在本机启用已登录的 Codex，或按 README 配置兼容接口。导入库存示例并运行，观察任务记录和验收结果。</p>
    <p>没有模型时可以到「使用指南」体验预置补丁。此页不会以预置补丁代替模型响应。</p></div>`;
}
function syncPage(){
  const s=state.sync, l=s.listener;
  return title('同步中心','按设备分发不可变的项目版本。模型配置、运行数据和账号库留在各自电脑。')+
    `<div class="projectOverview"><section class="panel launchpad"><div class="between wrap"><b class="eyebrow">${I('server')} 本机作为主控</b>
    <div class="row wrap">${l.active?opButton('stop','停止监听','','small')+opButton('invite','生成配对码','','primary small'):opButton('listen','开启同步','','primary small')}</div></div>
    <h2>${l.active?esc(l.url):'未开启监听'}</h2><p>${esc(s.listenerError||'仅同步接口对配对设备开放。工作台管理界面仍限本机访问。')}</p></section>
    <section class="panel launchpad"><div class="between wrap"><b class="eyebrow">${I('monitor')} 本机作为执行端</b>
    ${s.peer?opButton('leave','解除配对','','small'):opButton('pair','连接主控','','small')}</div>
    <h2>${s.peer?esc(s.peer.name):'等待配对'}</h2>
    <p>${esc(s.problem||(s.peer?s.peer.url+' · 上次连接 '+stamp(s.lastContact):'使用主控显示的地址、证书指纹与一次性配对码建立连接。'))}</p>
    ${s.queued?`<p>待回传 ${s.queued} 条</p>`:''}</section></div>
    <section class="panel projectBlock"><h2>执行设备</h2>
    ${enabledDevices().map(d=>`<div class="projectRow"><div><b>${esc(d.name)}</b>　<small>${reach(d)?'在线':'离线'} · ${stamp(d.last_seen)}</small></div>
      ${opButton('revoke','撤销设备',d.id,'small')}</div>`).join('')||'<p class="hint">尚未添加执行设备。首次启用主控需安装同步依赖。</p>'}</section>
    ${projectRows(true)}
    <section class="panel projectBlock"><h2>设备签收</h2>
    ${s.targets.map(r=>`<div class="projectRow"><div><b>${projectLabel(r.project)}</b>　<small>v${r.version} · ${sourceLabel(r.device)}</small>
      <p>${stamp(r.updated)} · ${esc(r.digest.slice(0,14))}</p></div>
      <span class="status ${r.state==='applied'?'success':'needs_fix'}">${deliveryNames[r.state]}</span></div>`).join('')||'<p class="hint">发布后可以在这里查看各设备的签收状态。</p>'}</section>${reports()}`;
}

function confirmProject(t){
  selectedTask=t;
  const policy=t.mode==='replay'?
    (state.ai.enabled?'遇到支持的故障，执行机将向 '+modelName()+' 发送转换函数代码、报错行、异常类型和字段映射。仅允许一处修改，测试通过后续跑一次。':'未启用模型。出现异常时任务将停止，不会自动修复。'):
    '项目按普通入口执行，出现故障不会自动重试。';
  show('运行项目 v'+t.number,`<h3>${esc(t.name)}</h3><p>${policy}</p><p>程序以本机用户权限运行。请仅执行可信项目。</p>`,btn('confirmRun','确认运行','','primary'));
}
let performOp;
function promptProject(name,body,button,callback){
  performOp=callback;
  show(name,body+'<p role="alert" id="opError"></p>',opButton('confirm',button,'','primary'));
}
function fieldInput(id,name,placeholder='',value=''){
  return `<label class="deviceInput">${name}<input id="${id}" placeholder="${placeholder}" value="${value}" autocomplete="off" required></label>`;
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
  if(op==='sample'){
    await requestOp('sample');await refresh();toast('库存示例已就绪，未执行。');return;
  }
  if(op==='import')return show('导入可信项目',`<p>在枫白目录中执行以下命令，替换为含 project.json 的项目目录。只生成本机授权的版本快照，不会执行或发送。</p>
    <pre>python fengbai.py project "项目目录"</pre><p>受管项目可以参考 examples/repair_project。代码更改后再次执行此命令生成新版本。</p>`);
  if(op==='codex')return ask('启用本机 Codex','请先登录本机 Codex CLI。受管错误发生时会把 transform 源码、报错行、异常类型和字段映射发给模型。验收时还会发送候选行。可能消耗模型额度，本次设置仅在当前服务进程生效。','启用 Codex',()=>requestOp('codex'));
  if(op==='ai_off')return ask('停用模型','本次服务将停用后续模型调用和自动发布。已发出的请求可能仍会完成。','停用',()=>requestOp('ai_off'));
  if(op==='automatic'){
    const enabled=!state.sync.automatic;
    return ask(enabled?'开启自动验收并发布':'关闭自动发布',enabled?'主控将处理现有和后续待验收的修改。独立复测及主控模型通过后，生成新版本并向仍获授权的原设备分发。执行端需对新版本再次授权。':'后续修复需手动确认复测和发布。','确认',()=>requestOp('automatic',{enabled}));
  }
  if(op==='listen')return promptProject('开启主控同步',
    `<p>先运行 <code>python -m pip install -r requirements-sync.txt</code>。填写这台电脑的局域网 IPv4 地址。127.0.0.1 只适合同机测试。</p>
    ${fieldInput('host','本机 IPv4 地址','填写本机的局域网地址')}${fieldInput('port','HTTPS 端口','','18777')}
    <p>开启后将在服务重启时恢复此监听。请仅在可信局域网内使用。</p>`,'开启监听',()=>requestOp('listen',{host:val('host'),port:Number(val('port'))}));
  if(op==='stop')return ask('停止监听','停止后设备暂时无法签收，已配对信息和本机数据保留。','停止监听',()=>requestOp('stop'));
  if(op==='invite'){
    const l=state.sync.listener, result=await requestOp('invite');
    return show('一次性配对码',`<p>在执行端点击「连接主控」，通过可信渠道核对以下三项。配对码五分钟内限用一次，请勿公开。</p>
      <p>主控地址</p><pre>${esc(l.url)}</pre><p>SHA-256 证书指纹</p><pre>${esc(l.pin)}</pre>
      <p>配对码 · ${stamp(result.expires)} 过期</p><pre>${esc(result.code)}</pre>`);
  }
  if(op==='pair')return promptProject('连接主控',fieldInput('peerName','本机设备名')+fieldInput('hubUrl','主控 HTTPS 地址')+
    fieldInput('peerPin','SHA-256 证书指纹')+fieldInput('peerCode','一次性配对码')+
    '<p>请独立核对主控证书指纹。签收项目后仍需本机授权才能运行。</p>','确定连接',
    ()=>requestOp('pair',{name:val('peerName'),url:val('hubUrl'),pin:val('peerPin'),code:val('peerCode')}));
  if(op==='leave')return ask('解除配对','移除本机配对凭据，未上传的回执将留在本机。请同时在主控撤销设备。重新配对会取得新身份，不能覆盖旧身份的项目。','解除配对',()=>requestOp('leave'));
  if(op==='revoke')return ask('撤销设备','只阻止后续同步。已经签收的文件、运行中的任务和本机授权仍由执行端管理。','确认撤销',()=>requestOp('revoke',{device:id}));
  if(op==='report'){
    const r=state.sync.reports.find(r=>r.id===id);
    const body=patchBox(r.result.patch)+`<p>${sourceLabel(r.device)} · v${r.version} · ${r.result.tests} 项测试通过 · 复用 ${r.result.reused} 步</p>
    <p>主控将从已导入的基线复测。若已配置模型，还会进行独立 AI 验收。通过后生成新版并分发给仍在该基线上的原设备。</p>`;
    if(['pending','failed','ai_error'].includes(r.review))return promptProject('复测并发布修复',body,'复测并发布',()=>requestOp('review',{id}));
    return show(reviewNames[r.review],body);
  }
  if(!t)throw Error('项目已变化，请刷新。');
  const key=projectKey(t);
  const header=`<b>${esc(t.name)} · v${t.number}</b><code>${esc(t.digest)}</code>`;
  if(op==='inspect'){
    const data=await requestOp('versions',{project:t.project});
    const old=data.versions.filter(v=>v.version<t.number);
    const versions=t.local&&old.length?`<p>历史版本</p>${old.map(v=>`<div class="between"><span>v${v.version} · ${esc(v.reason)} · ${stamp(v.created)}</span>${opButton('restore','回滚为新版',t.id+'|'+t.revision+'|'+v.version,'small')}</div>`).join('')}`:'';
    return show('版本详情',header+`<p>在本机数据目录核对 <code>releases/${t.project}/${t.digest}/</code> 中的文件。</p><pre>${esc(t.files.join('\n'))}</pre>${versions}`,
      opButton(t.ready?'disable':'authorize',t.ready?'停用本机授权':'授权此版本',t.id,'primary'));
  }
  if(op==='disable'||op==='authorize'){
    const allow=op==='authorize';
    return promptProject(allow?'授权此版本运行':'停用本机授权',header+
      (allow?'<p>允许此版本的 Python 代码和测试以当前用户权限运行。请核对代码、依赖和来源。授权本身不运行项目。</p>':'<p>停止后续执行，不会终止已在运行的任务。</p>'),
      '确认',()=>requestOp(op,key));
  }
  if(op==='publish'){
    const peers=enabledDevices();
    if(!peers.length)return show('尚未配对设备','<p>请先开启主控同步，生成配对码并在执行端连接。</p>');
    return promptProject('选择设备发布',header+
      `<p>本次同步以下文件。请核对没有密钥或业务数据。离线设备将在重连后拉取。</p><pre>${esc(t.files.join('\n'))}</pre>
      ${peers.map(d=>`<label class="row"><input type="checkbox" name="target" value="${esc(d.id)}">${esc(d.name)} · ${reach(d)?'在线':'离线'}</label>`).join('')}`,
      '发布并等待签收',()=>{
        const devices=[...modal.querySelectorAll('[name=target]:checked')].map(el=>el.value);
        if(!devices.length)throw Error('至少选择一台设备。');
        return requestOp('publish',{...key,devices});
      });
  }
}
document.addEventListener('click',async event=>{
  const b=event.target.closest('[data-project]');
  if(!b||sending)return;
  const {project:op,id}=b.dataset;
  b.disabled=true;
  try{
    if(op==='restore'){
      const [task,revision,version]=id.split('|');
      const t=latest(task);
      if(t?.revision!==revision)throw Error('已出现新版本，请重新核对。');
      promptProject('确认回滚',`<p>使用 v${Number(version)} 的代码建立一个新版本，保留所有版本记录。回滚完成后按需重新发布到指定设备。</p>`,'确认回滚',
        ()=>requestOp('restore',{...projectKey(t),version:Number(version)}));
      return;
    }
    await projectAction(op,id);
  }catch(error){
    if($('opError')&&modal.open)$('opError').textContent=error.message;
    else {modal.close();toast(error.message)}
  }finally{b.disabled=false}
});
