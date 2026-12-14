-- Temporary render-only hair isolation for face measurement; never changes a hair ID.
-- Local change (photosensitivity): the hair must stay hidden steadily for a whole run,
-- including Find best preset, where every base-head swap rebuilds the head and turns the
-- hair back on. So the hair is also flagged hidden-in-game (the rebuild does not reset that
-- flag), it is re-hidden right after every appearance refresh, and a passing error no
-- longer shows the hair: it comes back only when the helper's lease ends.
local source=debug.getinfo(1,'S').source:gsub('^@',''):gsub('\\','/')
local bridge=assert(source:match('^(.*)/Scripts/[^/]+$'))..'/bridge/'
local held={}
local written={}
local active=false
local function read(key)
 local f=io.open(bridge..key..'.cfg','r');if not f then return '' end
 local value=f:read('*a');f:close();return value
end
local function write(key,value)
 local text=tostring(value);if written[key]==text then return end
 local f=assert(io.open(bridge..key..'.cfg','w'));f:write(text);f:close();written[key]=text
end
local function release()
 local remaining={};local count=0
 for key,state in pairs(held) do
  if state.mesh:IsValid() then
   local ok=pcall(function()
    state.mesh:SetHiddenInGame(state.hidden,false)
    state.mesh:SetVisibility(state.visible,false)
   end)
   if ok then count=count+1 else remaining[key]=state end
  end
 end
 held=remaining
 return count,next(remaining)==nil
end
local function hide_all()
 local candidates={}
 for _,actor in ipairs(FindAllOf('B1AppearanceCharacter') or {}) do
  if actor:IsValid() and actor.AppearanceComponent and actor.AppearanceComponent:IsValid() then candidates[#candidates+1]=actor end
 end
 assert(#candidates==1,'Expected one editor character for hair measurement')
 local owner=candidates[1]:GetFullName();local count=0
 for _,mesh in ipairs(FindAllOf('SkeletalMeshComponent') or {}) do
  if mesh:IsValid() and mesh:GetOuter():GetFullName()==owner and mesh:GetFName():ToString()=='Hair' then
   local key=mesh:GetFullName()
   -- hair is visible when nobody is hiding it: never record a state PhotoFace itself set
   if not held[key] then held[key]={mesh=mesh,visible=true,hidden=false} end
   mesh:SetHiddenInGame(true,false);mesh:SetVisibility(false,false);count=count+1
  end
 end
 assert(count>0,'No separate editor hair renderer; cannot isolate hair')
 return count
end
-- Re-hide in the same frame as any appearance refresh (base-head swap, preset, hair change).
-- The class path is read from the live editor character (walking up to the class that
-- declares RefreshAll), the first time hair is hidden.
local hook_state='pending'
local function hook_refresh()
 if hook_state~='pending' then return end
 hook_state='none'
 local tried={}
 for _,actor in ipairs(FindAllOf('B1AppearanceCharacter') or {}) do
  local comp=actor:IsValid() and actor.AppearanceComponent
  local class=comp and comp:IsValid() and comp:GetClass()
  while class and class:IsValid() do
   local path=class:GetFullName():match('^[^ ]+ (.+)$')
   if path then
    local fn=path..':RefreshAll';tried[#tried+1]=fn
    if pcall(RegisterHook,fn,function() end,function() if active then pcall(hide_all) end end) then
     hook_state=fn;break
    end
   end
   local ok,super=pcall(function() return class:GetSuperStruct() end)
   class=ok and super or nil
  end
  break
 end
 print('[PhotoFace hair] refresh hook: '..hook_state..' (tried '..table.concat(tried,', ')..')\n')
end
-- A rebuilt head can get a brand-new hair renderer: hide it as soon as it is created.
local new_hook=pcall(NotifyOnNewObject,'/Script/Engine.SkeletalMeshComponent',function(mesh)
 if not active then return end
 pcall(function()
  if mesh:GetFName():ToString()=='Hair' then
   held[mesh:GetFullName()]=held[mesh:GetFullName()] or {mesh=mesh,visible=true,hidden=false}
   mesh:SetHiddenInGame(true,false);mesh:SetVisibility(false,false)
  end
 end)
end)
print('[PhotoFace hair] new-renderer hook: '..tostring(new_hook)..'\n')
-- While hidden, re-assert the known hair renderers every frame (cheap: no object search).
LoopInGameThreadWithDelay(16,function()
 if not active then return end
 for _,state in pairs(held) do
  if state.mesh:IsValid() then pcall(function()
   if not state.mesh.bHiddenInGame or state.mesh.bVisible then state.mesh:SetHiddenInGame(true,false);state.mesh:SetVisibility(false,false) end
  end) end
 end
end)
LoopInGameThreadWithDelay(100,function()
 local lease=read('hair_visibility_lease');local deadline=tonumber(lease) or 0
 local now=os.time()
 if deadline<=now or deadline>now+10 then
  active=false
  local count,ok=release()
  write('hair_visibility_ack',lease)
  write('hair_visibility_state',ok and 'restored' or 'restore_retry')
  return
 end
 active=true
 pcall(hook_refresh)
 local ok,result=pcall(hide_all)
 -- A rebuild can briefly leave no hair renderer; keep what is hidden hidden and retry.
 write('hair_visibility_state',ok and ('isolated:'..result) or ('error:'..tostring(result)))
 write('hair_visibility_ack',lease)
end)
