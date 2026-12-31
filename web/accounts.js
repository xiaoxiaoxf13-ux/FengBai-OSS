'use strict';

// The master password and account fields never enter the scheduler's state or exports.
const accounts=(()=>{
  const encoder=new TextEncoder(),decoder=new TextDecoder();
  const idleMs=300000;
  let root,session,epoch=0,timeout,deadline=0,maskTimer,noticeTimer;
  const changes=typeof BroadcastChannel==='function'?new BroadcastChannel('fengbai-oss-account-lock'):null;
  if(changes)changes.onmessage=()=>{if(root)lock()};
  const random=n=>crypto.getRandomValues(new Uint8Array(n));
  function b64(bytes){
    let text='';
    for(let i=0;i<bytes.length;i+=8192)text+=String.fromCharCode(...bytes.subarray(i,i+8192));
    return btoa(text);
  }
  const bytes=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0));
  async function derive(master,salt){
    const base=await crypto.subtle.importKey('raw',encoder.encode(master),'PBKDF2',false,['deriveKey']);
    return crypto.subtle.deriveKey({name:'PBKDF2',hash:'SHA-256',salt:bytes(salt),iterations:600000},
      base,{name:'AES-GCM',length:256},false,['encrypt','decrypt']);
  }
  async function request(action,body={}){
    if(JSON.stringify(body).length>4194304)throw Error('账号库容量已满，请缩短备注。');
    try{
      return await api('/api/accounts/'+action,body);
    }catch(error){
      if(error.status===409)throw Error('账号库已更新，请刷新并重新解锁。');
      throw Error('账号库读写失败，请检查本机服务。');
    }
  }
  async function decrypt(snapshot,key){
    try{
      const plain=await crypto.subtle.decrypt({name:'AES-GCM',iv:bytes(snapshot.iv)},key,bytes(snapshot.blob));
      const value=JSON.parse(decoder.decode(plain));
      if(value.version!==1||!Array.isArray(value.items)||bytes(value.token).length!==32)throw Error();
      return {...value,key,rev:snapshot.rev,salt:snapshot.salt};
    }catch{throw Error('解锁失败，请检查主密码或账号库文件。')}
  }
  async function write(previous,items,key=previous.key,salt=previous.salt){
    const generation=epoch;
    const iv=random(12),token=b64(random(32));
    const encoded=encoder.encode(JSON.stringify({version:1,token,items}));
    const encrypted=await crypto.subtle.encrypt({name:'AES-GCM',iv},key,encoded);
    if(generation!==epoch||(previous.rev&&previous!==session))throw Error('账号库已锁定。');
    const result=await request('save',{rev:previous.rev,token:previous.token,nextToken:token,
      salt,iv:b64(iv),blob:b64(new Uint8Array(encrypted))});
    return {key,salt,rev:result.rev,token,items};
  }
  function touch(){
    if(!session)return;
    if(Date.now()>=deadline){lock();return}
    deadline=Date.now()+idleMs;
    clearTimeout(timeout);
    timeout=setTimeout(lock,idleMs);
  }
  function clear(){
    epoch++;
    clearTimeout(timeout);
    clearTimeout(maskTimer);
    clearTimeout(noticeTimer);
    session=null;
    if(root)root.replaceChildren();
  }
  function leave(){
    clear();
    root=null;
  }
  function lock(){
    if(!root)return;
    clear();
    gate();
  }
  function mount(el){
    leave();
    root=el;
    gate();
  }
  window.addEventListener('pagehide',leave);
  window.addEventListener('pageshow',e=>{
    if(e.persisted&&$('accountsPage'))mount($('accountsPage'));
  });
  for(const event of ['pointerdown','keydown','input','wheel']){
    document.addEventListener(event,touch,{capture:true,passive:true});
  }
  document.addEventListener('visibilitychange',()=>{
    if(session&&Date.now()>=deadline)lock();
    if(document.hidden)conceal();
  });
  const header=(description,actions='')=>'<div class="vaultHeading between wrap">'+
    '<div><h1>账号管理</h1><p>'+description+'</p></div><div class="row wrap">'+actions+'</div></div>';
  const field=(label,id,type,extra='')=>'<label>'+label+'<input id="'+id+'" type="'+type+'" '+extra+'></label>';
  const confirmation=()=>field('确认主密码','repeatMaster','password','required autocomplete="new-password" placeholder="再次输入主密码"');
  const masterField=(id,label,creating)=>field(label,id,'password','required autocomplete="'+
    (creating?'new-password':'current-password')+'" placeholder="'+(creating?'至少 12 个字符':'输入主密码')+'"');
  function message(error){
    return error.name==='Error'?error.message:'操作未完成，请检查本机服务后重试。';
  }
  async function gate(){
    const generation=epoch;
    root.innerHTML=header('')+'<div class="empty">正在读取本机账号库…</div>';
    try{
      if(!window.crypto?.subtle)throw Error('当前环境不支持加密，请使用本机地址打开工作台。');
      const snapshot=await request('read');
      if(generation!==epoch)return;
      const create=snapshot.rev===0;
      root.innerHTML=header('网站账号仅保存在本机，不会提供给任务或执行设备。')+
        '<form id="vaultGate" class="panel vaultForm" autocomplete="off">'+
        '<span class="vaultGlyph">'+I('lock')+'</span><h2>'+(create?'创建本机账号库':'解锁本机账号库')+'</h2>'+
        '<p>'+(create?'主密码用于加密本机账号。请妥善保管，忘记后无法恢复。':'离开账号页或 5 分钟无操作后自动锁定。')+'</p>'+
        masterField('master','主密码',create)+(create?confirmation():'')+
        '<div role="alert"></div><button type="submit" class="btn primary">'+(create?'创建并解锁':'解锁')+'</button></form>';
      const form=$('vaultGate');
      form.onsubmit=async e=>{
        e.preventDefault();
        const submit=form.querySelector('button'),error=form.querySelector('[role=alert]');
        if(submit.disabled)return;
        submit.disabled=true;
        error.textContent='';
        try{
          const master=$('master').value;
          if(create)checkNewMaster(master);
          const salt=create?b64(random(16)):snapshot.salt;
          const key=await derive(master,salt);
          if(generation!==epoch)return;
          const opened=create?await write({rev:0,token:''},[],key,salt):await decrypt(snapshot,key);
          if(generation!==epoch)return;
          form.reset();
          session=opened;
          deadline=Date.now()+idleMs;
          touch();
          showList();
        }catch(err){
          error.textContent=message(err);
          submit.disabled=false;
        }
      };
    }catch(err){
      if(generation!==epoch)return;
      root.innerHTML=header('本机账号库未连接')+'<div><p role="alert">'+esc(message(err))+
        '</p><button class="btn" id="vaultRetry">重新读取</button></div>';
      $('vaultRetry').onclick=lock;
    }
  }
  function checkNewMaster(value){
    if(Array.from(value).length<12)throw Error('请设置至少 12 个字符的主密码。');
    if(value!==$('repeatMaster').value)throw Error('两次输入的主密码不一致。');
  }
  function loginUrl(value){
    const url=value.trim();
    if(!url)return '';
    try{
      const parsed=new URL(/^[a-z][a-z\d+.-]*:/i.test(url)?url:'https://'+url);
      if(['http:','https:'].includes(parsed.protocol)&&!parsed.username&&!parsed.password)return parsed.href;
    }catch{}
    throw Error('请填写有效的 HTTP 或 HTTPS 地址，网址中不能包含账号密码。');
  }
  function notice(text){
    const box=$('vaultNotice');
    if(!box)return;
    clearTimeout(noticeTimer);
    box.textContent=text;
    noticeTimer=setTimeout(()=>{box.textContent=''},3500);
  }
  function conceal(){
    clearTimeout(maskTimer);
    if(!root)return;
    for(const el of root.querySelectorAll('.secretVisible')){
      el.textContent='••••••••';
      el.classList.remove('secretVisible');
      el.nextElementSibling.textContent='显示';
    }
    const input=$('accountPassword');
    if(input){input.type='password';$('togglePassword').textContent='显示'}
  }
  const command=(name,action,index)=>'<button type="button" class="vaultLink" data-account="'+action+'" data-index="'+index+'">'+name+'</button>';
  function renderRows(){
    conceal();
    const query=$('vaultSearch').value.trim().toLowerCase();
    const rows=[];
    session.items.forEach((item,i)=>{
      if(![item.site,item.url,item.user,item.note].some(v=>v.toLowerCase().includes(query)))return;
      const link=item.url?'<a href="'+esc(loginUrl(item.url))+'" target="_blank" rel="noopener noreferrer">'+
        esc(new URL(item.url).host)+' ↗</a>':'';
      rows.push(['<strong>'+esc(item.site)+'</strong>'+link,
        '<div class="row"><span>'+esc(item.user)+'</span>'+command('复制','user',i)+'</div>',
        '<div class="row"><span class="vaultMask">••••••••</span>'+command('显示','show',i)+command('复制','password',i)+'</div>',
        esc(item.note||'—'),esc(new Date(item.updated).toLocaleString('zh-CN',{hour12:false})),
        '<div class="row">'+command('编辑','edit',i)+command('删除','delete',i)+'</div>']);
    });
    const columns=['网站','登录账号','密码','备注','更新时间','操作'];
    $('vaultRows').innerHTML=rows.length?
      '<table><thead><tr>'+columns.map(c=>'<th scope="col">'+c+'</th>').join('')+'</tr></thead><tbody>'+
      rows.map(row=>'<tr>'+row.map((cell,i)=>'<td data-label="'+columns[i]+'">'+cell+'</td>').join('')+'</tr>').join('')+
      '</tbody></table>':'<div class="empty">'+(session.items.length?'没有匹配的账号':'还没有账号，点击「新增账号」开始保存。')+'</div>';
  }
  function showList(query=''){
    root.innerHTML=header('本机账号库 · '+session.items.length+' 个账号 · 5 分钟无操作后锁定',
      '<button class="btn small" id="changeMaster">修改主密码</button>'+
      '<button class="btn small" id="lockVault">'+I('lock')+'锁定</button>'+
      '<button class="btn primary" id="newAccount">'+I('add')+'新增账号</button>')+
      '<section class="panel"><div class="vaultToolbar between wrap"><div class="row wrap"><h2>网站账号</h2><small role="status" id="vaultNotice"></small></div>'+
      '<label class="vaultSearch">'+I('search')+'<input type="search" id="vaultSearch" aria-label="搜索网站、账号或备注" placeholder="搜索网站、账号或备注" autocomplete="off"></label></div>'+
      '<div id="vaultRows"></div></section><p class="vaultNote">密码显示 15 秒后隐藏。复制的内容可能保留在系统剪贴板历史中。</p>'+
      '<dialog id="vaultDialog" aria-labelledby="vaultTitle"></dialog>';
    $('vaultSearch').value=query;
    $('vaultSearch').oninput=renderRows;
    $('lockVault').onclick=()=>{lock();changes?.postMessage('lock')};
    $('newAccount').onclick=()=>editAccount(-1);
    $('changeMaster').onclick=changeMaster;
    $('vaultRows').onclick=async e=>{
      const button=e.target.closest('button[data-account]');
      if(!button||!session)return;
      const i=Number(button.dataset.index),item=session.items[i],action=button.dataset.account;
      if(action==='edit')return editAccount(i);
      if(action==='delete')return removeAccount(i);
      if(action==='show'){
        const target=button.previousElementSibling,hide=target.classList.contains('secretVisible');
        conceal();
        if(!hide){
          target.textContent=item.password;
          target.classList.add('secretVisible');
          button.textContent='隐藏';
          maskTimer=setTimeout(conceal,15000);
        }
        return;
      }
      if(action==='password'||action==='user'){
        try{await navigator.clipboard.writeText(item[action]);notice(action==='password'?'密码已复制':'账号已复制')}
        catch{notice('剪贴板不可用，请手动复制。')}
      }
    };
    renderRows();
  }
  function editor(title,html,saveLabel,perform){
    conceal();
    const dialog=$('vaultDialog'),active=session;
    dialog.innerHTML='<div class="vaultTitle"><h2 id="vaultTitle">'+title+'</h2></div>'+
      '<form class="vaultForm" autocomplete="off">'+html+
      '<div role="alert"></div><div class="row vaultActions"><button type="button" class="btn">取消</button>'+
      '<button type="submit" class="btn primary">'+saveLabel+'</button></div></form>';
    const form=dialog.querySelector('form'),cancel=form.querySelector('button'),submit=form.querySelector('[type=submit]');
    const error=form.querySelector('[role=alert]');
    cancel.onclick=()=>dialog.close();
    dialog.oncancel=e=>{if(submit.disabled)e.preventDefault()};
    dialog.onclose=()=>{dialog.replaceChildren();dialog.oncancel=null;dialog.onclose=null};
    form.onsubmit=async e=>{
      e.preventDefault();
      if(submit.disabled||session!==active)return;
      submit.disabled=cancel.disabled=true;
      error.textContent='';
      try{
        const updated=await perform(active);
        if(session!==active)return;
        const rekey=updated.salt!==active.salt;
        session=updated;
        if(rekey)changes?.postMessage('changed');
        const query=$('vaultSearch').value;
        dialog.close();
        showList(title==='新增账号'?'':query);
        notice(title==='删除账号'?'已删除':'已保存');
      }catch(err){
        error.textContent=message(err);
        submit.disabled=cancel.disabled=false;
      }
    };
    dialog.showModal();
  }
  function editAccount(index){
    const old=session.items[index];
    editor(old?'编辑账号':'新增账号',
      field('网站名称','accountSite','text','maxlength="120" required placeholder="例如 代码托管平台"')+
      field('登录网址（可选）','accountUrl','text','maxlength="2048" inputmode="url" placeholder="https://…"')+
      field('登录账号','accountUser','text','maxlength="320" required autocomplete="off" spellcheck="false" placeholder="手机号、邮箱或用户名"')+
      '<label>密码<span class="row"><input id="accountPassword" type="password" maxlength="4096" autocomplete="new-password" '+
        (old?'placeholder="留空保留原密码"':'required placeholder="输入网站密码"')+'><button id="togglePassword" class="btn" type="button">显示</button></span></label>'+
      field('备注（可选）','accountNote','text','maxlength="500" placeholder="例如 个人项目"'),
      '保存',active=>{
        const site=$('accountSite').value.trim(),user=$('accountUser').value.trim(),url=loginUrl($('accountUrl').value);
        const password=$('accountPassword').value||old?.password;
        if(!site||!user||!password)throw Error('请填写网站名称、账号和密码。');
        if(active.items.some((a,i)=>i!==index&&a.site===site&&a.user===user&&a.url===url))throw Error('该网站已存在此账号，请编辑原记录。');
        const item={site,user,url,password,note:$('accountNote').value.trim(),updated:Date.now()};
        const items=active.items.slice();
        if(old)items[index]=item;
        else items.unshift(item);
        return write(active,items);
      });
    $('accountSite').value=old?.site||'';
    $('accountUser').value=old?.user||'';
    $('accountNote').value=old?.note||'';
    $('accountUrl').value=old?.url||'';
    $('togglePassword').onclick=()=>{
      const input=$('accountPassword'),hidden=input.type==='password';
      conceal();
      if(hidden){
        input.type='text';
        $('togglePassword').textContent='隐藏';
        maskTimer=setTimeout(conceal,15000);
      }
    };
  }
  function removeAccount(index){
    const item=session.items[index];
    editor('删除账号','<p>确定从本机账号库删除「'+esc(item.site)+'」的账号 <strong>'+esc(item.user)+'</strong>？删除后无法撤销。</p>',
      '确认删除',active=>write(active,active.items.filter((_,i)=>i!==index)));
  }
  function changeMaster(){
    editor('修改主密码',masterField('oldMaster','当前主密码',false)+masterField('newMaster','新主密码',true)+confirmation()+
      '<small>请妥善保管新主密码，忘记后无法恢复。</small>','保存',async active=>{
      const master=$('newMaster').value,current=$('oldMaster').value;
      checkNewMaster(master);
      const snapshot=await request('read');
      if(snapshot.rev!==active.rev)throw Error('账号库已更新，请刷新并重新解锁。');
      await decrypt(snapshot,await derive(current,snapshot.salt));
      const salt=b64(random(16));
      return write(active,active.items,await derive(master,salt),salt);
    });
  }
  return {mount,leave};
})();
