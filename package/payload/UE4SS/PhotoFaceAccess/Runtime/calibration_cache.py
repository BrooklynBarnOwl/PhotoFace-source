"""Strict, fail-closed validation for local rendered-face derivatives."""
import hashlib
import zipfile
from pathlib import Path
import numpy as np

SCHEMA = 'photoface-render-jacobian-v1'
RESULT_SCHEMA = 'photoface-rendered-result-v1'

def fingerprint(paths):
    digest = hashlib.sha256(SCHEMA.encode())
    for path in paths:
        path = Path(path)
        digest.update(str(path).encode('utf-8'))
        digest.update(path.read_bytes())
    return digest.hexdigest()

def load_columns(path, *, signature, head, context, skin, slim, anchor,
                 baseline, yaws, groups, baseline_limit=.002, allow_prefix=False):
    """Old, malformed, stale and nonfinite archives all become cache misses."""
    try:
        with np.load(path, allow_pickle=False) as saved:
            if str(saved['signature']) != signature or str(saved['schema']) != SCHEMA:
                return {}
            if any(str(saved[key]) != value for key, value in
                   [('base_head', head), ('context', context), ('skin_id', skin)]):
                return {}
            a = np.asarray(saved['original'], dtype=float)
            b = np.asarray(saved['baseline'], dtype=float)
            y = np.asarray(saved['view_yaws'], dtype=float)
            matrix = np.asarray(saved['jacobian'], dtype=float)
            raw_groups = np.asarray(saved['groups'])
            fullness = float(saved['face_skinny_ratio'])
            if not all(np.all(np.isfinite(v)) for v in (a,b,y,matrix,fullness)):
                return {}
            if (a.shape != anchor.shape or y.ndim != 1 or y.size == 0
                    or baseline.shape != (172*yaws.size,)
                    or b.shape != (172*y.size,)):
                return {}
            if y.size > yaws.size or (not allow_prefix and y.shape != yaws.shape):
                return {}
            comparison_baseline = baseline[:b.size]
            comparison_yaws = yaws[:y.size]
            if raw_groups.ndim != 2 or not np.issubdtype(raw_groups.dtype, np.integer):
                return {}
            keys = [tuple(int(i) for i in row) for row in raw_groups]
            allowed = {tuple(g) for _, g in groups}
            if len(set(keys)) != len(keys) or any(k not in allowed for k in keys):
                return {}
            if matrix.shape != (b.size, len(keys)) or not keys:
                return {}
            if (abs(fullness-slim) > 1e-6 or np.max(abs(a-anchor)) > 1e-6
                    or np.max(abs(y-comparison_yaws)) > .15
                    or np.sqrt(np.mean((b-comparison_baseline)**2)) >= baseline_limit):
                return {}
            norms = np.linalg.norm(matrix, axis=0)
            if np.any((norms <= .002) | (norms >= 3)):
                return {}
            return {key: matrix[:, i].copy() for i, key in enumerate(keys)}
    except (OSError, ValueError, KeyError, TypeError, EOFError, zipfile.BadZipFile):
        return {}

def probe_matches(actual, baseline, predicted, step):
    """Check derivative response in rendered features before accepting reuse."""
    observed = np.asarray(actual) - baseline
    expected = np.asarray(predicted) * step
    return bool(observed.shape == expected.shape and np.all(np.isfinite(observed))
                and np.sqrt(np.mean((observed-expected)**2)) < .002)

def load_anchor(path, *, signature, head, context, skin, original, original_slim,
                target, yaws, groups):
    """Recover a previous seed only for the same input; caller must render it."""
    try:
        with np.load(path, allow_pickle=False) as z:
            inputs=np.asarray(z['input_original'],dtype=float)
            anchor=np.asarray(z['original'],dtype=float)
            baseline=np.asarray(z['baseline'],dtype=float)
            saved_target=np.asarray(z['target'],dtype=float)
            slim=float(z['face_skinny_ratio'])
            input_slim=float(z['input_face_skinny_ratio'])
            if (inputs.shape!=original.shape or anchor.shape!=original.shape or not np.all(np.isfinite(inputs))
                    or np.max(abs(inputs-original))>=1e-6
                    or saved_target.shape!=target.shape or not np.array_equal(saved_target,target)
                    or not np.isfinite(input_slim) or original_slim is None
                    or abs(input_slim-original_slim)>=1e-6
                    or not np.isfinite(slim) or not 0<=slim<=1
                    or not np.all(np.isfinite(anchor)) or np.any(abs(anchor)>1)):
                return None
        columns=load_columns(path,signature=signature,head=head,context=context,skin=skin,
                             slim=slim,anchor=anchor,baseline=baseline,yaws=yaws,groups=groups)
        if not columns:return None
        return dict(anchor=anchor.copy(),baseline=baseline.copy(),slim=slim)
    except (OSError,ValueError,KeyError,TypeError,EOFError,zipfile.BadZipFile):
        return None

def load_result(path, *, signature, head, context, skin, original, original_slim,
                target, yaws):
    """Only controls are reused; saved visual measurements are never trusted."""
    try:
        with np.load(path,allow_pickle=False) as z:
            if str(z['schema'])!=RESULT_SCHEMA or str(z['signature'])!=signature:return None
            if any(str(z[k])!=v for k,v in [('head',head),('context',context),('skin',skin)]):return None
            inputs=np.asarray(z['original'],dtype=float);vector=np.asarray(z['vector'],dtype=float)
            saved_target=np.asarray(z['target'],dtype=float);saved_yaws=np.asarray(z['yaws'],dtype=float)
            input_slim=float(z['original_slim']);slim=float(z['slim'])
            if original_slim is None or inputs.shape!=(245,) or vector.shape!=(245,):return None
            if inputs.shape!=original.shape or saved_target.shape!=target.shape or saved_yaws.shape!=yaws.shape:return None
            if not all(np.all(np.isfinite(a)) for a in (inputs,vector,saved_target,saved_yaws,input_slim,slim)):return None
            if np.any(abs(vector)>1) or not 0<=slim<=1:return None
            if (np.max(abs(inputs-original))>=1e-6 or abs(input_slim-original_slim)>=1e-6
                    or not np.array_equal(saved_target,target)
                    or np.max(abs(saved_yaws-yaws),initial=0)>=.15):return None
            return dict(vector=vector.copy(),slim=slim)
    except (OSError,ValueError,KeyError,TypeError,EOFError,zipfile.BadZipFile):return None

def save_result(path, *, signature, head, context, skin, original, original_slim,
                target, yaws, vector, slim):
    """A failed optional cache write must not turn a successful fit into an error."""
    if original_slim is None or slim is None:return False
    path=Path(path);temp=path.with_name(path.stem+'-writing.npz')
    try:
        np.savez(temp,schema=RESULT_SCHEMA,signature=signature,head=head,context=context,
                 skin=skin,original=original,original_slim=original_slim,target=target,
                 yaws=yaws,vector=vector,slim=slim)
        temp.replace(path);return True
    except OSError:return False
