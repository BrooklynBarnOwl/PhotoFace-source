# PhotoFace for inZOI

Match your Zoi to a photo, inside Character Studio: face shape, hairstyle, hair colour, skin, eyes, brows and makeup.

### [⬇ Download PhotoFace-0.2.0-rc.1-compat2.zip](https://github.com/BrooklynBarnOwl/PhotoFace-source/releases/download/v0.2.0-rc.1-compat2/PhotoFace-0.2.0-rc.1-compat2.zip)

About 102 MB, Windows x64, Steam version of inZOI. Use this link, not the green **Code** button: that one downloads the source, which can't be installed directly.

![The PhotoFace panel while it is matching a hairstyle](docs/panel.png)

*The PhotoFace panel during a hairstyle match. The character is covered while styles are tried, so nothing flashes on screen.*

## Install

1. Install [UE4SS Packaged for inZOI](https://www.nexusmods.com/inzoi/mods/243).
2. Close inZOI.
3. If you already have PhotoFace, run `Uninstall.cmd` from your installed copy first.
4. Extract the **whole** ZIP to a normal folder, then run `Install.cmd`.

The installer checks every file against `SHA256SUMS.json` before it copies anything. To remove the mod, run `Uninstall.cmd`. If something isn't working, run `Diagnose.cmd` while the game is open.

## Use

1. Open Character Studio and go to the **Face** tab. The PhotoFace icon only appears there.
2. Click **Load 1+ photos**. A clear front view works; three or more angles work better. Use a neutral expression, no glasses and even lighting.
3. Use the individual **Match** buttons, or **Match All**. Each feature has its own **Undo**.

Don't move the camera or change the character while it works. Some steps take several minutes. Save your character separately before you experiment.

## What's new in this patch

- Works with the current inZOI build again, and no longer hangs on the main menu or when the game closes.
- New matching for hair colour, skin, makeup, eye colour, eyebrows and facial hair, plus **Find best preset** and **Match All**.
- Installed modded hairstyles and makeup are included in the search.
- The character stays covered during matching to prevent flashing.
- If one step fails, Match All skips it, carries on, and tells you at the end.

Full notes: [COMPAT-PATCH-NOTES.txt](package/COMPAT-PATCH-NOTES.txt). Every line changed from the original: [COMPAT-PATCH.diff](package/COMPAT-PATCH.diff).

## Known limits

- This is a release candidate. Each feature was tested on its own in the game, but Match All has not been tested start to finish with every fix together.
- It has not been tested on a second PC.
- Results are approximate. Ears and full side profiles are not matched.

## Privacy

Photos are processed on your PC and are never uploaded, moved or deleted. PhotoFace's code only connects to the game's own local address, `127.0.0.1:11212`. Temporary images are kept in `%LOCALAPPDATA%\PhotoFace\cache` and cleared when the game closes.

## Verify the download

SHA-256 of the ZIP:

```
9f94ab77ccc0bf026896bfc077508d797485f80244fe92971393983be7b9ce2f
```

## Source and building

This repository holds the full source of the ZIP. See [BUILD.md](BUILD.md) to rebuild it.

| Path | Language | Role |
| --- | --- | --- |
| `package/payload/UE4SS/PhotoFaceAccess/Runtime/*.py` | Python | Photo analysis and matching |
| `package/payload/UE4SS/PhotoFaceAccess/Scripts/*.lua` | Lua (UE4SS) | Starts the helper, panel input, hair hiding, camera and pose |
| `package/payload/Native/PhotoFace_9CYVRD/lua/` | Lua (game mod) | Applies edits through the game's character API |
| `package/payload/Native/PhotoFace_9CYVRD/ui/FaceProbe/` | JS/HTML | The in-game panel |
| `package/*.ps1`, `*.cmd` | PowerShell | Install, uninstall, diagnose |

PhotoFace has no compiled code of its own. The ZIP bundles a trimmed CPython 3.12.14, Python packages from PyPI and Google's MediaPipe models. Three package files carry small patches, listed in [MODIFICATIONS.txt](package/LEGAL/MODIFICATIONS.txt).

## Credits and permissions

This is an unofficial community port of PhotoFace 0.2.0-rc.1. It is not published or endorsed by the original author. All credit for the original mod goes to them; this port only adds the changes listed above.

**If you are the original author** and want this taken down or changed, open an [issue](https://github.com/BrooklynBarnOwl/PhotoFace-source/issues) and it will be done.

Please read [PHOTOFACE-PERMISSIONS.txt](package/PHOTOFACE-PERMISSIONS.txt) before you reupload or modify it. Third-party licences are in [THIRD-PARTY-NOTICES.txt](package/THIRD-PARTY-NOTICES.txt) and [LEGAL](package/LEGAL).
