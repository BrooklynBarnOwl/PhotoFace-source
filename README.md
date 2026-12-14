# PhotoFace for inZOI: 0.2.0-rc.1 community patch 2

PhotoFace matches an inZOI character's face, hairstyle, hair colour, skin, eyes, brows and makeup to one or more photos, inside Character Studio. Everything runs locally: the helper only talks to the game's own local API on `127.0.0.1:11212` and makes no other network connections. Photos are only read, never moved or deleted.

This repository is the full source of the release ZIP and the instructions to rebuild it.

- **Build instructions:** [BUILD.md](BUILD.md)
- **What changed in this patch:** [package/COMPAT-PATCH-NOTES.txt](package/COMPAT-PATCH-NOTES.txt) and the full diff against the original release, [package/COMPAT-PATCH.diff](package/COMPAT-PATCH.diff)
- **Usage:** [package/README.txt](package/README.txt)
- **Licences and permissions:** [package/PHOTOFACE-PERMISSIONS.txt](package/PHOTOFACE-PERMISSIONS.txt), [package/THIRD-PARTY-NOTICES.txt](package/THIRD-PARTY-NOTICES.txt), [package/DEPENDENCIES.json](package/DEPENDENCIES.json), [package/LEGAL/](package/LEGAL)

## Source layout

| Path | Language | Role |
| --- | --- | --- |
| `package/payload/UE4SS/PhotoFaceAccess/Runtime/*.py` | Python | Photo analysis and the matching logic (local helper process) |
| `package/payload/UE4SS/PhotoFaceAccess/Scripts/*.lua` | Lua (UE4SS) | Starts the helper, panel input, hair hiding during measurement, camera/pose control |
| `package/payload/Native/PhotoFace_9CYVRD/lua/` | Lua (game mod) | Bridge that applies face, hair and look edits through the game's character API |
| `package/payload/Native/PhotoFace_9CYVRD/ui/FaceProbe/` | JS/HTML | The in-game PhotoFace panel |
| `package/*.ps1`, `*.cmd` | PowerShell | Install / Uninstall / Diagnose |

PhotoFace has no compiled code of its own. The bundled binaries are an unmodified CPython 3.12.14 runtime, pinned PyPI wheels (MediaPipe, NumPy, SciPy, Pillow, protobuf, absl-py, attrs, flatbuffers) and Google's published MediaPipe models; see [BUILD.md](BUILD.md).
