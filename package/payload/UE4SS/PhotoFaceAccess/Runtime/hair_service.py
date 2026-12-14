"""Transactional selection of existing game hairstyles from local photographs."""
from pathlib import Path
import json,re,time
from hair_matching import HairAnalyzer,candidates,distance

STATE_KEYS=('face_vector','face_context','face_actor_path','face_base_head','face_skin_id','face_skinny_ratio','hair_base_id','hair_mesh_id','hair_material_signature')
FACE_KEYS=tuple(k for k in STATE_KEYS if k not in ('hair_base_id','hair_mesh_id','hair_material_signature'))

def material_parameters(signature):
    rows=[row.split('=',1) for row in signature.split(';') if row]
    if any(len(row)!=2 for row in rows) or len({row[0] for row in rows})!=len(rows):raise ValueError('Invalid hair material signature')
    return dict(rows)

def original_materials_preserved(original,current):
    before=material_parameters(original);after=material_parameters(current)
    return all(after.get(key)==value for key,value in before.items())

def decode(value):
    while isinstance(value,list) and len(value)==1 and isinstance(value[0],str):value=json.loads(value[0])
    if not isinstance(value,list):raise ValueError('Unsupported game hairstyle catalogue')
    return value

def fit_hair(worker,*,call,read,write,cache,emit,apply=True,max_candidates=None,analyzer_factory=HairAnalyzer):
    if not worker.views:raise ValueError('Сначала выбери фотографию.')
    if call('game_get_state').get('phase')!='character_customize':raise ValueError('Open Create a Zoi before fitting hair.')
    worker.command('snapshot')
    if read('hair_api_version')!='1':raise RuntimeError('PhotoFace hair bridge is missing. Install the matching native script.')
    original={key:read(key) for key in STATE_KEYS}
    context=original['face_context'].split(':')
    gender={'3':'Male','2':'Female'}.get(context[0])
    if gender is None or len(context)!=2 or context[1]!='2':raise ValueError('Hair fitting currently supports adult male and female game characters.')
    rows=decode(call('data_table_get_all',Alias='AppearanceHair'));meshes=decode(call('data_table_get_all',Alias='AppearanceHairMesh'))
    options=[c for c in candidates(rows,meshes,gender) if all(re.fullmatch(r'[A-Za-z0-9_]{1,96}',c[k]) for k in ('base_id','mesh_id'))]
    if max_candidates is not None:options=options[:max_candidates]
    # Local change: the game's catalogue grew past the original 256 cap (270 female styles).
    if not options or len(options)>512:raise ValueError('No supported compatible hairstyle catalogue is available.')
    write('hair_candidate_allowlist',';'.join(c['base_id']+'|'+c['mesh_id'] for c in options))
    analyzer=None;committed=False;started=time.monotonic();ranking=[];session_tag=str(time.time_ns())
    def snapshot():
        worker.command('snapshot');return {key:read(key) for key in STATE_KEYS}
    def unchanged(keys=STATE_KEYS):
        current=snapshot();changed=[key for key in keys if current[key]!=original[key]]
        if changed:raise RuntimeError('Appearance restoration check failed: '+', '.join(changed))
    # Local change (photosensitivity): the scans step straight from one candidate to the next in one
    # session instead of putting the original hair back between candidates (which flashed);
    # the original is restored, and checked, once when the scan ends.
    trial={'open':False}
    def end_trial():
        if not trial['open']:return
        trial['open']=False;worker.command('hair_end');unchanged()
    def begin_trial(choice,keep=False):
        if trial['open'] and not keep:end_trial()
        if not trial['open']:worker.command('hair_begin');trial['open']=True
        write('hair_candidate_base',choice['base_id']);write('hair_candidate_mesh',choice['mesh_id']);worker.command('hair_try');time.sleep(.65)
    def scores_at(choice,indices):
        values=[]
        for i in indices:
            worker.check_cancel();worker.view(angles[i]);time.sleep(.35)
            image=worker.image_capture('hair_'+choice['mesh_id']+'_view'+str(i)+'_'+str(time.time_ns()))
            descriptor=analyzer.describe(image,game=True,frame_path=references[i])
            values.append(distance(targets[i],descriptor)+length_penalty(image,choice))
        return values
    def save_report(report):
        try:
            path=Path(cache)/'last-hair-fit.json';temp=path.with_suffix('.writing');temp.write_text(json.dumps(report,indent=2),encoding='utf8');temp.replace(path)
        except OSError:pass
    try:
        emit('hair_checking',{},True)
        analyzer=analyzer_factory();worker.prepare_views()
        angles=list(worker.view_angles) if worker.view_angles else [0.]  # local change: also a single turned photo
        if len(angles)!=len(worker.views):raise RuntimeError('Hair camera views are not aligned.')
        targets=[analyzer.describe(view['path']) for view in worker.views];references=[];baseline=[]
        # Local change: hair length and loose-vs-tied count too (the outline near the face alone
        # cannot tell long loose hair from pigtails). Styles two length classes away are skipped.
        try:photo_len=analyzer.length(worker.views[0]['path'])
        except Exception:photo_len=None
        if photo_len and photo_len['length'] is not None:
            pc=2 if photo_len['length']>.95 else 1 if photo_len['length']>.15 else 0
            near=[c for c in options if c.get('length_class') is None or abs(c['length_class']-pc)<2]
            if len(near)>=10:options[:]=near
        def length_penalty(image,choice=None):
            if not photo_len or photo_len['length'] is None:return 0.
            try:got=analyzer.length(image,game=True)
            except Exception:return 0.
            if got['length'] is None:return 0.
            d=got['length']-photo_len['length']
            if (got['cropped'] and d<0) or (photo_len['cropped'] and d>0):d=0.
            p=.12*max(0.,abs(d)-.15)
            if choice and choice.get('tied') and photo_len['loose'] and photo_len['length']>.3:p+=.04
            return p
        for i,angle in enumerate(angles):
            worker.view(angle);time.sleep(.35)
            _,meta,reference=worker.raw_capture('hair_reference_'+session_tag+'_'+str(i),False)
            if meta['face_width_pixels']<220:raise ValueError('Open Face / Focus Mode before fitting hair.')
            references.append(reference)
            image=worker.image_capture('hair_original_'+session_tag+'_view'+str(i))
            baseline.append(distance(targets[i],analyzer.describe(image,game=True,frame_path=reference))+length_penalty(image))
        for i,choice in enumerate(options):
            worker.check_cancel();emit('hair_scanning',dict(current=i+1,total=len(options)),True)
            try:begin_trial(choice,keep=True);score=scores_at(choice,[0])[0]
            except BaseException:end_trial();raise
            ranking.append(dict(base_id=choice['base_id'],mesh_id=choice['mesh_id'],front_score=score,tied=choice.get('tied',False)))
        finalists=sorted(ranking,key=lambda c:c['front_score'])[:5]
        for choice in finalists:
            worker.check_cancel();emit('hair_checking',{},True)
            try:begin_trial(choice,keep=True);choice['per_view_scores']=scores_at(choice,range(len(angles)))
            except BaseException:end_trial();raise
            choice['mean_score']=sum(choice['per_view_scores'])/len(angles)
        end_trial()
        finalists.sort(key=lambda c:c['mean_score']);baseline_mean=sum(baseline)/len(baseline)
        selected=None;confirmations=[];selected_material=None
        for choice in finalists:
            if choice['mean_score']>=baseline_mean-.01 or any(a>b+.03 for a,b in zip(choice['per_view_scores'],baseline)):continue
            worker.check_cancel();begin_trial(choice)
            try:
                candidate_material=snapshot()['hair_material_signature']
                if not original_materials_preserved(original['hair_material_signature'],candidate_material):raise RuntimeError('Original hair colors changed during trial')
                first=scores_at(choice,range(len(angles)));second=scores_at(choice,range(len(angles)))
                confirmed=(all(sum(v)/len(v)<baseline_mean-.01 and all(a<=b+.03 for a,b in zip(v,baseline)) for v in (first,second))
                           and max(abs(a-b) for a,b in zip(first,second))<.03)
                confirmations.append(dict(mesh_id=choice['mesh_id'],scores=[first,second],accepted=confirmed))
                if confirmed:
                    unchanged(FACE_KEYS)
                    current=snapshot()
                    if current['hair_material_signature']!=candidate_material:raise RuntimeError('Hairstyle material changed during confirmation')
                    if current['hair_base_id']!=choice['base_id'] or current['hair_mesh_id']!=choice['mesh_id']:raise RuntimeError('Hairstyle changed before confirmation.')
                    selected=choice;selected_material=candidate_material
                    if apply:worker.command('hair_commit');committed=True
                    break
            finally:
                if not committed:end_trial()
        # Local change: nothing passed the strict check, so apply the closest style anyway
        # (the user reviews it). If even that cannot be applied, the original hair stays.
        closest=False;fallback_error=None
        if selected is None and apply and finalists:
            choice=finalists[0]
            worker.check_cancel();begin_trial(choice)
            try:
                candidate_material=snapshot()['hair_material_signature']
                if not original_materials_preserved(original['hair_material_signature'],candidate_material):raise RuntimeError('Original hair colors changed during trial')
                unchanged(FACE_KEYS);current=snapshot()
                if current['hair_base_id']!=choice['base_id'] or current['hair_mesh_id']!=choice['mesh_id']:raise RuntimeError('Hairstyle changed before confirmation.')
                worker.command('hair_commit');committed=True;closest=True
                selected=choice;selected_material=candidate_material
            except InterruptedError:raise
            except Exception as e:fallback_error=str(e)
            finally:
                if not committed:end_trial()
        report=dict(mode='local_game_hairstyle_selection',styles_scored=len(ranking),views=len(angles),baseline_scores=baseline,baseline_mean=baseline_mean,ranking=finalists,confirmations=confirmations,selected=selected,applied=committed,seconds=round(time.monotonic()-started,3),validation_only=not apply)
        report['original_material_parameters_preserved']=selected_material is None or original_materials_preserved(original['hair_material_signature'],selected_material)
        report['added_style_material_parameters']=sorted(set(material_parameters(selected_material or ''))-set(material_parameters(original['hair_material_signature'])))
        report['closest']=closest;report['fallback_error']=fallback_error
        save_report(report);emit('hair_closest' if closest else 'hair_applied' if committed else 'hair_unchanged',{},False)
        return report
    except InterruptedError:
        emit('hair_restored',{},False)
        return dict(cancelled=True,applied=False)
    finally:
        try:
            if not committed:end_trial()
            else:
                unchanged(FACE_KEYS)
                if snapshot()['hair_material_signature']!=selected_material:raise RuntimeError('Committed hairstyle material verification failed')
        finally:
            try:worker.view(0)
            finally:
                write('photo_busy','0')
                if analyzer is not None:analyzer.close()
