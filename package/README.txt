PhotoFace 0.2.0-rc.1 — integrated release candidate

WINDOWS X64 / STEAM INZOI
Install UE4SS Packaged for inZOI separately: https://www.nexusmods.com/inzoi/mods/243
The game must expose its compatible local API on 127.0.0.1:11212.
No Codex, system Python, Blender or ModKit is required to use this package.

INSTALLATION / UPDATE
Close inZOI. For an existing installation, use its installed Uninstall.cmd first;
this preserves backups and prevents obsolete Lua scripts from being left behind.
Extract the entire main ZIP to a writable folder, then run Install.cmd.
Do not merge the new native mod folder over an old development installation.
The installer detects Documents/OneDrive, refuses existing installations, verifies
payload hashes, and preserves incomplete installations after a failure.

USE
Open Character Studio / Create a Zoi, then Face / Focus Mode.
Open the PhotoFace button. Choose clear front and moderate left/right photographs,
with neutral expressions and an unobscured face. PhotoFace processes them locally.
Match Face changes editable game face controls; Undo Face restores that face edit.
Match Hairstyle scans compatible existing game styles, compares a shortlist across
the selected views, and requires two fresh confirmations before applying a change.
Undo Hairstyle restores the preceding hairstyle. Either Undo button can cancel a
running match. Do not change the character or camera during processing.
Save a separate character before experimenting. Do not press Finish/Save until
you have reviewed the result yourself.

NEW IN THIS CANDIDATE
- Namespaced native object loader and correct boot-callback watchdog signature.
- Automatic current-game parameter-map export on a clean installation.
- Render-only hair isolation for face measurements, with automatic restoration.
- Reuse of a previous accepted result only after fresh render checks.
- Existing hairstyle matching, apply, undo, error recovery and a game-side timeout.
- Hairstyle controls and progress text in all 15 UI languages.
- Bounded baseline observation retries; the same stability threshold and final
  geometric/per-view acceptance checks remain in force.

LIMITS
Approximate geometry and hair silhouette matching; no exact-identity or 90% likeness
claim. Hair matching currently supports adult male/female game characters. Hair color
and base-head/preset selection are not automatic. Stock heads and skin are required.
Face animation, hats or accessories can prevent reliable matching; a refused fit
must preserve the original controls. A first face calibration can take many minutes.
Vortex one-click installation and independent-PC fitting are not yet verified.
See RELEASE-VERIFICATION.json and the accompanying test report for measured scope.

PRIVACY / SOURCES
No photo upload, analytics or automatic update feature is included. The client uses
loopback HTTP, bypasses proxies and refuses redirects. Original photos are unchanged.
Private photo paths, measurements, screenshots and errors may be stored under
%LOCALAPPDATA%/PhotoFace/cache. Inspect diagnostics before sharing them.
No developer photos, private face presets or game assets are bundled.
Read THIRD-PARTY-NOTICES.txt, PHOTOFACE-PERMISSIONS.txt, DEPENDENCIES.json and LEGAL.
The unchanged mathematical-component source companion remains
PhotoFace-0.1.1-sources.zip and must be retained separately alongside this binary.

РУССКИЙ
Закрой игру. Для обновления сначала запусти Uninstall.cmd прежней установки:
он сохранит резервные копии. Затем распакуй весь новый ZIP и запусти Install.cmd.
Не смешивай папки старой отладочной версии с новыми файлами.
В студии персонажей открой Лицо → Режим фокусировки и кнопку PhotoFace.
Выбери анфас и умеренные повороты в обе стороны. Подбор лица и причёски запускаются
отдельными кнопками; для каждого есть своя отмена. При подборе не двигай камеру
и не меняй персонажа. Фото обрабатываются локально, настройки остаются редактируемыми.
Исходное лицо/волосы восстанавливаются при отмене и проверенных сбоях.
Подбор цвета волос, головы и общего пресета ещё не автоматизирован.
Это кандидат релиза. Не подтверждай сохранение персонажа, пока сам не оценишь результат.
