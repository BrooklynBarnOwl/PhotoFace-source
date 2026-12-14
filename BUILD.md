# Building PhotoFace 0.2.0-rc.1-compat2

The build produces the same folder and ZIP that is uploaded (`PhotoFace-0.2.0-rc.1-compat2.zip`).
Only one step compiles anything (CPython); everything else is copying, pinned downloads and hash checks.

## What is in this repository

| Path | Contents |
| --- | --- |
| `package/` | Everything in the release except the bundled Python runtime and Python packages: PhotoFace's own source (Python in `Runtime/`, Lua in `Scripts/` and `lua/`, JS/HTML in `ui/`), the installer/uninstaller/diagnostic scripts, the MediaPipe model files, licences and documentation. All of it is plain text except the model files, which are Google's published MediaPipe models (origin in `LEGAL/model-origin.json`, `LEGAL/hair-model-origin.json`). |
| `build/requirements.txt` | The 8 third-party Python packages, pinned to exact versions and wheel SHA-256 hashes. |
| `build/manifests/face-deps.sha256` | Every file shipped in `Runtime/face-deps`, with its hash. Test suites, examples and unused sub-packages from the wheels are not shipped. |
| `build/overlay/face-deps/` | The only third-party files that differ from the wheels: three documented patches (`mediapipe/__init__.py`, `mediapipe/tasks/python/__init__.py`, `google/protobuf/json_format.py`, see `package/LEGAL/MODIFICATIONS.txt`) and the `RECORD` files rewritten to list only the shipped files. |
| `build/manifests/python-runtime.sha256` | Every file shipped in `Python/` (a trimmed CPython 3.12.14 for Windows x64), with its hash. |
| `build/overlay/python/` | `WINDOWS-CRT-LICENSE.txt` (the only non-CPython file in `Python/`). |
| `build/release-SHA256SUMS.json` | The checksum list of the published release, used to check the build. |
| `build/build.py` | The build script. |

## Requirements

- Windows 10/11 x64
- Python 3.12 with pip (to run the build script and download the wheels)
- A CPython **3.12.14** Windows x64 build (see step 1). python.org publishes 3.12.14 as source only, so it has to be compiled.

## 1. Build CPython 3.12.14 (Windows x64)

Requires Visual Studio 2022 (or Build Tools) with the "Desktop development with C++" workload, and Git.

```powershell
git clone --branch v3.12.14 --depth 1 https://github.com/python/cpython.git
cd cpython
PCbuild\build.bat -e -p x64
PCbuild\amd64\python.exe PC\layout --source . --build PCbuild\amd64 --copy ..\cpython-3.12.14 --include-tcltk --include-tests
```

`PCbuild\build.bat -e` downloads CPython's own pinned external sources (OpenSSL, libffi, SQLite, Tcl/Tk, ...).
The resulting `..\cpython-3.12.14` folder is laid out like an installed Python (`python.exe`, `DLLs\`, `Lib\`, `tcl\`).
The build script only takes the files listed in `build/manifests/python-runtime.sha256` from it and reports any file that is missing.

## 2. Build the release

From the repository root:

```powershell
python build\build.py --cpython ..\cpython-3.12.14 --zip
```

This:

1. copies `package/` to `dist/PhotoFace-0.2.0-rc.1-compat2/`;
2. downloads the pinned wheels from PyPI (`--require-hashes`), installs them into a temporary folder, keeps only the files in `face-deps.sha256`, applies `build/overlay/face-deps`, and **fails unless every file's SHA-256 matches the release**;
3. copies the listed CPython runtime files and `build/overlay/python`;
4. writes `SHA256SUMS.json` and prints how many entries differ from the published release;
5. with `--zip`, writes `dist/PhotoFace-0.2.0-rc.1-compat2.zip`.

## Expected result

- `face-deps`: always byte-identical to the release (the wheels are pinned by hash).
- Everything from `package/`: byte-identical.
- `Python/`: the `.py`, `tcl` and text files match exactly for CPython 3.12.14; compiled `.exe/.dll/.pyd` files from your own compiler run will usually differ in bytes, and the script lists them. Supplying the release's own `Python` folder as `--cpython` reproduces the whole release byte-for-byte (4034 files), which is how this script was verified.

## Installing the result

Extract the ZIP and run `Install.cmd` (requires UE4SS for inZOI). `Install.ps1` verifies every file against `SHA256SUMS.json` before copying anything.
See `package/README.txt` for usage and `package/COMPAT-PATCH-NOTES.txt` / `package/COMPAT-PATCH.diff` for what this patch changes compared with the original 0.2.0-rc.1.
