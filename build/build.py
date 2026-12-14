"""Build the PhotoFace release folder (and optionally its ZIP) from this repository.

Usage (Windows x64, Python 3.12 with pip):
    python build\\build.py --cpython <folder with a Windows CPython 3.12.14 install layout> [--zip]

Steps:
 1. Copy package/ (PhotoFace's own source, installer scripts, models, licences).
 2. Download the pinned wheels from PyPI (hash-checked, see build/requirements.txt),
    install them into a temporary folder, keep only the files listed in
    build/manifests/face-deps.sha256, apply build/overlay/face-deps (three documented
    patches + rewritten RECORD files), and check every file's SHA-256.
 3. Copy the CPython runtime files listed in build/manifests/python-runtime.sha256
    from --cpython, plus build/overlay/python.
 4. Write SHA256SUMS.json and compare it with the released one.
"""
import argparse, hashlib, json, os, shutil, subprocess, sys, tempfile, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NAME = "PhotoFace-0.2.0-rc.1-compat2"
PY = "payload/UE4SS/PhotoFaceAccess/Python"
DEPS = "payload/UE4SS/PhotoFaceAccess/Runtime/face-deps"


def sha(path):
    d = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            d.update(chunk)
    return d.hexdigest()


def manifest(name):
    out = {}
    with open(os.path.join(HERE, "manifests", name), encoding="utf-8") as f:
        for line in f:
            if line.strip():
                digest, rel = line.rstrip("\n").split("  ", 1)
                out[rel] = digest
    return out


def copy_overlay(src_root, dst_root):
    for d, _, fs in os.walk(src_root):
        for f in fs:
            src = os.path.join(d, f)
            dst = os.path.join(dst_root, os.path.relpath(src, src_root))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)


def build_face_deps(out):
    target = os.path.join(out, DEPS)
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--no-deps", "--no-compile",
                               "--only-binary=:all:", "--platform", "win_amd64", "--python-version", "3.12",
                               "--implementation", "cp", "--require-hashes", "--target", tmp,
                               "-r", os.path.join(HERE, "requirements.txt")])
        wanted = manifest("face-deps.sha256")
        for rel in wanted:
            src = os.path.join(tmp, rel)
            if os.path.exists(src):
                dst = os.path.join(target, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
    copy_overlay(os.path.join(HERE, "overlay", "face-deps"), target)
    bad = [rel for rel, digest in wanted.items()
           if not os.path.exists(os.path.join(target, rel)) or sha(os.path.join(target, rel)) != digest]
    if bad:
        raise SystemExit("face-deps do not match the manifest:\n  " + "\n  ".join(bad[:50]))
    print(f"face-deps: {len(wanted)} files, all hashes match the release")


def build_python(out, cpython):
    target = os.path.join(out, PY)
    wanted = manifest("python-runtime.sha256")
    overlay = os.path.join(HERE, "overlay", "python")
    own = {os.path.relpath(os.path.join(d, f), overlay).replace("\\", "/")
           for d, _, fs in os.walk(overlay) for f in fs}
    missing, differ = [], []
    for rel, digest in wanted.items():
        if rel in own:
            continue
        src = os.path.join(cpython, rel)
        if not os.path.exists(src):
            missing.append(rel)
            continue
        dst = os.path.join(target, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        if sha(dst) != digest:
            differ.append(rel)
    if missing:
        raise SystemExit("files missing from --cpython:\n  " + "\n  ".join(missing[:50]))
    copy_overlay(overlay, target)
    print(f"python runtime: {len(wanted)} files copied; {len(differ)} differ byte-for-byte from the release")
    if differ:
        print("  (expected for compiled .exe/.dll/.pyd from a different compiler run;"
              " .py files differing means a different CPython version)")
        for rel in differ[:20]:
            print("   ", rel)


def write_sums(out):
    sums = {}
    for d, _, fs in os.walk(out):
        for f in fs:
            rel = os.path.relpath(os.path.join(d, f), out).replace("\\", "/")
            # the patch notes/diff are documentation added beside the original release
            # and were never part of its checksum list
            if rel not in ("SHA256SUMS.json", "COMPAT-PATCH-NOTES.txt", "COMPAT-PATCH.diff"):
                sums[rel] = sha(os.path.join(d, f))
    sums = dict(sorted(sums.items(), key=lambda kv: kv[0].lower()))
    with open(os.path.join(out, "SHA256SUMS.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(sums, indent=2) + "\n")
    with open(os.path.join(HERE, "release-SHA256SUMS.json"), encoding="utf-8") as f:
        released = json.load(f)
    differ = sorted(k for k in set(sums) | set(released) if sums.get(k) != released.get(k))
    print(f"SHA256SUMS.json: {len(sums)} files; {len(differ)} differ from the published release")
    for rel in differ[:20]:
        print("   ", rel)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cpython", required=True, help="folder laid out like a Windows CPython 3.12.14 install")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist", NAME))
    ap.add_argument("--zip", action="store_true")
    a = ap.parse_args()
    if sys.version_info[:2] != (3, 12):
        raise SystemExit("run this script with Python 3.12")
    if os.path.exists(a.out):
        shutil.rmtree(a.out)
    shutil.copytree(os.path.join(ROOT, "package"), a.out)
    build_face_deps(a.out)
    build_python(a.out, a.cpython)
    write_sums(a.out)
    if a.zip:
        zp = a.out + ".zip"
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for d, _, fs in os.walk(a.out):
                for f in fs:
                    p = os.path.join(d, f)
                    z.write(p, os.path.join(NAME, os.path.relpath(p, a.out)).replace("\\", "/"))
        print("zip:", zp)


if __name__ == "__main__":
    main()
