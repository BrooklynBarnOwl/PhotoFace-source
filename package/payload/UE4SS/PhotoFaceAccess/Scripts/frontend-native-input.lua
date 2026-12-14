-- Native hit targets track the collapsed/expanded PhotoFace presentation.
local source=debug.getinfo(1,'S').source:gsub('^@',''):gsub('\\','/')
local bridge=assert(source:match('^(.*)/Scripts/[^/]+$'))..'/bridge/'
local actions,built,buttons={},{},{}
local serial=0
local function read(key)
 local f=io.open(bridge..key..'.cfg','r');if not f then return '' end
 local v=f:read('*a');f:close();return v
end
local function write(key,v)
 local f=assert(io.open(bridge..key..'.cfg','w'));f:write(v);f:close()
end
local buttonClass=StaticFindObject('/Script/UMG.Button')
RegisterHook('/Script/UMG.Widget:ForceLayoutPrepass',function(context)
 local action=actions[context:get():GetFullName()]
 if not action then return end
 if action=='toggle' then write('panel_open',read('panel_open')=='1' and '0' or '1');return end
 if action=='minimize' then write('panel_open','0');return end
 if action=='language' then write('language_menu',read('language_menu')=='1' and '0' or '1');return end
 if action=='symmetry' then write('force_symmetry',read('force_symmetry')=='0' and '1' or '0');return end -- local addition (default on)
 -- Local addition: Restore original asks Confirm / Cancel first.
 if action=='undo' then write('confirm_restore','1');return end
 if action=='restore_cancel' then write('confirm_restore','0');return end
 if action=='restore_confirm' then write('confirm_restore','0');action='restoreall' end
 if action:match('^locale_') then write('ui_language',action:sub(8));write('language_menu','0');return end
 serial=serial+1;write('photo_request',action..'_native_'..os.time()..'_'..serial)
end)
-- Local change: layout matches app.js (UI units). The toggle sits just left of the
-- Character Studio top toolbar, anchored to the top centre (6th field = true).
-- The open panel's origin is (24,150); rows mirror app.js LAYOUT ({top, height, actions}).
local PX,PY=24,150
local specs={{'toggle',-170,21,36,36,true},{'minimize',PX+374,PY+12,32,32},{'language',PX+310,PY+12,56,32}}
local layout={{104,40,{'pick'}}}
for i,row in ipairs({{'preset','preset_undo'},{'fit'},{'undo'},{'symmetry'},{'hair','hair_undo'},{'haircolor','haircolor_undo'},{'skin','skin_undo'},{'makeup','makeup_undo'},{'eyes','eyes_undo'},{'matchall'},{'cancel'}}) do
 layout[#layout+1]={248+(i-1)*44,38,row}
end
for _,entry in ipairs(layout) do
 local row=entry[3]
 for c,action in ipairs(row) do
  local full=#row==1
  specs[#specs+1]={action,PX+(full and 20 or 20+(c-1)*195),PY+entry[1],full and 380 or 185,entry[2]}
 end
end
-- Confirm / Cancel share the Restore original row (second layout row).
specs[#specs+1]={'restore_confirm',PX+20,PY+336,185,38}
specs[#specs+1]={'restore_cancel',PX+215,PY+336,185,38}
local locales={'auto','en-US','ru-RU','de-DE','fr-FR','es-ES','it-IT','pt-BR','pt-PT','pl-PL','tr-TR','nl-NL','ja-JP','ko-KR','zh-CN','zh-TW'}
for i,id in ipairs(locales) do specs[#specs+1]={'locale_'..id,PX+20+((i-1)%4)*96,PY+64+math.floor((i-1)/4)*43,88,36} end
LoopInGameThreadWithDelay(150,function()
 local ok,err=pcall(function()
  for _,view in ipairs(FindAllOf('B1UIModView') or {}) do
   if view:IsValid() and view.modId:ToString()=='PhotoFace_9CYVRD/FaceProbe' then
    local w=view.ContainerWidget
    if w and w:IsValid() and not built[w:GetFullName()] then
     local tree=w.WidgetTree;local root=tree.RootWidget
     if root and root:IsValid() then
      root:SetVisibility(4)
      for i=root:GetChildrenCount()-1,0,-1 do
       local child=root:GetChildAt(i)
       if child:GetFName():ToString():match('^PhotoFaceNative_') then child:RemoveFromParent() end
      end
      for _,spec in ipairs(specs) do
       local b=StaticConstructObject(buttonClass,tree,FName('PhotoFaceNative_'..spec[1]..'_'..os.time()))
       assert(b and b:IsValid(),'Could not create native button')
       b:SetBackgroundColor({R=0,G=0,B=0,A=0})
       local slot=root:AddChildToCanvas(b)
       if spec[6] then slot:SetAnchors({Minimum={X=0.5,Y=0},Maximum={X=0.5,Y=0}}) end
       slot:SetPosition({X=spec[2],Y=spec[3]});slot:SetSize({X=spec[4],Y=spec[5]});slot:SetZOrder(100)
       b.OnClicked:Add(b,'ForceLayoutPrepass');actions[b:GetFullName()]=spec[1]
       buttons[#buttons+1]={object=b,action=spec[1]}
      end
      built[w:GetFullName()]=true
     end
    end
   end
  end
  local opened=read('panel_open')=='1';local busy=read('photo_busy'):match('1')~=nil;local languageMenu=read('language_menu')=='1'
  local confirming=read('confirm_restore')=='1'
  -- Local feature: only on Character Studio's Face tab (kept while a run is busy, so Cancel stays reachable).
  local shown=read('face_tab')=='1' or busy
  for _,entry in ipairs(buttons) do
   if entry.object:IsValid() then
    local header=entry.action=='toggle' or entry.action=='minimize' or entry.action=='language'
    local choice=entry.action:match('^locale_')~=nil
    local visible=shown and (entry.action=='toggle' or (opened and (header or (choice==languageMenu))))
    if entry.action=='undo' then visible=visible and not confirming end
    if entry.action=='restore_confirm' or entry.action=='restore_cancel' then visible=visible and confirming end
    entry.object:SetVisibility(visible and 0 or 1)
    entry.object:SetIsEnabled(header or choice or entry.action:match('undo')~=nil or entry.action=='restore_cancel' or entry.action=='cancel' or not busy)
   end
  end
 end)
 if not ok then print('[PhotoFace native input] '..tostring(err)..'\n') end
end)
