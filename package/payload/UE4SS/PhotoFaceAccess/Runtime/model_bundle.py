"""Reassemble a model's openly unpacked associated files in memory."""
from pathlib import Path
import io,json,hashlib,zipfile

def load_model_bytes(path):
    path=Path(path);raw=path.read_bytes();manifest=path.with_suffix('.metadata.json')
    if not manifest.exists():return raw
    data=json.loads(manifest.read_text(encoding='utf8'))
    if hashlib.sha256(raw).hexdigest()!=data['graph_sha256']:raise ValueError('Hair model graph checksum mismatch')
    buffer=io.BytesIO(raw)
    with zipfile.ZipFile(buffer,'a') as archive:
        for item in data['associated_files']:
            name=item['name'];source=item['source']
            if Path(name).name!=name or Path(source).name!=source:raise ValueError('Unsafe model metadata path')
            content=(path.parent/source).read_bytes()
            if hashlib.sha256(content).hexdigest()!=item['sha256']:raise ValueError('Hair model labels checksum mismatch')
            info=zipfile.ZipInfo(name,tuple(item['date_time']))
            for field in ('compress_type','create_system','create_version','extract_version','external_attr','internal_attr'):
                setattr(info,field,item[field])
            archive.writestr(info,content)
    result=buffer.getvalue()
    if hashlib.sha256(result).hexdigest()!=data['original_sha256']:raise ValueError('Hair model reconstruction checksum mismatch')
    return result
