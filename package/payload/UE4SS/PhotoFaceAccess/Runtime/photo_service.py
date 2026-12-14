"""Local PhotoFace worker: file chooser, on-device landmarks, calibrated fitting."""
from pathlib import Path
import json,os,re,sys,time,traceback,hashlib,subprocess,threading,contextlib
sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.insert(0,str(Path(__file__).resolve().parent/'face-deps'))
import numpy as np
from scipy.optimize import lsq_linear
from PIL import Image,ImageOps
from native_measurements import Analyzer,feature_weights,mp
from game_mcp import rpc
from localization import active as active_locale,event as status_event,render as localized_status
from native_seeds import candidates as native_candidates
from shape_quality import detail_weights
from calibration_cache import SCHEMA, fingerprint, load_columns, probe_matches, load_anchor, load_result, save_result

MOD=Path(os.environ.get('PHOTOFACE_MOD_ROOT',str(Path.home()/'Documents'/'inZOI'/'Mods'/'InGame'/'PhotoFace_9CYVRD')))
if (Path(__file__).parent/'runtime-config.json').exists():
 MOD=Path(json.loads((Path(__file__).parent/'runtime-config.json').read_text(encoding='utf-8'))['mod_root'])
BRIDGE=MOD/'StudioAccess'
CACHE=Path(os.environ.get('LOCALAPPDATA',str(Path.home()/'.local')))/'PhotoFace'/'cache'/hashlib.sha256(str(Path(__file__).resolve().parent).encode('utf-8')).hexdigest()[:12]
CACHE.mkdir(parents=True,exist_ok=True)
def parameter_groups(context,multiview=False):
 # Calibrate left and right independently; the editor's mirror signs differ
 # between controls, so sharing a guessed sign would distort the fit.
 # Z/protrusion and ears are not identifiable from a frontal image.
 kind='male' if context.split(':')[0]=='3' else 'female'
 rows=read('parameter_map_'+kind).split(';')[1:]
 named={};sym=force_symmetry()
 for row in rows:
  index,name,axis,typ=row.split(',')
  if name=='None' or axis not in (('1','2','4') if multiview else ('1','2')) or any(s in name for s in ('Ear','Tongue','Eyelash','Eyesack','UpperMouth','LowerMouth')):continue
  # Local change (Force Symmetry Mode): left/right sliders move together as one
  # group, and centre sideways shifts are left untouched.
  if sym and name in SYM_CENTRE_SHIFT:continue
  key=mirror_key(name) if sym else name
  named.setdefault(key,[]).append(int(index))
 # Saved calibrations store groups as a rectangular integer table, so with symmetry
 # every group has two entries: a centre slider is listed twice ([i, i]), which the
 # fitter treats exactly like the single slider.
 if sym:return [(k,v if len(v)==2 else [v[0],v[0]]) for k,v in named.items()]
 return list(named.items())

# Local addition: Force Symmetry Mode. The game's 768 face presets show that every
# left/right slider pair is symmetric when both sides hold the SAME value.
SYM_CENTRE_SHIFT=('C_NoseTip_X','C_Jaw_X','C_MouthUp_X','C_MouthLow_X')
def force_symmetry():return read('force_symmetry')!='0'  # on unless switched off
def mirror_key(name):
 name=name.replace('C_JawLower_R_','C_JawUnder_R_')  # the game pairs JawUnder_L with JawLower_R
 return re.sub(r'_[LR](_|$)',r'_LR\1',name)
def mirror_pairs(context):
 kind='male' if context.split(':')[0]=='3' else 'female'
 index={}
 for row in read('parameter_map_'+kind).split(';')[1:]:
  i,name,axis,typ=row.split(',')
  if name!='None':index[name]=int(i)
 pairs=[]
 for name,i in index.items():
  if not re.search(r'_L(_|$)',name):continue
  other=name.replace('C_JawUnder_L_','C_JawLower_R_') if name.startswith('C_JawUnder_L_') else re.sub(r'_L(_|$)',r'_R\1',name)
  if other in index:pairs.append((i,index[other]))
 return pairs
def symmetrize(v,context):
 v=np.array(v,dtype=float)
 for a,b in mirror_pairs(context):
  if a<len(v) and b<len(v):v[a]=v[b]=(v[a]+v[b])/2
 return v

def read(key):
 for attempt in range(8):
  try:return (BRIDGE/(key+'.cfg')).read_text(encoding='utf-8-sig').strip()
  except FileNotFoundError:return ''
  except PermissionError:time.sleep(.02*(attempt+1))
 return ''
def write(key,value):
 p=BRIDGE/(key+'.cfg');tmp=p.with_suffix('.tmp')
 for attempt in range(8):
  try:
   tmp.write_text(str(value),encoding='utf-8');tmp.replace(p);return
  except PermissionError:
   if attempt==7:raise
   time.sleep(.02*(attempt+1))
def call(name,**args):
 r=rpc('tools/call',{'name':name,'arguments':args})['result']
 if r.get('isError'):raise RuntimeError(str(r.get('content')))
 if 'structuredContent' in r:return r['structuredContent']
 texts=[b['text'] for b in r.get('content',[]) if b.get('type')=='text']
 return json.loads(texts[0]) if texts and texts[0].startswith('{') else texts
def status(text,busy=False):
 payload=status_event(text)
 if payload['key']=='error':
  try:(CACHE/'last-error.txt').write_text(text,encoding='utf-8')
  except OSError:pass
 write('photo_status_json',json.dumps(payload,ensure_ascii=False))
 write('photo_status',localized_status(active_locale(BRIDGE),payload))
 write('photo_busy','1' if busy else '0')

def status_key(key,params=None,busy=False):
 payload={'key':key,'params':params or {}}
 write('photo_status_json',json.dumps(payload,ensure_ascii=False))
 write('photo_status',localized_status(active_locale(BRIDGE),payload))
 write('photo_busy','1' if busy else '0')

class Worker:
 def __init__(self):
  self.analyzer=Analyzer();self.selected=None;self.target=None;self.request='';self.sequence=0
  self.views=[];self.selected_paths=[];self.view_angles=[];self.selection_warnings=[]
  self.last_fit_heartbeat=0
  self._hair_lock=threading.RLock();self._hair_hold=False;self._hair_keeper=None
 def command(self,action,vector=None):
  # Local fix: after a game restart or a character change the bridge's saved editor
  # object is gone. Find it again and retry once (the bridge fails before changing anything).
  try:return self._command(action,vector)
  except RuntimeError as e:
   if 'discover' not in str(e):raise
  write('discover_request','discover_photo_'+str(time.time_ns()));time.sleep(.7)
  return self._command(action,vector)
 def _command(self,action,vector=None):
  if vector is not None:write('fit_vector',','.join(format(float(x),'.9g') for x in vector))
  self.sequence+=1;req='pf_'+action+'_'+str(time.time_ns())+'_'+str(self.sequence)
  write('studio_request',req)
  until=time.monotonic()+10
  while time.monotonic()<until:
   if read('fit_ack')==req:
    if read('fit_error'):raise RuntimeError(read('fit_error'))
    return
   time.sleep(.02)
  raise TimeoutError('Мост редактора не ответил. Открой создание персонажа и подключи Lua-часть мода.')
 def check_cancel(self):
  if time.monotonic()-self.last_fit_heartbeat>3:
   self.last_fit_heartbeat=time.monotonic();write('service_heartbeat',str(int(time.time())))
  request=read('photo_request')
  if request!=self.request and request.startswith('cancel_'):  # local addition: Cancel button
   self.request=request;raise InterruptedError('Остановлено пользователем.')
  if request!=self.request and request.startswith(('undo_','hair_undo_')):
   self.request=request;raise InterruptedError('Подбор отменён; исходное лицо восстановлено.')
 def view(self,angle):
  write('view_yaw',format(float(angle),'.6g'))
  req='view_'+str(time.time_ns());write('view_request',req)
  until=time.monotonic()+3
  while time.monotonic()<until:
   if read('view_ack')==req:
    if read('view_error'):raise RuntimeError(read('view_error'))
    return
   time.sleep(.05)
  raise TimeoutError('Нужна перезагрузка UE4SS: нажми Ctrl+R в окне игры для включения ракурсов.')
 def hair_visibility(self,hidden):
  with self._hair_lock:
   lease=str(int(time.time())+6) if hidden else '0'
   write('hair_visibility_lease',lease);until=time.monotonic()+2;failed=''
   while time.monotonic()<until:
    if read('hair_visibility_ack')==lease:
     state=read('hair_visibility_state')
     # Local change: a head rebuild (preset swap) can briefly report an error; wait it out.
     if state.startswith('error:'):failed=state
     if (hidden and state.startswith('isolated:')) or (not hidden and state=='restored'):return
    time.sleep(.03)
   if failed:raise RuntimeError(failed)
   raise TimeoutError('Мод измерений волос не ответил. Перезагрузи UE4SS и повтори подбор.')
 # Local change (photosensitivity): the hair is never hidden and shown around each
 # capture any more. It changes state only when a step needs the other state, and it
 # is shown again once when the whole request ends (show_hair_now). While hidden, a
 # keeper renews the 6-second lease every 2 s, so a crashed helper still restores it.
 def hide_hair(self):
  with self._hair_lock:
   was_hidden=self._hair_hold;self._hair_hold=True
   if self._hair_keeper is None or not self._hair_keeper.is_alive():
    def renew():
     while True:
      time.sleep(2)
      if not self._hair_hold:return
      try:self.hair_visibility(True)
      except Exception:pass
    self._hair_keeper=threading.Thread(target=renew,daemon=True);self._hair_keeper.start()
  self.hair_visibility(True)
  if not was_hidden:time.sleep(.15)  # let the change reach the rendered frame
 def show_hair_now(self):
  if not self._hair_hold:return
  self._hair_hold=False
  try:self.hair_visibility(False)
  except Exception:pass
 @contextlib.contextmanager
 def hair_held(self):
  self.hide_hair();yield  # shown again at the end of the request, not here
 def raw_capture(self,name='capture',require_frontal=True,isolate_hair=True):
  # Render-only isolation makes the measurement independent of the starting haircut.
  if not isolate_hair:return self._raw_capture(name,require_frontal,False)
  self.hide_hair()
  return self._raw_capture(name,require_frontal,True)
 def image_capture(self,name='capture'):
  self.show_hair_now()  # this capture needs the hair visible
  return self._capture_image(name,False)
 def _raw_capture(self,name='capture',require_frontal=True,isolate_hair=False):
  path=self._capture_image(name,isolate_hair)
  f,meta=self.analyzer.analyze(path,game=True,require_frontal=require_frontal)
  return f,meta,path
 def _capture_image(self,name='capture',isolate_hair=False):
  self.check_cancel()
  if not isolate_hair:self.show_hair_now()  # a visible-hair capture
  shot=call('screenshot_capture',Filename=str(CACHE/(name+'.png')).replace('\\','/'),show_ui=False,unique_suffix=False)
  until=time.monotonic()+12;refresh=time.monotonic()+2
  while time.monotonic()<until:
   if isolate_hair and time.monotonic()>=refresh:
    self.hair_visibility(True);refresh=time.monotonic()+2
   last=call('screenshot_get_last')
   if last.get('saved') and not last.get('pending') and Path(last.get('path',''))==Path(shot['path']):
    return last['path']
   time.sleep(.12)
  raise TimeoutError('Игра не записала изображение персонажа. Вернись в окно игры.')
 def uses_alignment(self):
  # Local change: a single photo turned more than 5° is matched by turning the game
  # camera to its angle, exactly like the photos of a multi-photo set.
  return len(self.views)>1 or (len(self.views)==1 and abs(self.views[0]['meta']['yaw_degrees'])>5)
 def prepare_views(self):
  if not self.uses_alignment():return
  try:self._prepare_views()
  finally:self.view(0)
 def _prepare_views(self):
  if not self.uses_alignment():return
  status('Настраиваю ракурсы для сравнения формы…',True)
  self.view(0);time.sleep(.4)
  _,front,_=self.raw_capture('view_front')
  self.view(10);time.sleep(.4)
  _,turned,_=self.raw_capture('view_probe',False)
  slope=(turned['yaw_degrees']-front['yaw_degrees'])/10
  self.view(0)
  if not .45<abs(slope)<1.6:raise ValueError('Редактор не повернул персонажа. Открой режим фокуса и повтори.')
  angles=[]
  for i,v in enumerate(self.views):
   angle=(v['meta']['yaw_degrees']-front['yaw_degrees'])/slope
   for attempt in range(3):
    if abs(angle)>65:raise ValueError('Ракурс слишком большой для текущего режима. Используй повороты до 55°.')
    self.view(angle);time.sleep(.35)
    _,meta,_=self.raw_capture('view_align_'+str(i),False)
    error=v['meta']['yaw_degrees']-meta['yaw_degrees']
    if abs(error)<2.5:break
    angle+=error/slope
   if abs(error)>=2.5:raise ValueError('Не удалось совместить ракурс фото и персонажа.')
   angles.append(angle)
  self.view(0);self.view_angles=angles
 def capture(self,name='capture',start_view=0):
  if not self.uses_alignment():return self.raw_capture(name)
  features=[];metadata=[];paths=[]
  for i,(angle,view) in enumerate(list(zip(self.view_angles,self.views))[start_view:],start=start_view):
   self.check_cancel();self.view(angle);time.sleep(.25)
   f,m,p=self.raw_capture(name+'_view'+str(i),False)
   if abs(m['yaw_degrees']-view['meta']['yaw_degrees'])>4:
    raise ValueError('Положение персонажа изменилось во время подбора. Исходная форма будет восстановлена.')
   features.append(f);metadata.append(m);paths.append(p)
  return np.concatenate(features),{'views':metadata,'paths':paths},paths[0]
 def set_vector(self,v):
  self.check_cancel();write('fit_pose_lease','0')
  if force_symmetry():v=symmetrize(v,read('face_context'))  # local change: safety net
  self.command('vector',v);time.sleep(.45)
 def select(self,path=None):
  if path is None:
   result_path=CACHE/('picker_'+str(time.time_ns())+'.json')
   initial=self.selected.parent if self.selected else Path.home()/'Pictures'
   proc=subprocess.Popen([sys.executable,str(Path(__file__).with_name('photo_picker.py')),str(result_path),str(initial),active_locale(BRIDGE)],creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
   status('Выбери 3–5 фото в открывшемся окне…',True)
   while proc.poll() is None:
    write('service_heartbeat',str(int(time.time())));time.sleep(.2)
   if not result_path.exists():raise RuntimeError('Окно выбора фото закрылось с ошибкой. Попробуй открыть его ещё раз.')
   picked=json.loads(result_path.read_text(encoding='utf-8'));result_path.unlink()
   if picked.get('error'):raise RuntimeError(picked['error'])
   path=picked.get('paths',[])
  if not path:
   status('Выбор отменён.');return
  paths=[Path(path)] if isinstance(path,(str,Path)) else [Path(p) for p in path]
  self.target=None;self.selected=None;self.views=[];self.selected_paths=[];self.view_angles=[]
  write('selected_files','')  # local addition: file list shown under Load photos
  # Local change: accept 1-5 photos (2 used to be refused); 3+ still fits best.
  if not 1<=len(paths)<=5:raise ValueError('Выбери от 1 до 5 фото одновременно.')
  status('Проверяю фотографии на компьютере…',True)
  views=[];warnings=[];seen=set()
  for p in paths:
   try:digest=hashlib.sha256(p.read_bytes()).hexdigest()
   except OSError as e:
    warnings.append(p.name+': файл недоступен');continue
   if digest in seen:raise ValueError('Один снимок выбран несколько раз. Нужны разные ракурсы.')
   seen.add(digest)
   try:
    # Local change: a single photo may be turned (up to 45°) and nodded a bit more
    # (up to 20°); the game camera is turned to match it, as for a multi-photo set.
    single=len(paths)==1
    f,meta=self.analyzer.analyze(p,require_frontal=False)
    if abs(meta['yaw_degrees'])>(45 if single else 60) or abs(meta['pitch_degrees'])>(20 if single else 15):
     raise ValueError('нужен анфас: поворот %.0f°, наклон %.0f°'%(meta['yaw_degrees'],meta['pitch_degrees']))
    if meta['mouth_open_ratio']>.055:raise ValueError('рот должен быть закрыт')
    # Local change: photos that had to be turned upright are used via an upright copy,
    # so hair matching and later steps see the same orientation.
    use=p
    if meta.get('rotation'):
     use=CACHE/('upright_'+digest[:16]+'.png')
     if not use.exists():ImageOps.exif_transpose(Image.open(p)).convert('RGB').rotate(meta['rotation'],expand=True).save(use)
    views.append({'path':use,'source':p,'features':f,'meta':meta})
   except (ValueError,OSError) as e:warnings.append(p.name+': '+str(e))
  if not views:raise ValueError('Ни один снимок не подходит. '+('; '.join(warnings)))
  views.sort(key=lambda v:abs(v['meta']['yaw_degrees']))
  if len(paths)>1 and abs(views[0]['meta']['yaw_degrees'])>12:raise ValueError('В наборе нужен чёткий анфас с поворотом до 12°.')
  if len(paths)>1 and (len(views)<2 or max(v['meta']['yaw_degrees'] for v in views)-min(v['meta']['yaw_degrees'] for v in views)<15):
   raise ValueError('Не хватает разных ракурсов: нужен анфас и поворот минимум на 15°. '+('; '.join(warnings)))
  self.selected=views[0]['source'];self.selected_paths=paths;self.views=views
  write('selected_files','|'.join(p.name.replace('|','/') for p in paths))
  self.target=np.concatenate([v['features'] for v in views]);self.selection_warnings=warnings
  (CACHE/'selected-photos.json').write_text(json.dumps([str(p.resolve()) for p in paths],ensure_ascii=False,indent=2),encoding='utf-8')
  meta={'selected':len(paths),'used':len(views),'views':[{'file':v['source'].name,**v['meta']} for v in views],'warnings':warnings}
  (CACHE/'target-analysis.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8')
  text='Готово ракурсов: '+str(len(views))+' из '+str(len(paths))+'.'
  if warnings:text+=' Пропущено: '+', '.join(p.split(':')[0] for p in warnings)+'.'
  if len(views)>1 and not (min(v['meta']['yaw_degrees'] for v in views)<-15 and max(v['meta']['yaw_degrees'] for v in views)>15):text+=' Желательно добавить поворот в другую сторону.'
  status(text+'\nБудут изменены только игровые настройки формы.')
 def fit(self):
  try:
   with self.hair_held():return self._fit_face()
  finally:
   try:self.view(0)
   except Exception:pass
   write('fit_pose_lease','0');write('photo_busy','0')
 def match_all(self):
  """Local addition: Match All = preset choice + face fit, then every other matcher.
  Each part keeps its own Undo. Local change: a step that fails is rolled back on its own
  and skipped, so one problem does not end the whole run; the final message lists it.
  Cancel still stops everything."""
  skipped=[];notes=[];self.look()._notes=[]
  def step(name,run):
   try:return run()
   except InterruptedError:raise
   except Exception:
    with (CACHE/'worker-errors.log').open('a',encoding='utf-8') as log:
     log.write(time.strftime('%Y-%m-%d %H:%M:%S')+' (Match All skipped '+name+')\n'+traceback.format_exc()+'\n')
    write('fit_pose_lease','0');skipped.append(name);return None
  if step('preset',self.find_preset) is False:notes.append('note_preset_kept')
  step('fit',self.fit)
  hair=step('hair',self.fit_hair)
  if isinstance(hair,dict) and hair.get('cancelled'):raise InterruptedError('Остановлено пользователем.')
  if isinstance(hair,dict):
   if hair.get('closest'):notes.append('note_hair_closest')
   elif not hair.get('applied'):notes.append('note_hair_none')
  for feature in LOOK_FEATURES:
   if feature in LOOK_READY:step(feature,lambda f=feature:self.look_request(f+'_matchall'))
  notes+=[n for n in dict.fromkeys(self.look()._notes) if n not in notes]
  status_key('matchall_done',{'notes':notes,'skipped':skipped})
 def look_request(self,req):
  """Local addition: Match/Undo for hair colour, skin, makeup and eye colour."""
  feat=req.split('_')[0];lm=self.look()
  if '_undo_' in req:lm.undo(feat);return
  write('photo_busy','1')
  try:
   if feat=='skin':lm.skin()
   elif feat=='eyes':lm.eyes()
   elif feat=='makeup':lm.makeup()
   elif feat=='haircolor':
    from hair_matching import HairAnalyzer
    lm.haircolor(HairAnalyzer)
  finally:write('photo_busy','0')
 def fit_hair(self,apply=True,max_candidates=None):
  from hair_service import fit_hair
  # Hair can be the first action after installation or changing characters.
  write('discover_request','discover_hair_'+str(time.time_ns()));time.sleep(.7)
  result=fit_hair(self,call=call,read=read,write=write,cache=CACHE,emit=status_key,apply=apply,max_candidates=max_candidates)
  if apply:
   # Local addition: Match hairstyle also matches the eyebrow shape.
   write('photo_busy','1')
   try:
    # Local change: an eyebrow or beard problem does not undo the chosen hairstyle.
    for part in (self.look().brows,self.look().facial_hair):  # facial hair: male characters only
     try:part()
     except InterruptedError:raise
     except Exception:
      with (CACHE/'worker-errors.log').open('a',encoding='utf-8') as log:
       log.write(time.strftime('%Y-%m-%d %H:%M:%S')+' (hair extras skipped)\n'+traceback.format_exc()+'\n')
   finally:write('photo_busy','0')
   if isinstance(result,dict) and result.get('cancelled'):pass
   elif isinstance(result,dict) and result.get('closest'):status_key('hair_review_closest')
   elif isinstance(result,dict) and not result.get('applied'):status_key('hair_none_kept')
   else:status_key('hair_review')
  return result
 def undo_hair(self):
  # Local change: Undo hairstyle also reverts the eyebrow shape it chose.
  undone=False
  try:self.command('hair_undo');undone=True
  except RuntimeError:pass
  if self.look().undo('brows',quiet=True):undone=True
  if self.look().undo('facialhair',quiet=True):undone=True
  if not undone:raise ValueError('Нечего отменять: этот подбор ещё не применялся.')
  status_key('hair_restored')
 def find_preset(self):
  """Local addition: Find best preset (also the first step of Match All)."""
  write('photo_busy','1')
  try:return self.look().preset(feature_weights)
  finally:write('photo_busy','0')
 def look(self):
  """Local addition: the look matchers (skin, makeup, eye colour, hair colour, eyebrows)."""
  if getattr(self,'_look',None) is None:
   from look_service import LookMatcher
   self._look=LookMatcher(self,call,read,write,status_key,CACHE)
  self._look._photo=None  # the loaded photos may have changed
  return self._look
 def restore_all(self):
  """Local addition: Restore original (after Confirm) reverts every PhotoFace change."""
  any_undone=False
  for step in (lambda:self.command('undo'),lambda:self.command('hair_undo')):
   try:step();any_undone=True
   except RuntimeError:pass
  for feat in ('brows','facialhair')+LOOK_FEATURES+('preset',):  # preset last: back to the very start
   if self.look().undo(feat,quiet=True):any_undone=True
  status_key('restored_all' if any_undone else 'nothing_to_restore')
 def _fit_face(self):
  if self.target is None:
   status('Сначала выбери фотографию.');return
  phase=call('game_get_state')
  if phase.get('phase')!='character_customize':raise ValueError('Открой редактор создания персонажа.')
  self.request=read('photo_request')
  try:write('game_language',call('gameplay_list_languages')['current'])
  except Exception:pass
  # Rediscover the editor object after changing characters or restarting the game.
  write('discover_request','discover_photo_'+str(time.time_ns()));time.sleep(.7)
  self.command('snapshot')
  original=np.array([float(x) for x in read('face_vector').split(',')])
  if len(original)!=245:raise ValueError('Эта версия параметров лица не поддерживается.')
  context=read('face_context')
  base_head=read('face_base_head');skin_id=read('face_skin_id')
  original_slim=float(read('face_skinny_ratio')) if read('face_skinny_ratio') else None
  if not base_head or base_head.startswith('PhotoFace') or skin_id.startswith('PhotoFace'):
   raise ValueError('Сначала выбери обычный шаблон лица и обычную кожу inZOI. Экспериментальная голова с фототекстурой для этого режима не подходит.')
  self.command('map')
  if force_symmetry():
   try:ensure_game_symmetry()
   except Exception:pass
  groups=parameter_groups(context,len(self.views)>1)
  if not groups:raise ValueError('Карта настроек лица не найдена. Нужна калибровка для этой версии игры.')
  # Reject unsuitable editor framing before costly calibration or face writes.
  _,readiness,_=self.raw_capture('readiness',False)
  if readiness['face_width_pixels']<220:
   raise ValueError('Открой Лицо → Режим фокусировки: лицо должно занимать крупный план.')
  self.prepare_views()
  status('Измеряю исходное лицо…',True)
  before,_,before_path=self.capture('before')
  # Mouth opening/blinks are expressions, not identity; reduce their influence.
  weight_profile='detail-balanced-v1' if read('fit_detail_profile')=='1' else 'legacy'
  measurement_weights=detail_weights() if weight_profile=='detail-balanced-v1' else feature_weights()
  weights=np.tile(measurement_weights,max(1,len(self.views)))/np.sqrt(max(1,len(self.views)))
  score=lambda f:float(np.sqrt(np.mean(((f-self.target)*weights)**2)))
  # Two unchanged observations estimate pose noise before numerical fitting.
  repeat,_,repeat_path=self.capture('baseline_stability')
  from capture_stability import stable_pair
  before,repeat,before_path,observation_noise,observation_count=stable_pair(self.capture,before,before_path,repeat,repeat_path)
  before=(before+repeat)*.5
  score_before=score(before)
  # Pausing SkeletalMesh animation also prevents native shape controls from
  # reaching the rendered face. Keep the normal editor animation update alive.
  self.command('begin');write('fit_pose_lease','0')
  committed=False
  try:
   time.sleep(.5)
   # Local change: with Force Symmetry Mode the fit starts from a mirrored copy of the
   # current face, so an already uneven face is evened out too.
   start=symmetrize(original,context) if force_symmetry() else original
   self.set_vector(start)
   baseline,_,_=self.capture('baseline')
   reference=baseline.copy();anchor=start.copy();seed_name=None
   per_view=lambda f:np.array([float(np.sqrt(np.mean(((a-b)*feature_weights())**2))) for a,b in zip(np.asarray(f).reshape(-1,172),self.target.reshape(-1,172))])
   baseline_view_scores=per_view(baseline)
   acceptable=lambda f:bool(np.all(per_view(f)<=baseline_view_scores*1.025+1e-5))
   # Bind derivatives to code, native bridge, controls, pose and observed shape.
   signature=fingerprint([Path(__file__),Path(__file__).with_name('native_measurements.py'),
                          Path(__file__).with_name('calibration_cache.py'),Path(__file__).with_name('capture_stability.py'),MOD/'lua/B1/Main.lua',
                          Path(__file__).parent.parent/'Scripts/fit-view-handler.lua',
                          Path(__file__).parent.parent/'Scripts/fit-pose.lua',
                          Path(__file__).parent.parent/'Scripts/hair-visibility.lua'])
   signature+=':'+hashlib.sha256(json.dumps(parameter_groups(context,True)).encode('utf-8')).hexdigest()
   game_binary=Path(__file__).resolve().parents[4]/'inZOI-Win64-Shipping.exe'
   if game_binary.is_file():
    build=game_binary.stat();signature+=':'+str(build.st_size)+':'+str(build.st_mtime_ns)
   signature+=':'+sys.version+':'+np.__version__+':'+mp.__version__
   yaws=np.array([v['meta']['yaw_degrees'] for v in self.views])
   saved_result=load_result(CACHE/'last-result.npz',signature=signature,head=base_head,
       context=context,skin=skin_id,original=original,original_slim=original_slim,
       target=self.target,yaws=yaws)
   if saved_result is not None:
    self.set_vector(saved_result['vector'])
    write('fit_skinny',str(saved_result['slim']));self.command('skinny');time.sleep(.35)
    replay,_,_=self.capture('result_replay')
    if score(replay)<score(reference)*.95 and acceptable(replay):
     confirmed,_,after_path=self.capture('result_replay_confirm')
     if (score(confirmed)<score(reference)*.95 and acceptable(confirmed)
         and np.sqrt(np.mean((confirmed-replay)**2))<.004):
      self.command('commit');committed=True
      improvement=100*(score(reference)-score(confirmed))/max(score(reference),1e-8)
      report={'mode':'render_validated_result_replay','measurement_profile':weight_profile,
       'per_view_guard_profile':'legacy','baseline_observation_noise_rms':observation_noise,
       'photo':self.selected.name,'photos':[p.name for p in self.selected_paths],
       'views_used':len(self.views),'view_yaws':yaws.tolist(),'skipped_photos':self.selection_warnings,
       'context':context,'base_head':base_head,'skin_id':skin_id,'parameter_groups_measured':[],
       'original':original.tolist(),'applied':saved_result['vector'].tolist(),
       'original_face_skinny_ratio':original_slim,'applied_face_skinny_ratio':saved_result['slim'],
       'baseline_measurements':reference.tolist(),'target_measurements':self.target.tolist(),
       'after_measurements':confirmed.tolist(),'weighted_error_before':score(reference),
       'weighted_error_after':score(confirmed),'per_view_error_before':baseline_view_scores.tolist(),
       'per_view_error_after':per_view(confirmed).tolist(),
       'measured_ratio_error_reduction_percent':improvement,'before_image':before_path,'after_image':after_path,
       'cached_result_replayed':True,'cached_anchor_used':False,'cached_calibration_groups':0,
       'cached_calibration_views':0,'cache_validation_probes':0,'cached_proposal_validated':False,
       'cached_proposal_checks':0,'native_seed':'render-validated-previous-result',
       'limitations':['Rendered landmark error, not identity similarity','Result verified in two fresh observations']}
      (CACHE/'last-fit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
      status('Настройки формы применены. Можно продолжить редактирование в игре или отменить подбор.')
      return
    # A failed replay is only a rejected proposal; ordinary fitting continues.
    self.set_vector(original)
    write('fit_skinny',str(original_slim));self.command('skinny');time.sleep(.35)
   cached_anchor_used=False
   prior_anchor=load_anchor(CACHE/'last-calibration.npz',signature=signature,
       head=base_head,context=context,skin=skin_id,original=original,
       original_slim=original_slim,target=self.target,yaws=yaws,groups=groups)
   if prior_anchor is not None:
    self.set_vector(prior_anchor['anchor'])
    write('fit_skinny',str(prior_anchor['slim']));self.command('skinny');time.sleep(.35)
    fresh,_,_=self.capture('anchor_validation')
    same_render=np.sqrt(np.mean((fresh-prior_anchor['baseline'])**2))<.002
    if acceptable(fresh) and (same_render or score(fresh)<score(baseline)*.995):
     anchor=prior_anchor['anchor'].copy();baseline=fresh.copy()
     seed_name='render-validated-cached-anchor';cached_anchor_used=True
    else:
     self.set_vector(original)
     write('fit_skinny',str(original_slim));self.command('skinny');time.sleep(.35)
   # Native preset vectors provide distant starting points without replacing a
   # mesh or any cosmetic. Only the measured controls of this exact head qualify.
   preset_file=CACHE/'native-presets.json'
   try:
    if not preset_file.exists():preset_file.write_text(json.dumps(call('data_table_get_all',Alias='AppearanceFacePreset')),encoding='utf-8')
    rows=json.loads(preset_file.read_text(encoding='utf-8'));calibration=None
    if (CACHE/'last-calibration.npz').exists():
     with np.load(CACHE/'last-calibration.npz') as prior:
      if str(prior['base_head'])==base_head and str(prior['context'])==context:
       calibration=(prior['jacobian'].copy(),prior['groups'].copy())
    choices=native_candidates(rows,base_head,original,groups,self.target,baseline,weights,calibration)
   except (ValueError,KeyError,OSError,RuntimeError):choices=[]
   if read('native_seed_search')!='1' or cached_anchor_used:choices=[]
   for _,name,factor,v in choices:
    status('Проверяю подобранные базовые формы…',True)
    self.set_vector(v)
    try:f,_,_=self.capture()
    except ValueError:
     self.set_vector(anchor);continue
    if acceptable(f) and score(f)<score(baseline)*.995:
     anchor=v.copy();baseline=f.copy();seed_name=name+':'+str(factor)
   self.set_vector(anchor)
   best_slim=prior_anchor['slim'] if cached_anchor_used else original_slim
   if not cached_anchor_used and original_slim is not None and read('native_seed_search')=='1':
    for slim in (0.,.25,.5,.75,1.):
     if abs(slim-original_slim)<.01:continue
     status('Проверяю подобранные пропорции…',True)
     write('fit_skinny',str(slim));self.command('skinny');time.sleep(.35)
     try:f,_,_=self.capture()
     except ValueError:
      write('fit_skinny',str(best_slim));self.command('skinny');continue
     if acceptable(f) and score(f)<score(baseline)*.98:
      best_slim=slim;baseline=f.copy()
    write('fit_skinny',str(best_slim));self.command('skinny')
   cached_columns=load_columns(CACHE/'last-calibration.npz',signature=signature,
       head=base_head,context=context,skin=skin_id,slim=float(best_slim or 0.),
       anchor=anchor,baseline=baseline,yaws=yaws,groups=groups,allow_prefix=True)
   # A noisy old Jacobian can still propose useful edits. It is never trusted
   # as a new observation: rendered candidates must independently improve all views.
   proposal_columns=load_columns(CACHE/'last-calibration.npz',signature=signature,
       head=base_head,context=context,skin=skin_id,slim=float(best_slim or 0.),
       anchor=anchor,baseline=baseline,yaws=yaws,groups=groups,baseline_limit=.01)
   validated_proposal=False;proposal_checks=0
   if proposal_columns:
    candidate_groups=[list(key) for key in proposal_columns]
    candidate_J=np.column_stack(list(proposal_columns.values()))
    candidate_low=np.array([max(-.3,max(-1-anchor[g])) for g in candidate_groups])
    candidate_high=np.array([min(.3,min(1-anchor[g])) for g in candidate_groups])
    candidate_reg=.12 if len(self.views)>1 else .16
    candidate_design=np.vstack([candidate_J*weights[:,None],np.eye(len(candidate_groups))*candidate_reg])
    candidate_rhs=np.r_[(self.target-baseline)*weights,np.zeros(len(candidate_groups))]
    candidate_delta=lsq_linear(candidate_design,candidate_rhs,bounds=(candidate_low,candidate_high),max_iter=100).x
    try:
     for factor in (1.,.65,.35):
      v=anchor.copy()
      for g,d in zip(candidate_groups,candidate_delta):v[g]=anchor[g]+d*factor
      self.set_vector(v)
      first,_,_=self.capture('cached_proposal');proposal_checks+=1
      if score(first)>=score(baseline)*.95 or not acceptable(first):continue
      confirmation,_,_=self.capture('cached_proposal_confirm')
      if (score(confirmation)<score(baseline)*.95 and acceptable(confirmation)
          and np.sqrt(np.mean((confirmation-first)**2))<.004):
       validated_proposal=True;break
    finally:self.set_vector(anchor)
   cached_views=0;cache_probes=0;reused_groups=0;cache_probe_failed=False
   if cached_columns and not validated_proposal:
    keys=list(cached_columns)
    checks=sorted(set((0,len(keys)//2,len(keys)-1)))
    try:
     for index in checks:
      indices=list(keys[index]);probe=anchor.copy()
      step=-.35 if max(anchor[indices])>.6 else .35
      if np.any(abs(anchor[indices]+step)>1):
       cached_columns={};cache_probe_failed=True;break
      probe[indices]+=step;self.set_vector(probe)
      actual,_,_=self.capture('cache_probe_'+str(index));cache_probes+=1
      prefix_size=cached_columns[keys[index]].size
      if not probe_matches(actual[:prefix_size],baseline[:prefix_size],cached_columns[keys[index]],step):
       cached_columns={};cache_probe_failed=True;break
    finally:self.set_vector(anchor)
    if cached_columns:cached_views=next(iter(cached_columns.values())).size//172
   if validated_proposal:cached_columns=proposal_columns;cached_views=len(self.views) or 1
   columns=[];used=[];resume_count=0
   checkpoint=CACHE/'calibration-partial.npz';layout=json.dumps(groups)
   if checkpoint.exists() and not cache_probe_failed and not validated_proposal:
    try:
     with np.load(checkpoint) as cp:
      if (str(cp['head'])==base_head and str(cp['skin'])==skin_id and str(cp['context'])==context and str(cp['layout'])==layout and str(cp['signature'])==signature
          and cp['view_yaws'].shape==yaws.shape and np.max(abs(cp['view_yaws']-yaws),initial=0)<.15
          and abs(float(cp['slim'])-float(best_slim or 0.))<1e-6
          and np.max(abs(cp['anchor']-anchor))<1e-6
          and cp['target'].shape==self.target.shape and np.max(abs(cp['target']-self.target))<1e-6
          and cp['baseline'].shape==baseline.shape and np.sqrt(np.mean((cp['baseline']-baseline)**2))<.002):
       resume_count=int(cp['completed']);used=cp['groups'].tolist();columns=list(cp['columns'])
    except Exception:pass
   for j,(label,indices) in enumerate(groups):
    if j<resume_count:continue
    if tuple(indices) in cached_columns and cached_views==(len(self.views) or 1):
     used.append(indices);columns.append(cached_columns[tuple(indices)]);reused_groups+=1;continue
    self.check_cancel();status('Подбор формы: '+str(j+1)+' / '+str(len(groups))+'\nПока не меняй лицо в редакторе.',True)
    probe=anchor.copy();step=.35
    if max(anchor[indices])>.6:step=-.35
    if min(anchor[indices])<-.6:step=.35
    if np.any(anchor[indices]+step>1) or np.any(anchor[indices]+step< -1):continue
    probe[indices]+=step
    self.set_vector(probe)
    start=cached_views if tuple(indices) in cached_columns else 0
    try:f,_,_=self.capture(start_view=start)
    except ValueError:
     self.set_vector(anchor);continue
    column=(f-baseline[start*172:])/step
    if start:
     column=np.r_[cached_columns[tuple(indices)],column];reused_groups+=1
    if .002<np.linalg.norm(column)<3:
     used.append(indices);columns.append(column)
    if (j+1)%10==0 or j==len(groups)-1:
     temp_checkpoint=CACHE/'calibration-partial-writing.npz'
     np.savez(temp_checkpoint,head=base_head,skin=skin_id,context=context,layout=layout,slim=best_slim if best_slim is not None else 0.,
              anchor=anchor,target=self.target,baseline=baseline,completed=j+1,groups=np.asarray(used),columns=np.asarray(columns),
              signature=signature,view_yaws=yaws)
     temp_checkpoint.replace(checkpoint)
   self.set_vector(anchor)
   if not columns:raise RuntimeError('Не удалось измерить влияние настроек на лицо.')
   J=np.array(columns).T
   if not validated_proposal:
    calibration_temp=CACHE/'last-calibration-writing.npz'
    np.savez(calibration_temp,jacobian=J,groups=np.asarray(used),original=anchor,
             baseline=baseline,target=self.target,base_head=base_head,context=context,skin_id=skin_id,
             view_yaws=yaws,signature=signature,schema=SCHEMA,
             face_skinny_ratio=best_slim if best_slim is not None else 0.,
             input_original=original,input_face_skinny_ratio=original_slim if original_slim is not None else 0.)
    calibration_temp.replace(CACHE/'last-calibration.npz')
   low=np.array([max(-.3,max(-1-anchor[g])) for g in used]);high=np.array([min(.3,min(1-anchor[g])) for g in used])
   # Regularize a bounded step; all resulting values remain native editable controls.
   regularization=.12 if len(self.views)>1 else .16
   design=np.vstack([J*weights[:,None],np.eye(len(used))*regularization])
   rhs=np.r_[(self.target-baseline)*weights,np.zeros(len(used))]
   delta=lsq_linear(design,rhs,bounds=(low,high),max_iter=100).x
   best=anchor.copy();best_features=baseline;best_score=score(baseline)
   for factor in (1.,.65,.35):
    status('Проверяю подобранные пропорции…',True)
    v=anchor.copy()
    for g,d in zip(used,delta):v[g]=anchor[g]+d*factor
    self.set_vector(v);f,_,_=self.capture()
    if score(f)<best_score and acceptable(f):
     best,best_features,best_score=v.copy(),f.copy(),score(f)
   # One local correction using the measured Jacobian, accepted only if better.
   if best_score<score(baseline):
    correction=np.linalg.lstsq(design,np.r_[(self.target-best_features)*weights,np.zeros(len(used))],rcond=None)[0]
    candidate=best.copy()
    for g,d,lo,hi in zip(used,correction,low,high):candidate[g]=np.clip(best[g]+np.clip(d,-.15,.15),anchor[g]+lo,anchor[g]+hi)
    self.set_vector(candidate);f,_,_=self.capture()
    if score(f)<best_score and acceptable(f):best,best_features,best_score=candidate.copy(),f.copy(),score(f)
   self.set_vector(best)
   after,_,after_path=self.capture('after')
   # The final capture, not an earlier candidate, decides whether to keep edits.
   if score(after)>=score(reference)*.995 or not acceptable(after):
    self.command('rollback');committed=True
    status('Заметного улучшения не получилось; исходные настройки восстановлены.')
    (CACHE/'last-rejected-fit.json').write_text(json.dumps({'baseline_error':score(reference),'final_error':score(after),'base_head':base_head}),encoding='utf-8')
    return
   self.command('commit');committed=True
   final_score=score(after)
   improvement=(score(reference)-final_score)/max(score(reference),1e-8)*100
   report={'mode':'native_multiview_sliders' if len(self.views)>1 else 'native_sliders','measurement_profile':weight_profile,'per_view_guard_profile':'legacy','baseline_observation_noise_rms':observation_noise,'photo':self.selected.name,'photos':[p.name for p in self.selected_paths],'views_used':len(self.views),'view_yaws':[v['meta']['yaw_degrees'] for v in self.views],'skipped_photos':self.selection_warnings,'context':context,'base_head':base_head,'skin_id':skin_id,'parameter_groups_measured':used,
     'original':original.tolist(),'applied':best.tolist(),'baseline_measurements':reference.tolist(),'native_seed':seed_name,'calibration_anchor':anchor.tolist(),
     'original_face_skinny_ratio':original_slim,'applied_face_skinny_ratio':best_slim,
     'target_measurements':self.target.tolist(),'after_measurements':after.tolist(),
     'weighted_error_before':score(reference),'weighted_error_after':final_score,'regularization':regularization,'maximum_local_step':.3,'maximum_seed_step':.8,'cached_calibration_views':cached_views,'cached_calibration_groups':reused_groups,'cache_validation_probes':cache_probes,'cached_proposal_validated':validated_proposal,'cached_proposal_checks':proposal_checks,'cached_anchor_used':cached_anchor_used,
     'per_view_error_before':baseline_view_scores.tolist(),'per_view_error_after':per_view(after).tolist(),
     'measured_ratio_error_reduction_percent':improvement,'before_image':before_path,'after_image':after_path,
     'limitations':['Rendered multi-view landmark fitting; not an identity similarity score','No skin, hair, texture or face-preset replacement','Strict profile 90 degrees and ears unsupported']}
   report['cached_result_replayed']=False
   report['result_cache_saved']=save_result(CACHE/'last-result.npz',signature=signature,
       head=base_head,context=context,skin=skin_id,original=original,original_slim=original_slim,
       target=self.target,yaws=yaws,vector=best,slim=best_slim)
   (CACHE/'last-fit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
   if improvement>1:
    status('Настройки формы применены. Можно продолжить редактирование в игре или отменить подбор.\nУлучшение измерений: '+str(round(improvement))+'%; это не оценка сходства.')
   else:
    status('Подбор не дал заметного улучшения. Исходные параметры сохранены. Попробуй более близкий шаблон лица и фото анфас.')
  finally:
   if self.uses_alignment():
    try:self.view(0)
    except Exception:pass
   try:
    if not committed:self.command('rollback')
   finally:
    write('fit_pose_lease','0');write('photo_busy','0')
 def undo(self):
  self.command('undo');status('Исходное лицо восстановлено.')
 def run(self):
  import msvcrt
  singleton=open(CACHE/'worker.lock','a+b');singleton.seek(0);singleton.write(b'1');singleton.flush();singleton.seek(0)
  try:msvcrt.locking(singleton.fileno(),msvcrt.LK_NBLCK,1)
  except OSError:return
  self.request=read('photo_request')
  status('PhotoFace готов. Выбери 3–5 фотографий.');write('service_ready','1')
  clear_photo_cache()  # local change: leftovers from a crashed session
  saved_selection=CACHE/'selected-photos.json'
  if saved_selection.exists():
   try:self.select(json.loads(saved_selection.read_text(encoding='utf-8')))
   except Exception:status('Предыдущие фото недоступны. Выбери 3–5 фотографий заново.')
  attached=False;last_heartbeat=0;last_language=0;last_panel=read('panel_open')
  last_tab=0;face_tab='0';write('face_tab','0')
  while True:
   # Local feature: the PhotoFace icon/panel only shows on Character Studio's Face tab.
   if time.monotonic()-last_tab>0.8:
    last_tab=time.monotonic();now='0'
    if attached:
     try:now='1' if face_tab_open() else '0'
     except Exception:now=face_tab
    if now!=face_tab:face_tab=now;write('face_tab',now)
   # Local feature: opening the panel on the Face tab enters Focus Edit Mode.
   panel=read('panel_open')
   if panel=='1' and last_panel!='1':
    try:enter_focus_mode()
    except Exception:pass
   last_panel=panel
   if time.monotonic()-last_language>10:
    last_language=time.monotonic()
    try:write('game_language',call('gameplay_list_languages')['current'])
    except Exception:pass
   if time.monotonic()-last_heartbeat>3:
    last_heartbeat=time.monotonic();write('service_heartbeat',str(int(time.time())))
    try:
     phase=call('game_get_state')
     # Local fix: attach only in Character Studio. Attaching in the main menu
     # (10 s ping timeout + luamod mount) froze menu input for ~20-30 s.
     if not attached and phase.get('phase')=='character_customize' and not phase.get('loading'):
      listing=str(call('uimod_list'))
      if 'PhotoFace_9CYVRD/FaceProbe' not in listing:call('uimod_mount',mod_id='PhotoFace_9CYVRD')
      try:self.command('ping')
      except (TimeoutError,RuntimeError):call('luamod_mount',mod_id='PhotoFace_9CYVRD')
      attached=True
    except Exception:
     attached=False
     # Local fix: quit once inZOI has exited, so Steam does not keep the game "running".
     if not game_running():
      write('face_tab','0');clear_photo_cache();return
   req=read('photo_request')
   if req and req!=self.request:
    self.request=req
    try:
     # Local addition: every Match button needs at least one loaded photo.
     is_match=req.startswith(('preset_','fit_','hair_','haircolor_','skin_','makeup_','eyes_','matchall_')) and '_undo_' not in req
     if is_match and not self.views:status_key('no_photo')
     elif req.startswith('cancel_'):status_key('nothing_running')
     elif req.startswith('pick_'):self.select()
     elif req.startswith('matchall_'):self.match_all()
     elif req.startswith('preset_undo_'):self.look().undo('preset')
     elif req.startswith('preset_'):self.find_preset()
     elif req.startswith('restoreall_'):self.restore_all()
     elif req.startswith('fit_'):self.fit()
     elif req.startswith('undo_'):self.undo()
     elif req.startswith('hair_undo_'):self.undo_hair()
     elif req.startswith('hair_'):self.fit_hair()
     # Local additions: new look features (filled in as each one is built).
     elif req.startswith(('haircolor_','skin_','makeup_','eyes_')):self.look_request(req)
    except InterruptedError as e:
     # Cancel button (or an Undo pressed mid-run): the unfinished step was rolled back.
     status_key('run_cancelled') if str(e).startswith('Остановлено') else status(str(e))
     write('fit_pose_lease','0');write('photo_busy','0')
    except Exception as e:
     with (CACHE/'worker-errors.log').open('a',encoding='utf-8') as log:
      log.write(time.strftime('%Y-%m-%d %H:%M:%S')+'\n'+traceback.format_exc()+'\n')
     status(str(e));write('fit_pose_lease','0');write('photo_busy','0')
    finally:
     self.show_hair_now()  # local change: hair comes back once, when the request ends
   time.sleep(.15)

def cli(command,**args):
 r=rpc('tools/call',{'name':'cli_call','arguments':{'command':command,'arguments':args}})['result']
 if r.get('isError'):raise RuntimeError(str(r.get('content')))
 return r.get('structuredContent') or ''.join(b.get('text','') for b in r.get('content',[]))

def face_tab_open():
 """True while Character Studio shows its Face tab (its page widget is only in the tree then)."""
 text=cli('ui.get_tree');text=text if isinstance(text,str) else json.dumps(text)
 return 'WBP_CharacterCustomize_Face_v2' in text

def enter_focus_mode():
 """On the Face tab (not already in Focus Mode), press the game's Focus Edit Mode button."""
 import re
 text=cli('ui.get_tree');text=text if isinstance(text,str) else json.dumps(text)
 if '/BW_Button_ExitFocusMode"' in text:return
 m=re.search(r'"ref":"([^"]*/WBP_CharacterCustomize_Face_v2/BW_Button_FocusMode)"',text)
 if m:cli('ui.click',ref=m.group(1))

LOOK_FEATURES=('haircolor','skin','makeup','eyes')  # Match All order after face and hairstyle
LOOK_READY={'haircolor','skin','makeup','eyes'}

def clear_photo_cache():
 """Local change: PhotoFace only ever READS your photos where they are. Its own working
 images (game screenshots, upright copies) and the remembered photo list live in CACHE
 and are deleted when the game closes, and at start-up after a crash. Calibration
 numbers (no images) are kept so later face fits stay fast."""
 for pattern in ('*.png','*.jpg','*.jpeg','*.webp','*.bmp','picker_*.json','selected-photos.json','*.writing'):
  for p in CACHE.glob(pattern):
   try:p.unlink()
   except OSError:pass
 try:write('selected_files','')
 except Exception:pass

def ensure_game_symmetry():
 """Local addition: switch on the editor's own Symmetry Mode checkbox if it is off."""
 text=cli('ui.get_tree');text=text if isinstance(text,str) else json.dumps(text)
 m=re.search(r'"ref":"([^"]*/BW_CheckBox_Symmetry)"[^{}]*?"state":\[([^\]]*)\]',text)
 if m and '"off"' in m.group(2):cli('ui.click',ref=m.group(1))

def game_running():
 """True while inZOI-Win64-Shipping.exe exists; errs on the side of True."""
 try:
  out=subprocess.run(['tasklist','/FI','IMAGENAME eq inZOI-Win64-Shipping.exe','/NH','/FO','CSV'],capture_output=True,text=True,timeout=10,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).stdout
  return 'inzoi-win64-shipping.exe' in out.lower()
 except Exception:return True

if __name__=='__main__':
 worker=Worker()
 if len(sys.argv)>1 and sys.argv[1] in ('--fit-photo','--fit-photos'):
  try:worker.select(sys.argv[2] if sys.argv[1]=='--fit-photo' else sys.argv[2:]);worker.fit()
  except Exception as e:status(str(e));raise
 else:worker.run()

