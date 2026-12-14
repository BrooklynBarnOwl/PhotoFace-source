"""Local hair silhouette comparison; no identity or demographic classifier."""
from pathlib import Path
import numpy as np
from PIL import Image,ImageOps
import mediapipe as mp
from native_measurements import Analyzer
from model_bundle import load_model_bytes

SIZE=(64,80)

def load_image(path,game=False):
    im=ImageOps.exif_transpose(Image.open(path)).convert('RGB')
    if game:
        w,h=im.size;im=im.crop((int(w*.18),0,int(w*.82),h))
    im.thumbnail((1600,1600));return im

def normalize_mask(mask,origin,right,down,width):
    if not np.isfinite(width) or width<90:raise ValueError('Face too small for hair comparison')
    dx=2.1/SIZE[0];dy=3./SIZE[1];x0=-1.05+dx/2;y0=-1.3+dy/2
    transform=(width*right[0]*dx,width*down[0]*dy,origin[0]+width*(right[0]*x0+down[0]*y0),
               width*right[1]*dx,width*down[1]*dy,origin[1]+width*(right[1]*x0+down[1]*y0))
    source=Image.fromarray(np.asarray(mask,dtype=np.uint8)*255)
    return np.asarray(source.transform(SIZE,Image.Transform.AFFINE,transform,resample=Image.Resampling.BILINEAR),dtype=float)/255.

def distance(a,b):
    x=np.asarray(a['mask'],dtype=float);y=np.asarray(b['mask'],dtype=float)
    if x.shape!=(SIZE[1],SIZE[0]) or y.shape!=x.shape:raise ValueError('Hair descriptor layout mismatch')
    if not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)):raise ValueError('Invalid hair descriptor')
    total=float(x.sum()+y.sum())
    # Shape is independent of the current avatar's hair dye.
    return 0. if total<1e-8 else float(1.-2.*np.minimum(x,y).sum()/total)

def candidates(rows,meshes,gender,age='Adult'):
    mesh_rows={str(m.get('_row_name',m.get('iD',''))):m for m in meshes if not m.get('isLockedItem')}
    result=[]
    for row in rows:
        if row.get('hiddenFromUI') or row.get('isLockedItem'):continue
        if row.get('genderType') not in (gender,'Unisex','Both','None',''):continue
        if row.get('bodyAgeType') not in (age,'None',''):continue
        base=str(row.get('_row_name',row.get('iD','')))
        variants=[str(v) for v in row.get('variants',[]) if str(v) in mesh_rows]
        if not base or not variants:continue
        # One mesh per shape first; color variants are a separate stage.
        words=' '.join(str(x) for x in list(row.get('tags',[]) or [])+list(row.get('subCategories',[]) or [])+[base]).lower()
        length=next((n for n,k in ((2,'long'),(1,'medium'),(0,'short'),(-1,'bald')) if k in words),None)
        tied=any(k in words for k in ('ponytail','pigtail','twintail','twin_tail','bun','updo','braid'))
        result.append(dict(base_id=base,mesh_id=variants[0],asset_path=mesh_rows[variants[0]].get('mesh',''),tags=row.get('tags',[]),hair_type=row.get('hairType',''),length_class=length,tied=tied))
    return result

class HairAnalyzer:
    def __init__(self,model=None):
        model=Path(model or Path(__file__).with_name('models')/'hair_segmenter.tflite')
        self.faces=Analyzer()
        self.segmenter=mp.tasks.vision.ImageSegmenter.create_from_options(
            mp.tasks.vision.ImageSegmenterOptions(
                base_options=mp.tasks.BaseOptions(model_asset_buffer=load_model_bytes(model)),
                running_mode=mp.tasks.vision.RunningMode.IMAGE,
                output_category_mask=True,output_confidence_masks=False))
    def describe(self,path,game=False,frame_path=None):
        im=load_image(path,game);frame=load_image(frame_path or path,game)
        if frame.size!=im.size:raise ValueError('Face reference and hair image dimensions differ')
        result=self.faces.model.detect(mp.Image(image_format=mp.ImageFormat.SRGB,data=np.asarray(frame)))
        if len(result.face_landmarks)!=1:raise ValueError('One visible face is required for hair alignment')
        p=np.array([[v.x*im.width,v.y*im.height] for v in result.face_landmarks[0]])
        origin=(p[33]+p[263])/2;right=p[263]-p[33];right/=np.linalg.norm(right)
        down=np.array([-right[1],right[0]]);width=float(np.linalg.norm(p[454]-p[234]))
        segmentation=self.segmenter.segment(mp.Image(image_format=mp.ImageFormat.SRGB,data=np.asarray(im)))
        mask=np.squeeze(np.array(segmentation.category_mask.numpy_view(),copy=True))==1
        normalized=normalize_mask(mask,origin,right,down,width)
        pixels=np.asarray(im)[mask]
        color=np.median(pixels,axis=0)/255. if len(pixels) else np.zeros(3)
        return dict(mask=normalized,color_rgb=color,hair_fraction=float(mask.mean()),
                    face_width_pixels=width,alignment_origin=origin.tolist())
    def length(self,path,game=False):
        """Local addition: how far the hair falls, in face heights below the chin
        (negative = above the chin), and whether it hangs loose beside the face.
        `cropped` is True when the hair runs off the bottom of the picture (so it is at
        least that long)."""
        im=load_image(path,game);arr=np.asarray(im)
        result=self.faces.model.detect(mp.Image(image_format=mp.ImageFormat.SRGB,data=arr))
        if len(result.face_landmarks)!=1:raise ValueError('One visible face is required for hair length')
        p=np.array([[v.x*im.width,v.y*im.height] for v in result.face_landmarks[0]])
        segmentation=self.segmenter.segment(mp.Image(image_format=mp.ImageFormat.SRGB,data=arr))
        mask=np.squeeze(np.array(segmentation.category_mask.numpy_view(),copy=True))==1
        chin=p[152];top=p[10];H=float(np.linalg.norm(chin-top));W=float(np.linalg.norm(p[454]-p[234]))
        x0=int(max(0,min(p[:,0])-W*1.2));x1=int(min(im.width,max(p[:,0])+W*1.2))
        band=mask[:,x0:x1];rows=np.nonzero(band.sum(1)>max(3,W*.04))[0]
        if len(rows)==0:return dict(length=None,cropped=False,loose=False)
        bottom=float(rows.max());cropped=bottom>=im.height-3
        # loose: hair right beside the jaw/cheeks at chin height (tied hair leaves the sides bare)
        y=int(min(im.height-1,chin[1]));side=int(W*.25)
        lx=int(p[234][0]);rx=int(p[454][0])
        left=mask[max(0,y-side):y+1,max(0,lx-side):lx].mean() if lx>0 else 0
        right=mask[max(0,y-side):y+1,rx:min(im.width,rx+side)].mean() if rx<im.width else 0
        return dict(length=(bottom-chin[1])/max(H,1.),cropped=bool(cropped),loose=bool(max(left,right)>.35))
    def palette(self,path,game=False):
        """Local addition: the hair's base colour and its accent colours.
        Hair pixels are grouped into colour clusters (Lab). The base is the dominant dark
        cluster (what the hair is "overall", e.g. black), the accents are the other clearly
        coloured clusters (e.g. purple, blue). For each colour, `start` says where along the
        hair (0 = top of the head, 1 = lowest hair) it mostly begins, so dip-dye/ombre can be
        reproduced with the game's second colour, and `share` is its fraction of the hair."""
        from look_analysis import to_lab
        im=load_image(path,game)
        segmentation=self.segmenter.segment(mp.Image(image_format=mp.ImageFormat.SRGB,data=np.asarray(im)))
        mask=np.squeeze(np.array(segmentation.category_mask.numpy_view(),copy=True))==1
        ys,xs=np.nonzero(mask)
        if len(ys)<200:raise ValueError('Too little hair visible to read its colour')
        px=np.asarray(im)[ys,xs].astype(float)/255.
        lum=px@np.array([.2126,.7152,.0722]);keep=(lum>np.percentile(lum,3))&(lum<np.percentile(lum,98))  # no specular glints
        px,ys=px[keep],ys[keep]
        rng=np.random.default_rng(0);pick=rng.choice(len(px),min(len(px),6000),replace=False)
        lab=np.array([to_lab(c) for c in px[pick]]);pos=(ys[pick]-ys.min())/max(1,ys.max()-ys.min())
        k=4;centres=lab[np.argsort(lab[:,0])[np.linspace(0,len(lab)-1,k).astype(int)]].copy()
        for _ in range(25):
            lbl=np.argmin(((lab[:,None,:]-centres[None])**2).sum(2),1)
            for j in range(k):
                if (lbl==j).any():centres[j]=lab[lbl==j].mean(0)
        groups=[]
        for j in range(k):
            sel=lbl==j
            if sel.sum()<len(lab)*.04:continue
            rgb=np.median(px[pick][sel],axis=0);c=centres[j]
            groups.append(dict(rgb=rgb,lab=c,share=float(sel.mean()),chroma=float(np.hypot(c[1],c[2])),start=float(np.percentile(pos[sel],25))))
        # merge near-identical clusters (same colour split by lighting)
        merged=[]
        for g in sorted(groups,key=lambda g:-g['share']):
            for m in merged:
                if np.linalg.norm(m['lab']-g['lab'])<9:
                    w=m['share']+g['share'];m['rgb']=(m['rgb']*m['share']+g['rgb']*g['share'])/w;m['share']=w;break
            else:merged.append(g)
        dark=[g for g in merged if g['lab'][0]<35]
        base=max(dark,key=lambda g:g['share']) if dark and max(g['share'] for g in dark)>=.2 else max(merged,key=lambda g:g['share'])
        accents=[g for g in merged if g is not base and g['chroma']>14 and g['share']>=.08
                 and np.linalg.norm(g['lab']-base['lab'])>14]
        # one accent per hue family (a purple in light and in shade is still one purple)
        hue=lambda g:np.degrees(np.arctan2(g['lab'][2],g['lab'][1]))%360
        families=[]
        for a in sorted(accents,key=lambda g:-g['share']):
            for f in families:
                if min(abs(hue(a)-hue(f)),360-abs(hue(a)-hue(f)))<28:
                    w=f['share']+a['share']
                    f['rgb']=(f['rgb']*f['share']+a['rgb']*a['share'])/w
                    f['start']=(f['start']*f['share']+a['start']*a['share'])/w
                    f['chroma']=max(f['chroma'],a['chroma']);f['share']=w;break
            else:families.append(dict(a))
        accents=sorted(families,key=lambda g:-g['share'])
        out=lambda g:dict(rgb=[float(x) for x in g['rgb']],share=round(g['share'],3),start=round(g['start'],3),chroma=round(g['chroma'],1))
        return dict(base=out(base),accents=[out(a) for a in accents])
    def close(self):
        self.segmenter.close();self.faces.model.close()
