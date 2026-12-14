(function(){
 'use strict';
 var root=wf.root,box=wf.content,opened=false,menu=false,locale='en-US',requested='auto',game='en-US',payload={key:'ready',params:{}};
 var catalogs=window.PF_I18N,ids=['auto','en-US','ru-RU','de-DE','fr-FR','es-ES','it-IT','pt-BR','pt-PT','pl-PL','tr-TR','nl-NL','ja-JP','ko-KR','zh-CN','zh-TW'];
 document.getElementById('title-bar').style.display='none';
 var resize=document.getElementById('resize-handle');if(resize)resize.style.display='none';
 box.style.cssText='position:static;padding:0;overflow:visible';
 function t(key,p){var s=(catalogs[locale]||{})[key]||catalogs['en-US'][key]||key;return s.replace(/\{(\w+)\}/g,function(_,k){return p&&p[k]!=null?p[k]:'';});}
 box.innerHTML='<button id="pf-icon" title="PhotoFace" style="position:absolute;display:flex;align-items:center;justify-content:center;left:0;top:0;width:56px;height:56px;padding:0;margin:0;line-height:0;border-radius:18px;background:#f1f7f7;border:1px solid #b7d8d7">'+
 '<svg style="display:block;flex-shrink:0" width="30" height="30" viewBox="0 0 32 32"><g fill="none" stroke="#28515d" stroke-width="2" stroke-linecap="round"><path d="M10 3H5a2 2 0 0 0-2 2v5M22 3h5a2 2 0 0 1 2 2v5M3 22v5a2 2 0 0 0 2 2h5M29 22v5a2 2 0 0 1-2 2h-5M9 11c0-9 14-9 14 0v6c0 9-14 9-14 0zM12 13h1m6 0h1m-7 7c2 1 4 1 6 0"/></g></svg></button>'+
 '<div id="pf-panel" style="position:absolute;left:0;top:60px;width:420px;height:926px;background:rgba(242,247,249,.97);border:1px solid #d1e1e5;border-radius:20px;color:#263d47;overflow:hidden">'+
 '<b style="position:absolute;left:20px;top:20px;font-size:21px">PhotoFace</b><button id="pf-language" style="position:absolute;left:310px;top:12px;width:56px;height:32px;padding:0;margin:0;border-radius:10px;background:#deebed;color:#28515d;font-size:13px"></button><button style="position:absolute;left:374px;top:12px;width:32px;height:32px;padding:0;margin:0;border:0;border-radius:10px;background:#deebed;color:#28515d">−</button>'+
 '<div id="pf-form"><div id="pf-intro" style="position:absolute;left:20px;top:60px;width:380px;font-size:13px;line-height:18px"></div>'+
 '<div id="pf-buttons"></div>'+
 '<div id="pf-files" style="position:absolute;left:20px;top:150px;width:380px;max-height:76px;overflow:hidden;font-size:12px;line-height:15px;color:#3c5964;white-space:pre"></div>'+
 '<div style="position:absolute;left:20px;top:236px;width:380px;border-top:1px solid #d1e1e5"></div>'+
 '<div id="pf-status" style="position:absolute;left:20px;top:738px;width:380px;max-height:72px;overflow:hidden;font-size:13px;line-height:18px;white-space:pre-wrap"></div>'+
 '<div id="pf-footer" style="position:absolute;left:20px;top:818px;width:380px;max-height:48px;overflow:hidden;font-size:12px;line-height:16px;color:#59717c"></div>'+
 '<div id="pf-tip" style="position:absolute;left:20px;top:874px;width:380px;padding-top:10px;border-top:1px solid #d1e1e5;font-size:13px;line-height:17px;font-weight:bold;color:#28515d"></div></div><div id="pf-languages"></div></div>';
 // Local change: button layout (panel units), as [top, height, actions]. Must match the
 // native hit targets in frontend-native-input.lua (panel origin 24,150): full width
 // x=20 w=380; halves x=20/215 w=185. Load photos sits on its own above the file list.
 var LAYOUT=[[104,40,['pick']]];
 [['preset','preset_undo'],['fit'],['undo'],['symmetry'],['hair','hair_undo'],['haircolor','haircolor_undo'],['skin','skin_undo'],['makeup','makeup_undo'],['eyes','eyes_undo'],['matchall'],['cancel']]
  .forEach(function(row,i){LAYOUT.push([248+i*44,38,row]);});
 var ACTIONS=[],symmetry=true,files=[],confirming=false,faceTab=false,busy=false;
 LAYOUT.forEach(function(L){var row=L[2];row.forEach(function(a,c){var b=document.createElement('button');b.id='pf-'+a;ACTIONS.push(a);
  b.style.cssText='position:absolute;left:'+(row.length===1?20:20+c*195)+'px;top:'+L[0]+'px;width:'+(row.length===1?380:185)+'px;height:'+L[1]+'px;margin:0;padding:0 6px;font-size:13px;line-height:15px;text-align:center';
  if(a==='matchall'||a==='pick')b.style.fontWeight='bold';
  if(a==='cancel'){b.style.background='#f6e3df';b.style.color='#8a2c1d';b.style.border='1px solid #d9a497';}
  if(a==='pick'){b.style.background='#2f6f80';b.style.color='#ffffff';b.style.border='0';b.style.fontSize='14px';}
  document.getElementById('pf-buttons').appendChild(b);});});
 // Restore original asks first: its row turns into Confirm | Cancel (native targets at the same place).
 [['restore_confirm',20,'#b54b3a','#ffffff'],['restore_cancel',215,'#deebed','#28515d']].forEach(function(x){
  var b=document.createElement('button');b.id='pf-'+x[0];ACTIONS.push(x[0]);
  b.style.cssText='position:absolute;display:none;left:'+x[1]+'px;top:336px;width:185px;height:38px;margin:0;padding:0 6px;font-size:13px;font-weight:bold;text-align:center;border:0;background:'+x[2]+';color:'+x[3];
  document.getElementById('pf-buttons').appendChild(b);});
 var grid=document.getElementById('pf-languages');
 ids.forEach(function(id,i){var b=document.createElement('button');b.id='pf-lang-'+id;b.style.cssText='position:absolute;left:'+(20+(i%4)*96)+'px;top:'+(64+Math.floor(i/4)*43)+'px;width:88px;height:36px;padding:2px;margin:0;font-size:12px;line-height:14px;border-radius:8px';grid.appendChild(b);});
 function resolve(id){if(catalogs[id])return id;var prefix=id.split('-')[0];return Object.keys(catalogs).filter(function(k){return k.split('-')[0]===prefix;})[0]||'en-US';}
 function releaseHover(){try{inzoi.view.hover(false);}catch(e){}}
 root.addEventListener('mouseenter',releaseHover);root.addEventListener('mouseleave',releaseHover);
 // Local feature (photosensitivity): while PhotoFace works (hair/preset/makeup scans swap
 // hairstyles and heads many times), a calm curtain covers the game view so nothing flashes.
 // PhotoFace's own screenshots are taken without UI, so its measurements still see the character.
 // It fades in/out slowly and stays up briefly between steps so it does not blink itself.
 var curtain=document.createElement('div'),lastBusy=0,beat=0;
 curtain.style.cssText='position:fixed;left:0;top:0;width:100vw;height:100vh;z-index:1;pointer-events:none;opacity:0;transition:opacity .9s ease;background:#2f3a3f;display:flex;align-items:center;justify-content:center';
 curtain.innerHTML='<div style="max-width:46vw;text-align:center;color:#dfe9ec;font-family:var(--inzoi-font-ui),\'Segoe UI\',sans-serif"><div style="font-size:2.4vh;font-weight:bold;margin-bottom:1.4vh">PhotoFace</div><div id="pf-curtain-text" style="font-size:1.8vh;line-height:2.6vh;white-space:pre-wrap"></div></div>';
 document.body.appendChild(curtain); function render(){
  locale=resolve(requested==='auto'?game:requested);document.documentElement.lang=locale;
  // Local fix: lay the page out in 1920x1080-based UI units and scale it to the
  // real resolution, so it lines up with the native hit targets created by
  // frontend-native-input.lua (which are placed in DPI-scaled UMG units).
  // Closed: icon just left of the top toolbar. Open: panel on the left.
  var s=(window.innerHeight||1080)/1080,vw=(window.innerWidth||1920)/s,L,T,W,H;
  if(opened){L=24;T=150;W=420;H=926;}else{L=Math.round(vw/2-170);T=21;W=36;H=36;}
  root.style.cssText='position:absolute;display:block;left:'+(L*s)+'px;top:'+(T*s)+'px;width:'+W+'px;height:'+H+'px;transform:scale('+s+');transform-origin:0 0;background:transparent;overflow:visible;font-family:var(--inzoi-font-ui),"Segoe UI","Microsoft YaHei","Yu Gothic","Malgun Gothic",sans-serif;';
  // Local feature: only on Character Studio's Face tab (kept while a run is busy).
  root.style.visibility=(faceTab||busy)?'visible':'hidden';
  root.style.zIndex='2';if(busy&&Date.now()/1000-beat<20)lastBusy=Date.now();var veil=Date.now()-lastBusy<2500;  // busy and the helper alive (a crashed helper never leaves it up)
 curtain.style.opacity=veil?'1':'0';
  var icon=document.getElementById('pf-icon');icon.style.display=opened?'none':'flex';icon.style.width=icon.style.height='36px';icon.style.borderRadius='11px';
  icon.firstChild.setAttribute('width','22');icon.firstChild.setAttribute('height','22');
  document.getElementById('pf-panel').style.top='0px';
  document.getElementById('pf-panel').style.display=opened?'block':'none';document.getElementById('pf-form').style.display=menu?'none':'block';grid.style.display=menu?'block':'none';
  ['intro','footer','tip'].concat(ACTIONS).forEach(function(k){document.getElementById('pf-'+k).textContent=t(k);});
  var sb=document.getElementById('pf-symmetry');sb.textContent=t('symmetry')+': '+t(symmetry?'on':'off');
  sb.style.background=symmetry?'#cfe8d8':'#eef2f3';sb.style.color=symmetry?'#1d5b35':'#59717c';sb.style.border='1px solid '+(symmetry?'#8cc4a1':'#c9d6da');
  // '' = the button's normal display (keeps its text centred); 'block' left-aligned it.
  document.getElementById('pf-undo').style.display=confirming?'none':'';
  document.getElementById('pf-restore_confirm').style.display=document.getElementById('pf-restore_cancel').style.display=confirming?'':'none';
  document.getElementById('pf-files').textContent=files.length?files.map(function(f,i){return (i+1)+'. '+(f.length>52?f.slice(0,24)+'...'+f.slice(-24):f);}).join('\n'):t('files_none');
  var p=payload.params||{},s=t(payload.key,p);if(p.files)s+='\n'+t('skipped',p);if(p.other_side)s+='\n'+t('other_side');(p.notes||[]).forEach(function(k){s+='\n'+t(k);});if(p.skipped&&p.skipped.length)s+='\n'+t('notes_skipped',{steps:p.skipped.map(function(k){return t(k);}).join(', ')});document.getElementById('pf-status').textContent=s;document.getElementById('pf-curtain-text').textContent=t('curtain')+'\n\n'+s;
  var lang=document.getElementById('pf-language');lang.textContent=locale==='zh-CN'?'简中':locale==='zh-TW'?'繁中':locale.slice(0,2).toUpperCase();lang.title=t('language');
  ids.forEach(function(id){document.getElementById('pf-lang-'+id).textContent=id==='auto'?t('auto'):catalogs[id].name;});releaseHover();
 }
 function cfg(key){return wf.cli('uimod.cfg_load',{mod_id:wf.MOD_ID,section:'StudioAccess',key:key}).then(function(r){return r.success&&r.data?r.data.value:'';}).catch(function(){return '';});}
 render();setInterval(function(){cfg('panel_open').then(function(v){if(v==='0'||v==='1')opened=v==='1';render();});cfg('language_menu').then(function(v){if(v==='0'||v==='1')menu=v==='1';render();});cfg('photo_status_json').then(function(v){try{if(v)payload=JSON.parse(v);}catch(e){}render();});},400);
 setInterval(function(){cfg('force_symmetry').then(function(v){symmetry=v!=='0';render();});cfg('selected_files').then(function(v){files=v?v.split('|'):[];render();});cfg('confirm_restore').then(function(v){confirming=v==='1';render();});cfg('face_tab').then(function(v){faceTab=v==='1';render();});cfg('photo_busy').then(function(v){busy=/1/.test(v||'');render();});cfg('service_heartbeat').then(function(v){beat=parseInt(v,10)||0;});},400);
 setInterval(function(){cfg('ui_language').then(function(v){if(v)requested=v;render();});cfg('game_language').then(function(v){if(v)game=v;render();});},1000);
})();
