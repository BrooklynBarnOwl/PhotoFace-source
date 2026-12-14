-- Editor face access through the supported BlueLua appearance binding.
local M={}
local MOD='PhotoFace_9CYVRD'
local pending,last_request,frames
local elapsed=0
local tick_info="not-ticked"
local fit,photo_backup
local hairfit,hair_backup
local copy_hair_maps,restore_hair_maps,hair_material_signature
local function cfg(key,value)
 local text=tostring(value):gsub('\\','/'):gsub('"','_'):gsub('[\r\n]',' ')
 local ok,msg=inzoi.cli.execute('uimod.cfg_save mod_id='..MOD..' section=StudioAccess key='..key..' value="'..text..'"')
 if not ok then error(msg or 'cfg write failed') end
end
local function load(key)
 local ok,msg,data=inzoi.cli.execute('uimod.cfg_load mod_id='..MOD..' section=StudioAccess key='..key)
 return ok and data and data:match('"value"%s*:%s*"([^"]*)"') or nil
end
local function component()
 local path=load('target_path')
 if not path then error('Run editor discovery first') end
 local comp=UE.UObject.Load(path)
 if not comp or not comp:IsValid() then error('Editor component is no longer valid; discover again') end
 return comp,path
end
-- Local addition (photosensitivity): while PhotoFace is hiding the hair for a measurement,
-- re-hide it in the same frame as an appearance refresh (a head swap rebuilds the hair
-- renderer visible again). The UE4SS hair script owns the lease and shows it again at the end.
local function keep_hair_hidden(comp)
 local lease=load('hair_visibility_lease')
 if not lease or lease=='' or lease=='0' then return end
 pcall(function()
  local hair=comp:GetOwner().Hair
  if hair then hair:SetHiddenInGame(true,false);hair:SetVisibility(false,false) end
 end)
end
local function values(array)
 local result={}
 for i=1,array:Length() do result[i]=array:Get(i) end
 return result
end
local function csv(v)
 local out={};for i=1,#v do out[i]=string.format('%.9g',v[i]) end
 return table.concat(out,',')
end
local function set_all(comp,v)
 if not comp:IsValid() then error('Editor character closed') end
 local a=comp.AppearanceSetting.Head.FaceShapeParameters
 if a:Length()~=#v then error('Face layout changed') end
 for i=1,#v do a:Set(i,v[i]) end
 INZOI.UB1AppearanceComponent.RefreshAll(comp);keep_hair_hidden(comp)
 for i=1,#v do if math.abs(a:Get(i)-v[i])>0.000002 then error('Face write verification failed') end end
end
local function rollback_fit()
 if fit then
  local saved=fit;fit=nil
  if saved.component:IsValid() and saved.component.AppearanceSetting.Head.BaseHeadId==saved.base_head then
   if saved.original_slim~=nil then saved.component.AppearanceSetting.Head.FaceSkinnyRatio=saved.original_slim end
   set_all(saved.component,saved.original)
  end
 end
end
local function restore()
 if not pending then return end
 local saved=pending
 if not saved.component:IsValid() then error('Editor closed before restore') end
 local array=saved.component.AppearanceSetting.Head.FaceShapeParameters
 array:Set(54,saved.original)
 INZOI.UB1AppearanceComponent.RefreshAll(saved.component)
 local same=array:Length()==#saved.snapshot
 for i=1,array:Length() do if math.abs(array:Get(i)-saved.snapshot[i])>0.000001 then same=false end end
 if not same then error('Parameter comparison after restore failed') end
 pending=nil
 cfg('last_result','PASS: editor param 53 '..string.format('%.7f',saved.original)..' -> 0.8 -> '..string.format('%.7f',array:Get(54))..'; all '..array:Length()..' parameters restored')
end
local function restore_hair_fit()
 if not hairfit then return end
 local state=hairfit
 if not state.component:IsValid() then error('Editor closed before hair restore') end
 if state.component.AppearanceSetting.Head.BaseHeadId~=state.head then error('Head changed before hair restore') end
 local hair=state.component.AppearanceSetting.Head.Hair
 hair.BaseHairId=state.base;hair.MeshId=state.mesh
 restore_hair_maps(hair,state.maps)
 INZOI.UB1AppearanceComponent.RefreshAll(state.component)
 restore_hair_maps(hair,state.maps)
 if hair_material_signature(hair)~=state.material_signature then error('Hair material restore verification failed') end
 if tostring(hair.BaseHairId)~=tostring(state.base) or tostring(hair.MeshId)~=tostring(state.mesh) then error('Hair restore verification failed') end
 hairfit=nil
end
hair_material_signature=function(hair)
 local rows={}
 for key,value in pairs(hair.ScalarParameters) do rows[#rows+1]='s:'..tostring(key)..'='..tostring(value) end
 for key,value in pairs(hair.VectorParameters) do rows[#rows+1]='v:'..tostring(key)..'='..tostring(value.R)..','..tostring(value.G)..','..tostring(value.B)..','..tostring(value.A) end
 for key,value in pairs(hair.OverrideVectorParameters) do rows[#rows+1]='o:'..tostring(key)..'='..tostring(value.R)..','..tostring(value.G)..','..tostring(value.B)..','..tostring(value.A) end
 table.sort(rows);return table.concat(rows,';')
end
copy_hair_maps=function(hair)
 local saved={}
 for _,name in ipairs({'ScalarParameters','VectorParameters','OverrideVectorParameters'}) do
  local map=hair[name]
  if type(map.Add)~='function' or type(map.Remove)~='function' then error('Hair parameter map API unavailable') end
  local values={};local count=0
  for key,value in pairs(map) do
   count=count+1;if count>512 then error('Unsupported hair material layout') end
   local label=tostring(key)
   if name=='ScalarParameters' then
    if type(value)~='number' or value~=value or math.abs(value)==math.huge then error('Invalid hair scalar') end
    values[label]=value
   else
    local color={R=value.R,G=value.G,B=value.B,A=value.A}
    for _,channel in pairs(color) do if type(channel)~='number' or channel~=channel or math.abs(channel)==math.huge then error('Invalid hair color') end end
    values[label]=color
   end
  end
  saved[name]=values
 end
 return saved
end
restore_hair_maps=function(hair,saved)
 for _,name in ipairs({'ScalarParameters','VectorParameters','OverrideVectorParameters'}) do
  local map=hair[name];local remove={}
  for key,_ in pairs(map) do if saved[name][tostring(key)]==nil then remove[#remove+1]=tostring(key) end end
  for _,key in ipairs(remove) do map:Remove(key) end
  for key,value in pairs(saved[name]) do
   if name=='ScalarParameters' then map:Add(key,value)
   else map:Add(key,UE.FLinearColor(value.R,value.G,value.B,value.A)) end
  end
 end
end
local function export_parameter_map(comp)
 local asset=comp:GetOuter().CachedFaceDataAsset
 if not asset or not asset:IsValid() then error('Face data asset unavailable; open Face / Focus Mode') end
 local setting=comp.AppearanceSetting
 if setting.Gender~=2 and setting.Gender~=3 then error('Unsupported gender definition') end
 local male=setting.Gender==3
 local source=male and asset.MaleFaceData or asset.FemaleFaceData
 local data=source:Find(setting.BodyAgeType)
 local groups=data.CustomizeGroups
 if groups:Length()~=comp.AppearanceSetting.Head.FaceShapeParameters:Length() then error('Face parameter map layout mismatch') end
 local rows={'index,name,axis,type'}
 for i=1,groups:Length() do
  local group=groups:Get(i)
  rows[#rows+1]=string.format('%d,%s,%s,%s',i-1,tostring(group.GroupName),tostring(group.GizmoAxis),tostring(group.GizmoType))
 end
 cfg(male and 'parameter_map_male' or 'parameter_map_female',table.concat(rows,';'))
 cfg('parameter_map_context',tostring(comp)..'|'..tostring(setting.Gender)..'|'..tostring(setting.BodyAgeType)..'|'..tostring(setting.Head.BaseHeadId))
end
-- ---------------------------------------------------------------------------
-- Local addition: look editing (skin, freckles/moles, makeup, eye colour, hair
-- colour, eyebrows). Same safety model as the hair bridge: snapshot on begin,
-- restore on cancel/timeout/error, keep a backup on commit for Undo.
-- Ops arrive in cfg 'look_ops' as '~'-separated records, fields separated by '|'.
-- ---------------------------------------------------------------------------
local LOOK={session={},backup={}}
local function lc(t) return UE.FLinearColor(t[1],t[2],t[3],t[4] or 1) end
local function keyof(k) return tonumber(k) or k end
local function grab(map,kind)
 local t={}
 for k,v in pairs(map) do t[tostring(k)]=(kind=='v') and {v.R,v.G,v.B,v.A} or v end
 return t
end
local function put(map,t,kind)
 local rm={}
 for k in pairs(map) do if t[tostring(k)]==nil then rm[#rm+1]=k end end
 for _,k in ipairs(rm) do map:Remove(k) end
 for k,v in pairs(t) do map:Add(keyof(k),(kind=='v') and lc(v) or v) end
end
-- Map values come back from Find() as copies, so entries are always rebuilt in full
-- from a plain Lua table and written back with Add(), which replaces the entry.
local function build_feature(t)
 local s=INZOI.FB1SkinFeatureDescription();s.FeatureId=t.id
 put(s.ScalarParameters,t.S or {},'s');put(s.VectorParameters,t.V or {},'v');return s
end
local function build_makeup(t)
 local m=INZOI.FB1MakeupDescription();m.MakeupId=t.id
 for ck,cd in pairs(t.ch or {}) do
  local c=INZOI.FB1MakeupChannelDesciption()
  put(c.ColorValues,cd.C or {},'v');put(c.ScalarValues,cd.S or {},'s')
  m.MaskData:Add(tonumber(ck),c)
 end
 return m
end
-- Face hair slots are EB1FaceHairType values (Eyebrow, Eyelash, Mustache, Beard);
-- names are resolved through the game's enum, numbers pass through.
local FH_FALLBACK={Eyebrow=0,Eyelash=1,Mustache=2,Beard=3}
local function fh_slot(name)
 local n=tonumber(name);if n then return n end
 local ok2,v=pcall(function() return INZOI.EB1FaceHairType[name] end)
 if ok2 and type(v)=='number' then return v end
 return FH_FALLBACK[name] or error('Unknown face hair slot '..tostring(name))
end
local function build_facehair(t,slot)
 local h=INZOI.FB1FaceHairDescription();h.FaceHairId=t.id;h.FaceHairType=fh_slot(slot)
 put(h.ScalarParameters,t.S or {},'s');put(h.VectorParameters,t.V or {},'v');return h
end
local function read_makeup(head,part)
 local m=head.Makeup:Find(part);if not m then return nil end
 local ch={} for ck,cd in pairs(m.MaskData) do ch[tostring(ck)]={C=grab(cd.ColorValues,'v'),S=grab(cd.ScalarValues,'s')} end
 return {id=tostring(m.MakeupId),ch=ch}
end
local function read_feature(head,key)
 local f=head.SkinFeatures:Find(key);if not f then return nil end
 return {id=tostring(f.FeatureId),S=grab(f.ScalarParameters,'s'),V=grab(f.VectorParameters,'v')}
end
local function read_facehair(head,slot)
 local h=head.FaceHairs:Find(fh_slot(slot));if not h then return nil end
 return {id=tostring(h.FaceHairId),S=grab(h.ScalarParameters,'s'),V=grab(h.VectorParameters,'v')}
end
local function look_snapshot(head)
 local s={};local sk=head.Skin
 s.skin={ColorId=tostring(sk.ColorId),Mode=sk.ColorApplyMode,ByColorId=sk.bIsSkinToneSetWithColorId,Tone={sk.Tone.R,sk.Tone.G,sk.Tone.B,sk.Tone.A}}
 s.features={}
 for k,f in pairs(head.SkinFeatures) do s.features[tostring(k)]={id=tostring(f.FeatureId),S=grab(f.ScalarParameters,'s'),V=grab(f.VectorParameters,'v')} end
 s.makeup={}
 for k,m in pairs(head.Makeup) do
  local ch={}
  for ck,cd in pairs(m.MaskData) do ch[tostring(ck)]={C=grab(cd.ColorValues,'v'),S=grab(cd.ScalarValues,'s')} end
  s.makeup[tostring(k)]={id=tostring(m.MakeupId),ch=ch}
 end
 s.facehairs={}
 for k,h in pairs(head.FaceHairs) do s.facehairs[tostring(k)]={id=tostring(h.FaceHairId),S=grab(h.ScalarParameters,'s'),V=grab(h.VectorParameters,'v')} end
 s.hair={S=grab(head.Hair.ScalarParameters,'s'),V=grab(head.Hair.VectorParameters,'v'),O=grab(head.Hair.OverrideVectorParameters,'v')}
 s.face={head=tostring(head.BaseHeadId),params=values(head.FaceShapeParameters),slim=head.FaceSkinnyRatio}
 s.iris={OddEye=head.bOddEyeEnabled}
 for _,n in ipairs({'Iris','IrisOddEye'}) do local i=head[n];s.iris[n]={id=tostring(i.PresetId),S=grab(i.ScalarParameters,'s'),V=grab(i.VectorParameters,'v')} end
 return s
end
local function restore_makeup_part(head,part,snap)
 if not snap then head.Makeup:Remove(part);return end
 head.Makeup:Add(part,build_makeup(snap))
end
local LOOK_RESTORE={
 skin=function(head,s)
  local sk=head.Skin
  sk.ColorId=s.skin.ColorId;sk.ColorApplyMode=s.skin.Mode;sk.bIsSkinToneSetWithColorId=s.skin.ByColorId;sk.Tone=lc(s.skin.Tone)
  local rm={}
  for k in pairs(head.SkinFeatures) do if not s.features[tostring(k)] then rm[#rm+1]=k end end
  for _,k in ipairs(rm) do head.SkinFeatures:Remove(k) end
  for k,f in pairs(s.features) do head.SkinFeatures:Add(k,build_feature(f)) end
 end,
 makeup=function(head,s)
  for _,part in ipairs({'Lip','BlusherNoseFreckle','Eyeline','Eyeshadow','Highlight'}) do restore_makeup_part(head,part,s.makeup[part]) end
 end,
 eyes=function(head,s)
  head.bOddEyeEnabled=s.iris.OddEye
  for _,n in ipairs({'Iris','IrisOddEye'}) do
   local i=head[n];i.PresetId=s.iris[n].id;put(i.ScalarParameters,s.iris[n].S,'s');put(i.VectorParameters,s.iris[n].V,'v')
  end
 end,
 haircolor=function(head,s)
  put(head.Hair.ScalarParameters,s.hair.S,'s');put(head.Hair.VectorParameters,s.hair.V,'v');put(head.Hair.OverrideVectorParameters,s.hair.O,'v')
  -- Only colours: keep the current eyebrow shape, put back the original colours.
  local eb=read_makeup(head,'Eyebrow')
  if eb and s.makeup.Eyebrow then
   for ck,cd in pairs(s.makeup.Eyebrow.ch) do if eb.ch[ck] then eb.ch[ck].C=cd.C;eb.ch[ck].S=cd.S end end
   head.Makeup:Add('Eyebrow',build_makeup(eb))
  end
  for k,h in pairs(s.facehairs) do local cur=read_facehair(head,k);if cur then cur.V=h.V;cur.S=h.S;head.FaceHairs:Add(tonumber(k),build_facehair(cur,k)) end end
 end,
 brows=function(head,s)
  restore_makeup_part(head,'Eyebrow',s.makeup.Eyebrow)
  local h=s.facehairs['0']
  if h then head.FaceHairs:Add(0,build_facehair(h,0)) end
 end,
 -- Local addition: face preset (head type, face sliders, fullness).
 preset=function(head,s)
  head.BaseHeadId=s.face.head
  local a=head.FaceShapeParameters
  for i=1,math.min(#s.face.params,a:Length()) do a:Set(i,s.face.params[i]) end
  head.FaceSkinnyRatio=s.face.slim
 end,
 -- Local addition: beard and mustache (shape; colours belong to haircolor).
 facialhair=function(head,s)
  for _,name in ipairs({'Mustache','Beard'}) do
   local slot=fh_slot(name);local h=s.facehairs[tostring(slot)]
   if h then head.FaceHairs:Add(slot,build_facehair(h,slot)) else head.FaceHairs:Remove(slot) end
  end
 end,
}
local function nums(text)
 local t={} for n in tostring(text):gmatch('[^,]+') do local v=tonumber(n);if not v or v~=v or math.abs(v)>64 then error('Invalid look value') end t[#t+1]=v end
 return t
end
local function pairs_of(text)
 local t={} for kv in tostring(text):gmatch('[^&]+') do local k,v=kv:match('^(.-)=(.*)$');if k then t[k]=v end end
 return t
end
-- Op records: kind|a|b|c (see photo_service look ops builder).
local LOOK_OPS={
 skin=function(head,f) local sk=head.Skin;sk.ColorId=f[2];sk.ColorApplyMode=0;sk.bIsSkinToneSetWithColorId=true;sk.Tone=lc(nums(f[3])) end,
 -- feature|Key|Id or none|VectorParams
 feature=function(head,f)
  if f[3]=='none' then head.SkinFeatures:Remove(f[2]);return end
  local t=read_feature(head,f[2]) or {S={},V={}};t.id=f[3]
  for k,v in pairs(pairs_of(f[4] or '')) do t.V[k]=nums(v) end
  head.SkinFeatures:Add(f[2],build_feature(t))
 end,
 -- makeup|Part|Id or none   (a new Id starts with no channels; add them with mkc)
 makeup=function(head,f)
  if f[3]=='none' then head.Makeup:Remove(f[2]);return end
  local t=read_makeup(head,f[2])
  if not t or t.id~=f[3] then t={id=f[3],ch={}} end
  head.Makeup:Add(f[2],build_makeup(t))
 end,
 -- mkc|Part|Channel|ColorParams|ScalarParams
 mkc=function(head,f)
  local t=read_makeup(head,f[2]);if not t then error('Makeup part missing: '..f[2]) end
  local ch=t.ch[f[3]] or {C={},S={}};t.ch[f[3]]=ch
  for k,v in pairs(pairs_of(f[4] or '')) do ch.C[k]=nums(v) end
  for k,v in pairs(pairs_of(f[5] or '')) do ch.S[k]=nums(v)[1] end
  head.Makeup:Add(f[2],build_makeup(t))
 end,
 hairv=function(head,f) for k,v in pairs(pairs_of(f[2])) do head.Hair.VectorParameters:Add(k,lc(nums(v))) end end,
 -- hairs|Scalar=value&... (local addition: second-colour position, blends)
 hairs=function(head,f) for k,v in pairs(pairs_of(f[2])) do head.Hair.ScalarParameters:Add(k,nums(v)[1]) end end,
 -- preset|BaseHeadId|comma-separated face values|fullness
 preset=function(head,f)
  local v=nums(f[3]);local a=head.FaceShapeParameters
  if #v~=a:Length() then error('Preset face layout mismatch') end
  for i=1,#v do if math.abs(v[i])>1.000001 then error('Invalid preset face value') end end
  head.BaseHeadId=f[2]
  for i=1,#v do a:Set(i,v[i]) end
  local slim=tonumber(f[4]);if slim and slim>=0 and slim<=1 then head.FaceSkinnyRatio=slim end
 end,
 -- facehair|Slot(number or name)|Id ('None' = no beard / mustache, as the game's presets do)
 facehair=function(head,f)
  local slot=fh_slot(f[2])
  local t=read_facehair(head,slot) or {S={},V={}}
  t.id=f[3];head.FaceHairs:Add(slot,build_facehair(t,slot))
 end,
 -- facehairv|Slot|VectorParams (only for a slot that holds something)
 facehairv=function(head,f)
  local slot=fh_slot(f[2])
  local t=read_facehair(head,slot);if not t or t.id=='None' then return end
   for k,v in pairs(pairs_of(f[3])) do t.V[k]=nums(v) end
  for k,v in pairs(pairs_of(f[4] or '')) do t.S[k]=nums(v)[1] end -- local addition: optional scalars (strength)
  head.FaceHairs:Add(slot,build_facehair(t,slot))
 end,
 iris=function(head,f) local i=head[f[2]];for k,v in pairs(pairs_of(f[3])) do i.VectorParameters:Add(k,lc(nums(v))) end end,
}
local function look_handle(request,comp,path)
 local head=comp.AppearanceSetting.Head
 local verb,feat=request:match('^pf_look_(%a+)_(%a+)')
 if not verb then error('Bad look request') end
 if not LOOK_RESTORE[feat] then error('Unknown look feature '..tostring(feat)) end
 local session=LOOK.session[feat]
 if verb=='begin' then
  if session then error('Look edit already active') end
  LOOK.session[feat]={snap=look_snapshot(head),path=path,deadline=elapsed+90}
 elseif verb=='apply' then
  if not session or session.path~=path then error('Look edit not active') end
  session.deadline=elapsed+90
  for record in (load('look_ops') or ''):gmatch('[^~]+') do
   local f={} for field in (record..'|'):gmatch('(.-)|') do f[#f+1]=field end
   local op=LOOK_OPS[f[1]];if not op then error('Unknown look op '..tostring(f[1])) end
   op(head,f)
  end
  INZOI.UB1AppearanceComponent.RefreshAll(comp);keep_hair_hidden(comp)
 elseif verb=='cancel' then
  if session then LOOK_RESTORE[feat](head,session.snap);INZOI.UB1AppearanceComponent.RefreshAll(comp);LOOK.session[feat]=nil end
 elseif verb=='commit' then
  if not session or session.path~=path then error('Look edit not active') end
  LOOK.backup[feat]={snap=session.snap,path=path};LOOK.session[feat]=nil
 elseif verb=='undo' then
  if session then error('Look edit still running') end
  local b=LOOK.backup[feat]
  if not b or b.path~=path then error('Nothing to undo for this character') end
  LOOK_RESTORE[feat](head,b.snap);INZOI.UB1AppearanceComponent.RefreshAll(comp);LOOK.backup[feat]=nil
 elseif verb=='has' then
  cfg('look_has_'..feat,LOOK.backup[feat] and '1' or '0')
 else error('Unknown look verb '..verb) end
end
local function look_timeouts(comp_getter)
 for feat,session in pairs(LOOK.session) do
  if elapsed>=session.deadline then
   local ok2,err2=pcall(function() local comp=comp_getter();LOOK_RESTORE[feat](comp.AppearanceSetting.Head,session.snap);INZOI.UB1AppearanceComponent.RefreshAll(comp) end)
   LOOK.session[feat]=nil
   cfg('last_result',ok2 and ('PhotoFace: '..feat..' timeout; original restored') or ('PhotoFace '..feat..' restore error: '..tostring(err2)))
  end
 end
end
local function handle()
 local request=load('studio_request')
 if not request or request==last_request then return end
 last_request=request
 if request:match('^pf_') then
  cfg('fit_error','')
  if request:match('^pf_ping') then cfg('fit_ack',request);return end
  local ok,err=pcall(function()
   local comp,path=component()
   local array=comp.AppearanceSetting.Head.FaceShapeParameters
   if request:match('^pf_map') then
    export_parameter_map(comp)
   elseif request:match('^pf_hair_begin') then
    if fit or pending or hairfit then error('Another edit is active') end
    local hair=comp.AppearanceSetting.Head.Hair
    hairfit={component=comp,path=path,head=comp.AppearanceSetting.Head.BaseHeadId,base=hair.BaseHairId,mesh=hair.MeshId,maps=copy_hair_maps(hair),material_signature=hair_material_signature(hair),deadline=elapsed+20}
   elseif request:match('^pf_hair_try') then
    if not hairfit or hairfit.path~=path or hairfit.head~=comp.AppearanceSetting.Head.BaseHeadId then error('Hair fitting session not active') end
    local base=load('hair_candidate_base') or '';local mesh=load('hair_candidate_mesh') or ''
    local allowed=';'..(load('hair_candidate_allowlist') or '')..';'
    if not allowed:find(';'..base..'|'..mesh..';',1,true) then error('Hair candidate is not in the compatible catalogue') end
    comp.AppearanceSetting.Head.Hair.BaseHairId=base;comp.AppearanceSetting.Head.Hair.MeshId=mesh
    hairfit.expected_base=base;hairfit.expected_mesh=mesh
    hairfit.deadline=elapsed+20
    local hair=comp.AppearanceSetting.Head.Hair
    restore_hair_maps(hair,hairfit.maps)
    INZOI.UB1AppearanceComponent.RefreshAll(comp)
    restore_hair_maps(hair,hairfit.maps)
    if hair_material_signature(hair)~=hairfit.material_signature then error('Hair material preservation failed') end
   elseif request:match('^pf_hair_end') then
    restore_hair_fit()
   elseif request:match('^pf_hair_commit') then
    if not hairfit or hairfit.path~=path or hairfit.head~=comp.AppearanceSetting.Head.BaseHeadId then error('Hair fitting session not active') end
    local hair=comp.AppearanceSetting.Head.Hair
    if not hairfit.expected_base or tostring(hair.BaseHairId)~=hairfit.expected_base or tostring(hair.MeshId)~=hairfit.expected_mesh then error('Hair changed before commit') end
    local current_maps=copy_hair_maps(hair)
    for name,entries in pairs(hairfit.maps) do
     for key,value in pairs(entries) do
      local current=current_maps[name][key]
      if type(value)=='table' then
       if not current or current.R~=value.R or current.G~=value.G or current.B~=value.B or current.A~=value.A then error('Original hair color changed before commit') end
      elseif current~=value then error('Original hair scalar changed before commit') end
     end
    end
    hairfit.expected_material=hair_material_signature(hair)
    hair_backup=hairfit;hairfit=nil
   elseif request:match('^pf_hair_undo') then
    if hairfit or fit or pending then error('Another edit is active') end
    if not hair_backup or hair_backup.path~=path or hair_backup.head~=comp.AppearanceSetting.Head.BaseHeadId then error('No matching hair edit to undo') end
    local hair=comp.AppearanceSetting.Head.Hair
    if tostring(hair.BaseHairId)~=hair_backup.expected_base or tostring(hair.MeshId)~=hair_backup.expected_mesh then error('Hair changed after PhotoFace; undo refused') end
    if hair_material_signature(hair)~=hair_backup.expected_material then error('Hair colors changed after PhotoFace; undo refused') end
    hairfit=hair_backup;restore_hair_fit();hair_backup=nil
   elseif request:match('^pf_look_dump') then
    -- Local addition: read-only dump of skin / features / iris / makeup / face hair / hair colour.
    local function c4(c) return string.format('%.4f,%.4f,%.4f,%.4f',c.R,c.G,c.B,c.A) end
    local function ms(map,kind)
     local rows={}
     for k,v in pairs(map) do rows[#rows+1]=tostring(k)..'='..(kind=='v' and c4(v) or string.format('%.4f',v)) end
     table.sort(rows);return table.concat(rows,'&')
    end
    local head=comp.AppearanceSetting.Head;local out={}
    local function section(name,fn)
     local ok2,e=pcall(fn);if not ok2 then out[#out+1]=name..'.ERROR='..tostring(e) end
    end
    section('skin',function()
     local s=head.Skin
     out[#out+1]='skin.SkinId='..tostring(s.SkinId);out[#out+1]='skin.ColorId='..tostring(s.ColorId)
     out[#out+1]='skin.Mode='..tostring(s.ColorApplyMode);out[#out+1]='skin.ByColorId='..tostring(s.bIsSkinToneSetWithColorId)
     out[#out+1]='skin.Tone='..c4(s.Tone);out[#out+1]='skin.S='..ms(s.ScalarParameters,'s')
    end)
    section('override',function() local t={} for k in pairs(head.OverrideSkinTone) do t[#t+1]=tostring(k) end out[#out+1]='skin.OverrideTone='..table.concat(t,'&') end)
    section('feature',function()
     for k,f in pairs(head.SkinFeatures) do out[#out+1]='feature.'..tostring(k)..'='..tostring(f.FeatureId)..' S['..ms(f.ScalarParameters,'s')..'] V['..ms(f.VectorParameters,'v')..']' end
    end)
    section('iris',function()
     out[#out+1]='iris.OddEye='..tostring(head.bOddEyeEnabled)
     for _,n in ipairs({'Iris','IrisOddEye'}) do local i=head[n];out[#out+1]='iris.'..n..'='..tostring(i.PresetId)..' S['..ms(i.ScalarParameters,'s')..'] V['..ms(i.VectorParameters,'v')..']' end
    end)
    section('makeup',function()
     for k,m in pairs(head.Makeup) do
      local ch={}
      for ck,cd in pairs(m.MaskData) do ch[#ch+1]=tostring(ck)..':C['..ms(cd.ColorValues,'v')..']S['..ms(cd.ScalarValues,'s')..']' end
      out[#out+1]='makeup.'..tostring(k)..'='..tostring(m.MakeupId)..' '..table.concat(ch,' ')
     end
    end)
    section('facehair',function()
     for k,h in pairs(head.FaceHairs) do out[#out+1]='facehair.'..tostring(k)..'='..tostring(h.FaceHairId)..' type='..tostring(h.FaceHairType)..' S['..ms(h.ScalarParameters,'s')..'] V['..ms(h.VectorParameters,'v')..']' end
    end)
    section('hair',function()
     local h=head.Hair
     out[#out+1]='hair.Id='..tostring(h.BaseHairId)..'/'..tostring(h.MeshId)
     out[#out+1]='hair.S='..ms(h.ScalarParameters,'s');out[#out+1]='hair.V='..ms(h.VectorParameters,'v');out[#out+1]='hair.O='..ms(h.OverrideVectorParameters,'v')
    end)
    cfg('look_state',table.concat(out,'|'))
   elseif request:match('^pf_look_') then
    look_handle(request,comp,path)
   elseif request:match('^pf_snapshot') then
    cfg('hair_api_version','1');cfg('bridge_elapsed_seconds',elapsed)
    cfg('bridge_tick_info',tick_info)
    local map_key=tostring(comp)..'|'..tostring(comp.AppearanceSetting.Gender)..'|'..tostring(comp.AppearanceSetting.BodyAgeType)..'|'..tostring(comp.AppearanceSetting.Head.BaseHeadId)
    if load('parameter_map_context')~=map_key then export_parameter_map(comp) end
    cfg('face_vector',csv(values(array)))
    cfg('face_context',tostring(comp.AppearanceSetting.Gender)..':'..tostring(comp.AppearanceSetting.BodyAgeType))
    cfg('face_base_head',comp.AppearanceSetting.Head.BaseHeadId)
    cfg('face_skin_id',comp.AppearanceSetting.Head.Skin.SkinId)
    cfg('face_skinny_ratio',comp.AppearanceSetting.Head.FaceSkinnyRatio)
    cfg('face_actor_path',path)
    local hair=comp.AppearanceSetting.Head.Hair
    cfg('hair_base_id',hair.BaseHairId);cfg('hair_mesh_id',hair.MeshId)
    cfg('hair_material_signature',hair_material_signature(hair))
    local loaded=comp.LoadedHairMesh
    cfg('hair_loaded_asset',loaded and loaded:IsValid() and loaded:GetFullName() or '')
   elseif request:match('^pf_begin') then
    if pending or fit or hairfit then error('Another edit is active') end
    fit={component=comp,path=path,base_head=comp.AppearanceSetting.Head.BaseHeadId,original=values(array),original_slim=comp.AppearanceSetting.Head.FaceSkinnyRatio,deadline=elapsed+30}
    cfg('face_vector',csv(fit.original))
   elseif request:match('^pf_vector') then
    if not fit or fit.path~=path then error('Face fitting session not active') end
    if comp.AppearanceSetting.Head.BaseHeadId~=fit.base_head then error('Base face changed during fitting') end
    local text=load('fit_vector') or ''
    local v={}
    for token in text:gmatch('[^,]+') do
     local n=tonumber(token)
     if not n or n~=n or math.abs(n)>1.000001 then error('Invalid face value') end
     v[#v+1]=n
    end
    if #v~=array:Length() then error('Invalid face parameter count') end
    fit.deadline=elapsed+30
    set_all(comp,v)
    fit.expected=v
   elseif request:match('^pf_skinny') then
    if not fit or fit.path~=path or comp.AppearanceSetting.Head.BaseHeadId~=fit.base_head then error('Face fitting session not active') end
    local n=tonumber(load('fit_skinny') or '')
    if not n or n~=n or n<0 or n>1 then error('Invalid face slim ratio') end
    comp.AppearanceSetting.Head.FaceSkinnyRatio=n
    INZOI.UB1AppearanceComponent.RefreshAll(comp)
    if math.abs(comp.AppearanceSetting.Head.FaceSkinnyRatio-n)>0.000002 then error('Face slim ratio write failed') end
    fit.expected_slim=n;fit.deadline=elapsed+30
   elseif request:match('^pf_commit') then
    if not fit or fit.path~=path then error('Face fitting session not active') end
    if comp.AppearanceSetting.Head.BaseHeadId~=fit.base_head then error('Base face changed before commit') end
    if not fit.expected then error('No fitted vector to commit') end
    for i=1,#fit.expected do
     if math.abs(array:Get(i)-fit.expected[i])>0.000002 then error('Face changed before commit') end
    end
    if math.abs(comp.AppearanceSetting.Head.FaceSkinnyRatio-(fit.expected_slim or fit.original_slim))>0.000002 then error('Face slim ratio changed before commit') end
    photo_backup={component=fit.component,path=fit.path,base_head=fit.base_head,original=fit.original,original_slim=fit.original_slim}
    fit=nil
    cfg('last_result','PhotoFace: photo proportions applied. Undo is available.')
   elseif request:match('^pf_rollback') then
    rollback_fit()
    cfg('last_result','PhotoFace: original face restored')
   elseif request:match('^pf_undo') then
    rollback_fit()
    if not photo_backup or photo_backup.path~=path then error('No photo edit to undo for this character') end
    if photo_backup.base_head~=comp.AppearanceSetting.Head.BaseHeadId then error('Base face changed; undo belongs to the previous head') end
    if photo_backup.original_slim~=nil then comp.AppearanceSetting.Head.FaceSkinnyRatio=photo_backup.original_slim end
    set_all(comp,photo_backup.original);photo_backup=nil
    cfg('last_result','PhotoFace: original face restored')
   else error('Unknown PhotoFace request') end
  end)
  if not ok then
   local hair_ok,hair_error=pcall(restore_hair_fit)
   local face_ok,face_error=pcall(rollback_fit)
   cfg('fit_error',tostring(err)..(hair_ok and '' or '; HAIR RESTORE ERROR: '..tostring(hair_error))..(face_ok and '' or '; FACE RESTORE ERROR: '..tostring(face_error)))
  end
  cfg('fit_ack',request)
  return
 end
 if request:match('^restore') then restore();return end
 if pending and not request:match('^read') then error('Restore previous edit first') end
 local comp,path=component()
 local array=comp.AppearanceSetting.Head.FaceShapeParameters
 if array:Length()<54 then error('Unsupported face parameter layout') end
 if request:match('^map') then
  local asset=comp:GetOuter().CachedFaceDataAsset
  if not asset or not asset:IsValid() then error('Face data asset unavailable') end
  local setting=comp.AppearanceSetting
  if setting.Gender~=2 and setting.Gender~=3 then error('Unsupported gender definition') end
  local male=request:match('^mapmale') or (not request:match('^mapfemale') and setting.Gender==3)
  local source=male and asset.MaleFaceData or asset.FemaleFaceData
  local data=source:Find(setting.BodyAgeType)
  local groups=data.CustomizeGroups
  local rows={'index,name,axis,type'}
  for i=1,groups:Length() do
   local group=groups:Get(i)
   rows[#rows+1]=string.format('%d,%s,%s,%s',i-1,tostring(group.GroupName),tostring(group.GizmoAxis),tostring(group.GizmoType))
  end
  cfg(male and 'parameter_map_male' or 'parameter_map_female',table.concat(rows,';'))
  cfg('last_result','Exported '..groups:Length()..' face parameter definitions')
 elseif request:match('^read') then
  cfg('last_result','Editor head: '..array:Length()..' parameters; param 53 = '..string.format('%.7f',array:Get(54)))
 elseif request:match('^test') or request:match('^hold') then
  local snapshot={}
  for i=1,array:Length() do snapshot[i]=array:Get(i) end
  local seconds=request:match('^hold') and 300 or 3
  pending={component=comp,original=array:Get(54),snapshot=snapshot,deadline=elapsed+seconds}
  array:Set(54,0.8)
  INZOI.UB1AppearanceComponent.RefreshAll(comp)
  if math.abs(array:Get(54)-0.8)>0.000001 then error('Editor parameter write was not confirmed') end
  cfg('last_result','Editor param 53 = 0.8; automatic restore in '..seconds..' seconds')
 end
end
function M.on_begin()
 -- Old on-disk requests are never replayed after remount/startup.
 last_request=load('studio_request')
 cfg('bridge_status','BlueLua editor bridge ready')
end
function M.on_tick(dt,second,third)
 local delta=tonumber(third) or tonumber(second) or tonumber(dt) or 0
 tick_info=type(dt)..","..type(second)..","..type(third).."; delta="..tostring(delta)
 if delta>0 and delta==delta and delta<math.huge then elapsed=elapsed+delta end
 if hairfit and elapsed>=hairfit.deadline then
  local ok,err=pcall(restore_hair_fit)
  cfg('last_result',ok and 'PhotoFace: hair timeout; original hairstyle restored' or 'PhotoFace hair rollback error: '..tostring(err))
 end
 if fit and elapsed>=fit.deadline then
  local ok,err=pcall(rollback_fit)
  cfg('last_result',ok and 'PhotoFace: fitting timeout; original face restored' or 'PhotoFace rollback error: '..tostring(err))
 end
 if next(LOOK.session) then pcall(look_timeouts,component) end
 if pending and elapsed>=pending.deadline then
  local ok,err=pcall(restore)
  if not ok then cfg('last_result','RESTORE ERROR: '..tostring(err)) end
 end
 frames=(frames or 0)+1
 if frames%3~=0 then return end
 local ok,err=pcall(handle)
 if not ok then
  local restored,restore_error=pcall(restore)
  cfg('last_result','ERROR: '..tostring(err)..(restored and '' or '; RESTORE ERROR: '..tostring(restore_error)))
 end
end
function M.on_end()
 pcall(restore_hair_fit)
 for feat,session in pairs(LOOK.session) do pcall(function() local comp=component();LOOK_RESTORE[feat](comp.AppearanceSetting.Head,session.snap);INZOI.UB1AppearanceComponent.RefreshAll(comp) end) end
 if fit then pcall(rollback_fit) end
 if pending and pending.component:IsValid() then pcall(restore) end
end
return M
