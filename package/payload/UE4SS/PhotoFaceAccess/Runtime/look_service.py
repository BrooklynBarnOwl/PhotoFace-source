"""Local addition: Match/Undo for skin (tone, freckles, mole), makeup (lips, blush,
eyeliner), eye colour, hair colour (+ eyebrow colour) and eyebrow shape.

Every matcher works in a closed loop: measure a region on the photo, apply a
candidate in the game through the PhotoFace bridge, screenshot, measure the
same region on the character, and correct or pick the closest candidate.
Each feature runs inside a bridge session (begin/apply/commit, cancel on any
error), so its own Undo button can put back exactly what was there before."""
import json, time
import numpy as np
from look_analysis import Face, srgb_to_linear, delta_e, to_lab, hex_rgb, shape_distance, brow_distance

CHANNEL = {'R': '0', 'G': '1', 'B': '2'}


def fmt(lin):
    lin = np.clip(np.asarray(lin, float), 0, 1)
    return '%.4f,%.4f,%.4f,1' % tuple(lin[:3])


class _KeepOriginal(Exception):
    """Find best preset: no preset is clearly closer than the current face (it is restored)."""


class LookMatcher:
    def __init__(self, worker, call, read, write, status_key, cache):
        self.w, self.call, self.read, self.write, self.status_key, self.cache = worker, call, read, write, status_key, cache
        self._tables = {}
        self._photo = None
        self._notes = []  # local addition: things the final message should mention

    # --- plumbing ------------------------------------------------------------
    def table(self, alias):
        if alias not in self._tables:
            value = self.call('data_table_get_all', Alias=alias)
            while isinstance(value, list) and len(value) == 1 and isinstance(value[0], str):
                value = json.loads(value[0])
            if isinstance(value, str): value = json.loads(value[value.index('['):])
            self._tables[alias] = value
        return self._tables[alias]

    def photo(self):
        if self._photo is None:
            self._photo = Face(self.w.analyzer, self.w.views[0]['path'])  # most front-facing photo
        return self._photo

    def state(self):
        """Current look values as a dict of 'section.key' -> text (read-only dump)."""
        self.w.command('look_dump')
        out = {}
        for row in self.read('look_state').split('|'):
            if '=' in row:
                k, v = row.split('=', 1); out[k] = v
        return out

    def begin(self, feat): self.w.command('look_begin_' + feat)
    def commit(self, feat): self.w.command('look_commit_' + feat)

    def cancel(self, feat):
        try: self.w.command('look_cancel_' + feat)
        except Exception: pass

    def apply(self, feat, ops):
        self.write('look_ops', '~'.join(ops))
        self.w.command('look_apply_' + feat)
        time.sleep(.35)

    def shot(self, name, hide_hair=True):
        path = self.w._capture_image('look_' + name + '_' + str(time.time_ns()), hide_hair)
        face = Face(self.w.analyzer, path, game=True)
        if face.raw_width < 220:
            raise ValueError('Открой Лицо → Режим фокусировки: лицо должно занимать крупный план.')
        return face, path

    def progress(self, what, current, total):
        self.status_key('look_working', {'what': what, 'current': current, 'total': total}, True)

    def run(self, feat, body, hide_hair=True):
        """Run one feature inside a bridge session; cancel (restore) on any failure."""
        self.w.check_cancel(); self.w.view(0)
        self.begin(feat); done = False
        try:
            if hide_hair:
                with self.w.hair_held(): body()
            else: body()
            self.commit(feat); done = True
        finally:
            if not done: self.cancel(feat)

    def makeup_ops(self, part, makeup_id, overrides=None, zero_unlisted=False):
        """Ops for a makeup part using the item's own default channel values."""
        row = next((r for r in self.table('AppearanceMakeup') if r.get('_row_name') == makeup_id), None)
        info = next((r for r in self.table('AppearanceMakeupParts') if r.get('_row_name') == part), None)
        if row is None or info is None: raise ValueError('Unknown makeup ' + str(makeup_id))
        names = {c['maskChannel']: c for c in info.get('channelData', [])}
        ops = ['makeup|%s|%s' % (part, makeup_id)]
        for d in row.get('defaultValues', []):
            ch = d.get('maskChannel'); spec = names.get(ch)
            if not spec or ch in row.get('disabledChannels', []): continue
            colors = {p['parameterName']: fmt(srgb_to_linear(hex_rgb(v)))
                      for p, v in zip(spec.get('colorParameters', []), d.get('colorValues', []))}
            scalars = {p['parameterName']: float(v) for p, v in zip(spec.get('scalarParameters', []), d.get('scalarValues', []))}
            colors.update((overrides or {}).get(ch, {}).get('C', {}))
            scalars.update((overrides or {}).get(ch, {}).get('S', {}))
            ops.append('mkc|%s|%s|%s|%s' % (part, CHANNEL[ch], '&'.join(f'{k}={v}' for k, v in colors.items()),
                                            '&'.join(f'{k}={v:.4f}' for k, v in scalars.items())))
        return ops

    @staticmethod
    def correct(current_lin, measured_srgb, target_srgb):
        """Multiplicative correction in linear light: nudges the game colour so the
        rendered colour moves toward the photo colour."""
        ratio = srgb_to_linear(target_srgb) / np.maximum(srgb_to_linear(measured_srgb), .004)
        return np.clip(np.asarray(current_lin, float) * np.clip(ratio, .25, 4.), .0005, 1.)

    # --- Match Skin ------------------------------------------------------------
    def skin(self):
        target = self.photo().skin_color()
        rows = [r for r in self.table('AppearanceSkinColor') if not r.get('hiddenFromUI')]
        palette = {r['_row_name']: hex_rgb(r['palleteColor']) for r in rows}
        tone = {r['_row_name']: srgb_to_linear(hex_rgb(r['skinTone'])) for r in rows}
        def body():
            cur = self.state().get('skin.ColorId', '')
            self.progress('skin', 1, 4)
            render, _ = self.shot('skin_now'); measured = render.skin_color()
            best = (delta_e(measured, target), cur)
            if cur in palette:
                goal = to_lab(target) - (to_lab(measured) - to_lab(palette[cur]))  # remove render/lighting offset
                ranked = sorted(palette, key=lambda k: float(np.linalg.norm(to_lab(palette[k]) - goal)))[:3]
            else:
                ranked = sorted(palette, key=lambda k: delta_e(palette[k], target))[:3]
            for i, cid in enumerate(ranked):
                self.progress('skin', 2 + i, 4)
                self.apply('skin', ['skin|%s|%s' % (cid, fmt(tone[cid]))])
                r, _ = self.shot('skin_' + cid); d = delta_e(r.skin_color(), target)
                if d < best[0]: best = (d, cid)
            if best[1] in tone: self.apply('skin', ['skin|%s|%s' % (best[1], fmt(tone[best[1]]))])
            self.freckles_and_mole()
        self.run('skin', body)
        self.status_key('look_applied', {'what': 'Skin'})

    def freckles_and_mole(self):
        photo = self.photo()
        # Local change: the mole is taken off while freckles are judged (a large mole item would
        # skew the forehead reference), and put back afterwards unless the photo shows another.
        st = self.state(); mole_before = st.get('feature.Mole', 'none').split(' ')[0] or 'none'
        mole_color = ''
        for part in st.get('feature.Mole', '').split('V[')[1:2]:
            mole_color = part.rstrip(']').strip()
        restore_mole = ['feature|Mole|' + mole_before + ('|' + mole_color if mole_before != 'none' and mole_color else '')]
        self.apply('skin', ['feature|Mole|none'])
        freckles = [r['_row_name'] for r in self.table('AppearanceFreckles') if not r.get('hiddenFromUI') and not r.get('isLockedItem')]
        want = photo.freckle_density()
        if want < .004:
            # clear skin in the photo (or too little to see): no freckles, no need to try each item
            self.apply('skin', ['feature|Freckles|none'])
        else:
            scored = []
            for i, fid in enumerate(['none'] + freckles):
                self.progress('freckles', i + 1, len(freckles) + 1)
                self.apply('skin', ['feature|Freckles|' + fid])
                r, _ = self.shot('freckles_' + fid); scored.append((abs(r.freckle_density() - want), fid))
            none_score = scored[0][0]; best = min(scored)
            # freckles only when they are clearly closer than bare skin
            self.apply('skin', ['feature|Freckles|' + (best[1] if best[0] < none_score * .7 else 'none')])
        spot = photo.mole()
        if spot is None:
            # nothing reliable in the photo (or it is too small to tell): keep the character's mole
            self.apply('skin', restore_mole); return
        moles = [r for r in self.table('AppearanceMole') if not r.get('hiddenFromUI') and not r.get('isLockedItem')]
        bare, _ = self.shot('mole_none')
        scored = []
        for i, row in enumerate(moles):
            self.progress('mole', i + 1, len(moles))
            color = fmt(srgb_to_linear(hex_rgb(row.get('defaultMoleColor', '5A3116'))))
            self.apply('skin', ['feature|Mole|%s|Mole Color=%s' % (row['_row_name'], color)])
            r, _ = self.shot('mole_' + row['_row_name'])
            # a mole is a small dot: items that change a large area (birthmark patches) are skipped
            if bare.img.shape == r.img.shape:
                oval = bare.poly(bare.FACE_OVAL)
                changed = ((np.abs(bare.img - r.img).max(axis=2) > .08) & oval).sum() / max(1, oval.sum())
                if changed > .01: continue
            at = r.mole()
            if at is not None: scored.append((float(np.linalg.norm(at - spot)), row['_row_name'], color))
        best = min(scored) if scored else None
        if best and best[0] < .12: self.apply('skin', ['feature|Mole|%s|Mole Color=%s' % (best[1], best[2])])
        else: self.apply('skin', ['feature|Mole|none'])

    # --- Match Eye Color -------------------------------------------------------
    def eyes(self):
        target = self.photo().iris_color()
        def body():
            c = srgb_to_linear(target); best = None
            for i in range(4):
                self.progress('eye color', i + 1, 4)
                ops = ['iris|%s|EyeColor1=%s&EyeColor2=%s' % (n, fmt(c), fmt(c * .35)) for n in ('Iris', 'IrisOddEye')]
                self.apply('eyes', ops)
                r, _ = self.shot('eyes_%d' % i); m = r.iris_color(); d = delta_e(m, target)
                if best is None or d < best[0]: best = (d, ops)
                if d < 4: break
                c = self.correct(c, m, target)
            self.apply('eyes', best[1])
        self.run('eyes', body)
        self.status_key('look_applied', {'what': 'Eye color'})

    # --- Match Hair Color (+ eyebrow colour) ------------------------------------
    def haircolor(self, hair_analyzer_factory):
        ha = hair_analyzer_factory()
        try:
            # Local change: the overall (base) colour is matched first, then the main accent colour
            # (dip-dye / ombre) is laid over the lengths from where it starts in the photo.
            pal = ha.palette(self.w.views[0]['path'])
            target = np.asarray(pal['base']['rgb'], float)
            accent = pal['accents'][0] if pal['accents'] and pal['accents'][0]['share'] >= .15 else None
            brow_target = self.photo().brow_color()
            def render_palette(tag):
                path = self.w._capture_image('look_hair_%s_%d' % (tag, time.time_ns()), False)
                return ha.palette(path, game=True)
            def body():
                st = self.state()
                keys = [kv.split('=')[0] for kv in st.get('hair.V', '').split('&') if '=' in kv]
                if 'TipColor' not in keys: keys.append('TipColor')
                # 1) overall colour on the whole hair (every colour slot the hair has, so no old
                #    tip/highlight colour is left showing)
                c = srgb_to_linear(target); best = None
                for i in range(4):
                    self.progress('hair color', i + 1, 7)
                    ops = ['hairv|' + '&'.join(f'{k}={fmt(c)}' for k in keys)]
                    self.apply('haircolor', ops)
                    rp = render_palette('base_%d' % i)
                    m = np.asarray(rp['base']['rgb'], float); d = delta_e(m, target)
                    if best is None or d < best[0]: best = (d, ops, c, rp)
                    if d < 5: break
                    c = self.correct(c, m, target)
                self.apply('haircolor', best[1]); base_lin = best[2]
                # 2) accent (dip-dye / ombre) over the lengths. Every hairstyle handles its second
                #    colour differently, and some ignore it, so the accent is kept only if the render
                #    really shows it. Modded hairstyles only get the overall colour.
                if accent is not None and not self.modded_hair(st):
                    want = np.asarray(accent['rgb'], float)
                    seen = lambda rp: min(delta_e(np.asarray(x['rgb'], float), want) for x in rp['accents'] + [rp['base']])
                    before = seen(best[3])
                    position = float(np.clip(accent['start'], .15, .85))
                    a = srgb_to_linear(want); best_a = None
                    for i in range(3):
                        self.progress('hair accent', 5 + i, 7)
                        ops = ['hairv|' + '&'.join(f'{k}={fmt(base_lin)}' for k in keys if k != '2ndColor')
                               + '&2ndColor=' + fmt(a),
                               'hairs|2ndColorPosition=%.3f&2ndColorSharpen=0' % position]
                        self.apply('haircolor', ops)
                        rp = render_palette('accent_%d' % i); d = seen(rp)
                        base_ok = delta_e(np.asarray(rp['base']['rgb'], float), target) < best[0] + 8
                        if base_ok and (best_a is None or d < best_a[0]): best_a = (d, ops)
                        if d < 6: break
                        a = self.correct(a, np.asarray(min(rp['accents'] + [rp['base']], key=lambda x: delta_e(np.asarray(x['rgb'], float), want))['rgb'], float), want)
                    if best_a is not None and best_a[0] < before - 6:
                        self.apply('haircolor', best_a[1])
                    else:
                        # this hairstyle does not show the accent: put the second colour back to the
                        # overall colour (and its position back) so nothing unused is left behind
                        old_pos = next((kv.split('=')[1] for kv in st.get('hair.S', '').split('&') if kv.startswith('2ndColorPosition=')), '1')
                        self.apply('haircolor', [best[1][0] + '&2ndColor=' + fmt(base_lin), 'hairs|2ndColorPosition=' + old_pos])
                        self._notes.append('note_accent_skipped')
                elif accent is not None:
                    self._notes.append('note_accent_modded')
                # eyebrow colour: painted brow (makeup) + groomed brow (face hair) together
                has_makeup = st.get('makeup.Eyebrow', 'None').split(' ')[0] not in ('', 'None')
                b = srgb_to_linear(brow_target); best_b = None
                # Local change: a faint brow cannot get dark by colour alone, so the strength
                # (painted brow and groomed brow) rises while the render is still too light.
                strength = .75
                with self.w.hair_held():
                    for i in range(5):
                        self.progress('eyebrow color', 1 + i, 5)
                        ops = ['facehairv|0|TipColor=%s|eyebrows_Intensity=%.2f' % (fmt(b), strength)]
                        if has_makeup: ops.append('mkc|Eyebrow|0|eyebrows_Color=%s|eyebrows_Intensity=%.2f' % (fmt(b), strength))
                        # beard / mustache take the eyebrow colour (the bridge skips empty slots)
                        ops += ['facehairv|Mustache|TipColor=' + fmt(b), 'facehairv|Beard|TipColor=' + fmt(b)]
                        self.apply('haircolor', ops)
                        r, _ = self.shot('brow_%d' % i); m = r.brow_color(); d = delta_e(m, brow_target)
                        if best_b is None or d < best_b[0]: best_b = (d, ops)
                        if d < 5: break
                        too_light = to_lab(m)[0] > to_lab(brow_target)[0] + 4
                        if too_light and float(np.max(b)) < .02 and strength < 1.:
                            strength = min(1., strength + .25)  # colour is already near black: go stronger
                        else:
                            b = self.correct(b, m, brow_target)
                self.apply('haircolor', best_b[1])
            self.run('haircolor', body, hide_hair=False)
        finally:
            ha.close()
        self.status_key('look_applied', {'what': 'Hair, eyebrow and facial hair color', 'notes': [n for n in self._notes if n.startswith('note_accent')]})

    # --- Eyebrow shape (part of Match Hairstyle) ---------------------------------
    def brows(self):
        gender = 'Male' if self.read('face_context').split(':')[0] == '3' else 'Female'
        rows = [r for r in self.table('AppearanceEyebrow') if r.get('genderType') == gender
                and r.get('bodyAgeType') in ('Adult', 'None', '') and not r.get('hiddenFromUI') and not r.get('isLockedItem')]
        painted = {r.get('matchingFaceHairId'): r['_row_name'] for r in self.table('AppearanceMakeup')
                   if r.get('makeupPartsId') == 'Eyebrow' and not r.get('hiddenFromUI')}
        photo = self.photo(); want = photo.brow_shape(); weights = photo.brow_weights()
        def body():
            # local change: judge the brows at the photo's camera angle, not straight on
            if self.w.view_angles: self.w.view(self.w.view_angles[0])
            st = self.state()
            color = st.get('makeup.Eyebrow', '')
            keep = {}  # keep the current painted-brow colour/strength when switching shape
            for k in ('eyebrows_Color', 'eyebrows_Intensity'):
                if k + '=' in color: keep[k] = color.split(k + '=')[1].split(']')[0].split('&')[0]
            def ops_for(fid):
                ops = ['facehair|0|' + fid]
                mid = painted.get(fid)
                if mid:
                    ops.append('makeup|Eyebrow|' + mid)
                    c = 'eyebrows_Color=' + keep['eyebrows_Color'] if 'eyebrows_Color' in keep else ''
                    s = 'eyebrows_Intensity=' + keep['eyebrows_Intensity'] if 'eyebrows_Intensity' in keep else ''
                    ops.append('mkc|Eyebrow|0|%s|%s' % (c, s))
                return ops
            scored = []
            for i, row in enumerate(rows):
                self.progress('eyebrows', i + 1, len(rows))
                self.apply('brows', ops_for(row['_row_name']))
                r, _ = self.shot('brows_' + row['_row_name'])
                scored.append((brow_distance(r.brow_shape(), want, weights), row['_row_name']))
            if scored: self.apply('brows', ops_for(min(scored)[1]))
        self.run('brows', body)

    # --- Find best preset ------------------------------------------------------------
    def preset(self, feature_weights):
        """Pick the game face preset whose rendered face best matches the photo and apply
        its head type, face sliders and fullness (no skin, hair or makeup)."""
        sex, age = (self.read('face_context') + ':').split(':')[:2]
        gender = {'2': 'Female', '3': 'Male'}.get(sex)
        self.w.command('snapshot')
        current = [float(x) for x in self.read('face_vector').split(',') if x]
        size = len(current)
        rows = []
        for r in self.table('AppearanceFacePreset'):
            raw = r.get('faceShapeParameters') or []
            if (gender and r.get('genderType') != gender) or r.get('hiddenFromUI') or r.get('isLockedItem'): continue
            if str(r.get('bodyAgeType', 'Adult')) not in ('Adult', 'None', ''): continue
            if not raw or len(raw) > size or max(abs(float(x)) for x in raw) > 1.000001: continue
            rows.append(r)
        if not rows: raise ValueError('Для этого персонажа не найдено подходящих шаблонов лица.')
        target = self.w.target; views = max(1, len(self.w.views))
        weights = np.tile(feature_weights(), views) / np.sqrt(views)
        score = lambda f: float(np.sqrt(np.mean(((f - target) * weights) ** 2)))
        current_head = self.read('face_base_head')
        current_slim = self.read('face_skinny_ratio')
        def op(r, slim=None):
            v = list(map(float, r['faceShapeParameters'])) + [0.] * (size - len(r['faceShapeParameters']))
            s = r.get('faceSkinnyRatio', '') if slim is None else slim
            return 'preset|%s|%s|%s' % (r['baseHeadId'], ','.join('%.6g' % x for x in v), s)
        # Local change: the original face is a candidate too ("no preset"), and a preset only
        # replaces it when it is clearly closer. A different head type also changes the overall
        # look of the face (not only its proportions), so it has to win by a wider margin.
        KEEP_MARGIN, HEAD_MARGIN = .92, .85
        def body():
            self.w.prepare_views()  # turn the game camera to the photo angle(s)
            f, _, _ = self.w.capture('preset_current')
            original = score(f)
            heads = {}
            for r in rows: heads.setdefault(r['baseHeadId'], []).append(r)
            def medoid(group):
                m = np.array([np.pad(np.asarray(r['faceShapeParameters'], float), (0, size - len(r['faceShapeParameters']))) for r in group])
                return group[int(np.argmin(np.linalg.norm(m - m.mean(0), axis=1)))]
            # Stage 1 (only needed when the current head type has no presets): one typical preset per head type.
            scored_heads = []
            for i, (head, group) in enumerate([] if current_head in heads else sorted(heads.items())):
                self.progress('head types', i + 1, len(heads))
                self.apply('preset', [op(medoid(group), current_slim)])
                f, _, _ = self.w.capture('preset_head')
                scored_heads.append((score(f), head))
            # Local change: the head type sets the whole character of the face (eye shape, cheeks,
            # jaw), which proportions measured from a photo cannot judge; swapping it made faces look
            # like someone else. So only presets of the character's own head type are used. (Other
            # head types are still scored when the current one has no presets.)
            best_heads = [current_head] if current_head in heads else [h for _, h in sorted(scored_heads)[:1]]
            # Stage 2: presets of the best head types (evenly sampled if there are many), each
            # at the character's own face fullness first (fullness is judged separately below).
            pool = []
            for h in best_heads:
                g = heads[h]; step = max(1, len(g) // 30); pool += g[::step][:30]
            best = None
            for i, r in enumerate(pool):
                self.progress('presets', i + 1, len(pool))
                self.apply('preset', [op(r, current_slim)])
                f, _, _ = self.w.capture('preset_try')
                s = score(f) / (1. if r['baseHeadId'] == current_head else HEAD_MARGIN)  # head change penalty
                if best is None or s < best[0]: best = (s, r)
            if best is None or best[0] > original * KEEP_MARGIN:
                raise _KeepOriginal()
            # Fullness: the character's own value, the preset's value and the midpoint.
            slims = []
            for v in (current_slim, best[1].get('faceSkinnyRatio', '')):
                try: slims.append(float(v))
                except (TypeError, ValueError): pass
            if len(slims) == 2: slims.append(sum(slims) / 2)
            chosen = (None, current_slim)
            for i, v in enumerate(dict.fromkeys(slims)):
                self.progress('fullness', i + 1, len(slims))
                self.apply('preset', [op(best[1], '%.4f' % v)])
                f, _, _ = self.w.capture('preset_slim')
                if chosen[0] is None or score(f) < chosen[0]: chosen = (score(f), '%.4f' % v)
            self.apply('preset', [op(best[1], chosen[1])])
            self._preset_name = best[1].get('_row_name', '')
        self._preset_name = ''
        try:
            self.run('preset', body)
        except _KeepOriginal:
            self.status_key('preset_kept'); return False
        self.status_key('preset_applied', {'name': self._preset_name})
        return True

    # --- Beard and mustache (part of Match Hairstyle; male characters) ----------
    def facial_hair(self):
        if self.read('face_context').split(':')[0] != '3':
            return False  # the game only has adult male beards/mustaches
        photo = self.photo()
        moustache_cov, beard_cov = photo.facial_hair_coverage()
        want = photo.lower_face_shape()
        def usable(alias):
            return [r['_row_name'] for r in self.table(alias) if r.get('genderType') == 'Male'
                    and r.get('bodyAgeType') in ('Adult', 'None', '') and not r.get('hiddenFromUI') and not r.get('isLockedItem')]
        def body():
            # Clean baseline: nothing on the lower face.
            self.apply('facialhair', ['facehair|Mustache|None', 'facehair|Beard|None'])
            base, _ = self.shot('fh_none')
            base_m, base_b = base.facial_hair_coverage()
            chosen = {'Mustache': 'None', 'Beard': 'None'}
            # Each slot is tried only if the photo shows clearly more hair there than the bare render.
            for slot, alias, photo_cov, bare_cov in (('Beard', 'AppearanceBeard', beard_cov, base_b),
                                                     ('Mustache', 'AppearanceMustache', moustache_cov, base_m)):
                if photo_cov - bare_cov < .12: continue
                options = usable(alias); scored = []
                for i, fid in enumerate(options):
                    self.progress(slot.lower(), i + 1, len(options))
                    other = 'facehair|%s|%s' % ('Mustache' if slot == 'Beard' else 'Beard',
                                                chosen['Mustache' if slot == 'Beard' else 'Beard'])
                    self.apply('facialhair', [other, 'facehair|%s|%s' % (slot, fid)])
                    r, _ = self.shot('fh_' + fid)
                    scored.append((shape_distance(r.lower_face_shape(), want), fid))
                if scored: chosen[slot] = min(scored)[1]
            self.apply('facialhair', ['facehair|Mustache|' + chosen['Mustache'], 'facehair|Beard|' + chosen['Beard']])
        self.run('facialhair', body)
        return True

    # --- Match Makeup (lips, blush, eyeliner) ----------------------------------
    def modded_hair(self, st):
        """True when the current hairstyle comes from a mod (its mesh is not one of the game's own
        /Game/ or /E##/ expansion assets)."""
        import re
        mesh_id = st.get('hair.Id', '').split('/')[-1]
        row = next((r for r in self.table('AppearanceHairMesh') if r.get('_row_name') == mesh_id), None)
        path = str((row or {}).get('mesh', ''))
        return bool(path) and not re.match(r'^/(Game|E\d+)/', path)
    def makeup_items(self, part):
        """Every installed item of a makeup part: the game's own plus any loaded mods
        (mods add their rows to the same table, so uninstalled ones never appear)."""
        out = []
        for r in self.table('AppearanceMakeup'):
            name = str(r.get('_row_name', ''))
            owner = r.get('makeupPartsId')
            if (owner == part or (not owner and name.startswith(part + '_'))) \
                    and not r.get('hiddenFromUI') and not r.get('isLockedItem'):
                out.append(name)
        return out

    def best_item(self, label, part, items, ops_for, score):
        """Render each item once with the same colour/strength and keep the closest."""
        scored = []
        for n, item in enumerate(items):
            self.progress(label, n + 1, len(items))
            self.apply('makeup', ops_for(item))
            r, _ = self.shot('%s_%d' % (part, n)); scored.append((score(r), n, item))
        return min(scored)[2]

    def makeup(self):
        photo = self.photo()
        lip_target = photo.lip_color(); blush_want = photo.cheek_redness(); liner_want = photo.liner_darkness()
        def body():
            # baseline without blush / eyeliner
            self.apply('makeup', ['makeup|BlusherNoseFreckle|none', 'makeup|Eyeline|none'])
            self.progress('makeup', 1, 1)
            base, _ = self.shot('mk_base')
            # Local change: lips, blush and eyeliner each pick the closest of all installed
            # items (modded ones included) before their colour / strength is fine-tuned.
            c = srgb_to_linear(lip_target)
            lip_style = lambda item: self.makeup_ops('Lip', item, {'R': {'C': {'lipstick_A_Color': fmt(c)}, 'S': {'lipstick_A_Intensity': .9}}})
            lip_id = self.best_item('lips', 'lip', self.makeup_items('Lip') or ['Lip_001'], lip_style,
                                    lambda r: delta_e(r.lip_color(), lip_target))
            # lips: closed loop on the lipstick colour
            best = None
            for i in range(3):
                self.progress('lips', 1 + i, 3)
                ops = self.makeup_ops('Lip', lip_id, {'R': {'C': {'lipstick_A_Color': fmt(c)}, 'S': {'lipstick_A_Intensity': .9}}})
                self.apply('makeup', ops)
                r, _ = self.shot('lip_%d' % i); m = r.lip_color(); d = delta_e(m, lip_target)
                if best is None or d < best[0]: best = (d, ops)
                if d < 5: break
                c = self.correct(c, m, lip_target)
            final = list(best[1])
            # blush: only if the photo's cheeks are clearly redder than the bare render
            gap = blush_want - base.cheek_redness()
            if gap > 2.5:
                cheek = srgb_to_linear(photo.color(photo.disc(205, .06) | photo.disc(425, .06), 40, 90))
                blush = lambda item, strength: self.makeup_ops('BlusherNoseFreckle', item,
                    {'R': {'C': {'blusher_Color': fmt(cheek)}, 'S': {'blusher_Intensity': strength}}})
                blush_id = self.best_item('blush', 'blush', self.makeup_items('BlusherNoseFreckle') or ['BlusherNoseFreckle_001'],
                                          lambda item: final + blush(item, .6),
                                          lambda r: abs(r.cheek_redness() - blush_want))
                trial = {}
                for i, strength in enumerate((.4, .9)):
                    self.progress('blush', 1 + i, 2)
                    self.apply('makeup', final + blush(blush_id, strength))
                    r, _ = self.shot('blush_%d' % i); trial[strength] = r.cheek_redness()
                lo, hi = trial[.4], trial[.9]
                strength = float(np.clip(.4 + (blush_want - lo) * (.5 / max(hi - lo, .5)), .1, 1.))
                final += blush(blush_id, strength)
            else:
                final.append('makeup|BlusherNoseFreckle|none')
            # eyeliner: only if the photo's upper lid line is clearly darker than the bare render
            if liner_want < base.liner_darkness() - .05:
                liner = lambda item, strength: self.makeup_ops('Eyeline', item, {'G': {'S': {'eyelineUpper_Intensity': strength}}})
                liner_id = self.best_item('eyeliner', 'liner', self.makeup_items('Eyeline') or ['Eyeline_001'],
                                          lambda item: final + liner(item, .7),
                                          lambda r: abs(r.liner_darkness() - liner_want))
                scored = []
                for i, strength in enumerate((.35, .7, 1.)):
                    self.progress('eyeliner', 1 + i, 3)
                    ops = liner(liner_id, strength)
                    self.apply('makeup', final + ops)
                    r, _ = self.shot('liner_%d' % i); scored.append((abs(r.liner_darkness() - liner_want), i, ops))
                final += min(scored)[2]
            else:
                final.append('makeup|Eyeline|none')
            self.apply('makeup', final)
        self.run('makeup', body)
        self.status_key('look_applied', {'what': 'Makeup'})

    # --- Undo --------------------------------------------------------------------
    def undo(self, feat, quiet=False):
        try:
            self.w.command('look_undo_' + feat)
        except RuntimeError:
            if quiet: return False
            raise ValueError('Нечего отменять: этот подбор ещё не применялся.')
        if not quiet: self.status_key('look_undone')
        return True
