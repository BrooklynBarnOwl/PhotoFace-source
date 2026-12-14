"""Local addition: colour and feature measurements for the look matchers.

Everything is measured in face regions defined by MediaPipe face-mesh landmarks,
the same way on the photo and on the game render, so the matchers can compare
like with like and correct themselves in a closed loop."""
import numpy as np
from PIL import Image, ImageOps, ImageDraw, ImageFilter
from native_measurements import mp, IMAGE_FORMATS

# --- colour helpers (sRGB in 0..1) -----------------------------------------
def srgb_to_linear(c):
    c = np.clip(np.asarray(c, float), 0, 1)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)

def linear_to_srgb(c):
    c = np.clip(np.asarray(c, float), 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)

def to_lab(rgb):
    lin = srgb_to_linear(rgb)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = lin @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)

def delta_e(a, b):
    return float(np.linalg.norm(to_lab(a) - to_lab(b)))

def hex_rgb(h):
    h = str(h).strip()[:6]
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], float) / 255

# --- landmark sets (MediaPipe face mesh, 478 points with iris) -------------
LIPS_OUTER = [61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291, 409, 270, 269, 267, 0, 37, 39, 40, 185]
LIPS_INNER = [78, 95, 88, 178, 87, 14, 317, 402, 318, 324, 308, 415, 310, 311, 312, 13, 82, 81, 80, 191]
EYE_R = [33, 7, 163, 144, 145, 153, 154, 155, 133, 173, 157, 158, 159, 160, 161, 246]
EYE_L = [263, 249, 390, 373, 374, 380, 381, 382, 362, 398, 384, 385, 386, 387, 388, 466]
LID_R = [33, 246, 161, 160, 159, 158, 157, 173, 133]
LID_L = [263, 466, 388, 387, 386, 385, 384, 398, 362]
BROW_R = [70, 63, 105, 66, 107, 55, 65, 52, 53, 46]
BROW_L = [300, 293, 334, 296, 336, 285, 295, 282, 283, 276]
MUSTACHE = [61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291, 358, 327, 326, 2, 97, 98, 129]
BEARD = [291, 375, 321, 405, 314, 17, 84, 181, 91, 146, 61, 58, 172, 136, 150, 149, 176, 148, 152, 377, 400, 378, 379, 365, 397, 288]
NOSTRILS = [98, 97, 2, 326, 327, 294, 278, 344, 440, 275, 4, 45, 220, 115, 48, 64]
CHEEK_R, CHEEK_L, FOREHEAD = 205, 425, 151
MIN_DETAIL_WIDTH = 300.  # local addition: photo face width (px) needed to judge moles
FACE_WIDTH = 360.  # common face width (pixels) for photo/render comparisons


class Face:
    """A face found in a photo or game screenshot, with region sampling helpers."""

    def __init__(self, analyzer, path, game=False):
        im = ImageOps.exif_transpose(Image.open(path, formats=IMAGE_FORMATS)).convert('RGB')
        if game:  # same framing as the shape analyzer uses for game captures
            w, h = im.size
            im = im.crop((int(w * .29), 0, int(w * .70), int(h * .78)))
        im.thumbnail((1600, 1600))
        result = analyzer.model.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=np.asarray(im)))
        if not game:
            im, result, _ = analyzer._upright(im, result)
        if len(result.face_landmarks) != 1:
            raise ValueError('Нужно одно хорошо видимое лицо; найдено: ' + str(len(result.face_landmarks)))
        pts = np.array([[p.x * im.width, p.y * im.height] for p in result.face_landmarks[0]])
        self.raw_width = float(np.linalg.norm(pts[234] - pts[454]))
        self.game = game
        # Photo and render are compared at the same face size, so spot/texture
        # measurements (freckles, moles) mean the same thing on both.
        scale = FACE_WIDTH / max(self.raw_width, 1.)
        im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.Resampling.LANCZOS)
        self.im = im
        self.img = np.asarray(im).astype(float) / 255
        self.w, self.h = im.size
        self.pts = pts * scale
        self.width = float(np.linalg.norm(self.pts[234] - self.pts[454]))
        self.has_iris = len(self.pts) >= 478

    # masks ------------------------------------------------------------------
    def _new(self):
        return Image.new('L', (self.w, self.h), 0)

    def poly(self, *polys, exclude=()):
        m = self._new(); d = ImageDraw.Draw(m)
        for p in polys: d.polygon([tuple(self.pts[i]) for i in p], fill=255)
        for p in exclude: d.polygon([tuple(self.pts[i]) for i in p], fill=0)
        return np.asarray(m) > 0

    def disc(self, idx, frac):
        c = self.pts[idx]; r = self.width * frac
        m = self._new(); ImageDraw.Draw(m).ellipse([c[0] - r, c[1] - r, c[0] + r, c[1] + r], fill=255)
        return np.asarray(m) > 0

    def band_above(self, lid, frac):
        """Thin band just above an upper eyelid (where eyeliner sits)."""
        top = [tuple(self.pts[i] - np.array([0, self.width * frac])) for i in lid]
        bottom = [tuple(self.pts[i]) for i in reversed(lid)]
        m = self._new(); ImageDraw.Draw(m).polygon(top + bottom, fill=255)
        return np.asarray(m) > 0

    def iris_ring(self, center, ring, inner=.4, outer=.92):
        c = self.pts[center]; r = float(np.mean(np.linalg.norm(self.pts[ring] - c, axis=1)))
        yy, xx = np.mgrid[0:self.h, 0:self.w]
        d = np.hypot(xx - c[0], yy - c[1])
        return (d > r * inner) & (d < r * outer)

    # sampling ---------------------------------------------------------------
    def color(self, mask, lo=20, hi=80):
        """Median colour of the pixels whose brightness is between two percentiles."""
        px = self.img[mask]
        if len(px) < 12: raise ValueError('Область лица слишком мала для измерения цвета.')
        lum = px @ np.array([.2126, .7152, .0722])
        a, b = np.percentile(lum, [lo, hi])
        keep = (lum >= a) & (lum <= b)
        return np.median(px[keep] if keep.sum() >= 6 else px, axis=0)

    def skin_mask(self):
        return self.disc(CHEEK_R, .07) | self.disc(CHEEK_L, .07) | self.disc(FOREHEAD, .06)

    def skin_color(self):
        return self.color(self.skin_mask(), 25, 75)

    def lip_color(self):
        return self.color(self.poly(LIPS_OUTER, exclude=[LIPS_INNER]), 30, 85)

    def iris_color(self):
        if not self.has_iris: raise ValueError('Радужка не найдена на фото.')
        # Local change: only the middle band of the iris (no pupil, no dark outer ring) and
        # not its top, which the upper lid and lashes shade; then the photo's colour cast is
        # removed using the white of the eye, so a grey-green eye under pink light stays grey-green.
        eyes = self.poly(EYE_R) | self.poly(EYE_L)
        yy, _ = np.mgrid[0:self.h, 0:self.w]
        mask = np.zeros((self.h, self.w), bool)
        for centre, ring in ((468, [469, 470, 471, 472]), (473, [474, 475, 476, 477])):
            r = float(np.mean(np.linalg.norm(self.pts[ring] - self.pts[centre], axis=1)))
            mask |= self.iris_ring(centre, ring, .42, .78) & (yy > self.pts[centre][1] - r * .25)
        mask &= eyes
        if mask.sum() < 12: mask = (self.iris_ring(468, [469, 470, 471, 472]) | self.iris_ring(473, [474, 475, 476, 477])) & eyes
        iris = self.color(mask, 45, 95)
        # photo only: game renders are neutrally lit, and the game's sclera is tinted on purpose
        return iris if self.game else np.clip(iris * self.white_balance(), 0, 1)

    def white_balance(self):
        """Per-channel gains that make the white of the eyes neutral grey (1,1,1 if not measurable)."""
        try:
            eyes = self.poly(EYE_R) | self.poly(EYE_L)
            iris = np.zeros_like(eyes)
            for centre, ring in ((468, [469, 470, 471, 472]), (473, [474, 475, 476, 477])):
                iris |= self.iris_ring(centre, ring, 0, 1.25)
            sclera = self.color(eyes & ~iris, 60, 97)
            gains = sclera.mean() / np.maximum(sclera, .02)
            return np.clip(gains, .85, 1.15)
        except Exception:
            return np.ones(3)

    def brow_mask(self):
        return self.poly(BROW_R) | self.poly(BROW_L)

    def brow_color(self):
        return self.color(self.brow_mask(), 0, 45)  # the darker half is the hair, not skin

    def cheek_redness(self):
        """a* (redness) of the cheeks relative to the forehead: blush shows up here."""
        cheeks = to_lab(self.color(self.disc(CHEEK_R, .06) | self.disc(CHEEK_L, .06), 25, 75))
        forehead = to_lab(self.color(self.disc(FOREHEAD, .06), 25, 75))
        return float(cheeks[1] - forehead[1])

    def liner_darkness(self):
        """Lightness of the band above the upper lids relative to the skin (lower = more liner)."""
        band = self.band_above(LID_R, .018) | self.band_above(LID_L, .018)
        return float(to_lab(self.color(band, 0, 60))[0] / max(1., to_lab(self.skin_color())[0]))

    def spot_map(self, mask, threshold):
        """Pixels noticeably darker than their smoothed surroundings (freckles, moles)."""
        gray = Image.fromarray((self.img @ np.array([.2126, .7152, .0722]) * 255).astype(np.uint8))
        blur = np.asarray(gray.filter(ImageFilter.GaussianBlur(max(2, self.width * .02))), float) / 255
        g = np.asarray(gray, float) / 255
        return ((blur - g) > threshold) & mask

    def freckle_density(self):
        region = self.disc(CHEEK_R, .11) | self.disc(CHEEK_L, .11) | self.disc(6, .05)
        region &= ~(self.poly(EYE_R) | self.poly(EYE_L) | self.brow_mask())
        # Local change: stay off the face outline (a turned face shows its edge against the hair)
        # and away from the eye corners, and count only small round dots, not streaks.
        region &= self.inner_face(.07)
        region &= ~(self.disc(33, .05) | self.disc(133, .05) | self.disc(263, .05) | self.disc(362, .05))
        cheeks = float(self.dots(self.spot_map(region, .035)).sum() / max(1, region.sum()))
        # Local change: photo grain, skin texture and upscaling noise show up everywhere, freckles
        # mostly on the cheeks and nose. Subtract the forehead's level so only the difference counts.
        brow_band = self.brow_mask() | self.band_above(BROW_R, .04) | self.band_above(BROW_L, .04)
        forehead = self.disc(FOREHEAD, .09) & ~brow_band & self.inner_face(.07)
        base = float(self.dots(self.spot_map(forehead, .035)).sum() / max(1, forehead.sum())) if forehead.sum() > 50 else 0.
        return max(0., cheeks - base)

    FACE_OVAL = [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400,
                 377, 152, 148, 176, 149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109]

    def inner_face(self, margin):
        """The face oval shrunk by `margin` face widths (away from the outline)."""
        from scipy import ndimage
        oval = self.poly(self.FACE_OVAL)
        return ndimage.binary_erosion(oval, iterations=max(1, int(self.width * margin)))

    def dots(self, spots, max_frac=.016):
        """Keep only small, roughly round blobs (freckles / moles), dropping streaks and edges."""
        from scipy import ndimage
        labels, n = ndimage.label(spots)
        if n == 0: return spots
        keep = np.zeros(n + 1, bool); limit = (self.width * max_frac) ** 2 * 3.2
        for i, sl in enumerate(ndimage.find_objects(labels), 1):
            h = sl[0].stop - sl[0].start; w = sl[1].stop - sl[1].start
            area = int((labels[sl] == i).sum())
            keep[i] = area <= limit and max(h, w) <= 2.5 * max(1, min(h, w)) + 1
        return keep[labels]

    def face_coords(self, xy):
        """Position relative to the nose bridge, in face widths."""
        return (np.asarray(xy, float) - self.pts[6]) / self.width

    def mole(self):
        """Darkest isolated spot on the skin, in face coordinates (or None)."""
        if not self.game and self.raw_width < MIN_DETAIL_WIDTH: return None  # local change: too small to tell
        face = self.poly([10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400,
                          377, 152, 148, 176, 149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109],
                         exclude=[EYE_R, EYE_L, LIPS_OUTER, BROW_R, BROW_L])
        nose = self.disc(4, .09) | self.disc(6, .08) | self.disc(197, .07) | self.disc(195, .07) | self.disc(5, .07)
        # Local change: clear of eye makeup, lashes and lipstick edges and of the face outline;
        # a mole has to be a small round dot.
        makeup = (self.disc(468, .14) | self.disc(473, .14) | self.disc(13, .16)
                  | self.disc(33, .12) | self.disc(263, .12) | self.disc(133, .07) | self.disc(362, .07)  # liner wings, inner corners
                  | self.disc(61, .07) | self.disc(291, .07)                                          # lip corners
                  | self.band_above(BROW_R, .05) | self.band_above(BROW_L, .05)
                  | self.disc(46, .06) | self.disc(276, .06) | self.disc(55, .05) | self.disc(285, .05))  # brow ends
        spots = self.dots(self.spot_map(face & ~nose & ~makeup & self.inner_face(.06), .10), .025)
        if spots.sum() < 4: return None
        ys, xs = np.nonzero(spots)
        inner = np.abs(self.face_coords(np.c_[xs, ys])[:, 0]) < .38  # stay clear of hair/edge shadows
        if inner.sum() < 4: return None
        ys, xs = ys[inner], xs[inner]
        gray = self.img @ np.array([.2126, .7152, .0722])
        i = int(np.argmin(gray[ys, xs]))
        near = (np.hypot(xs - xs[i], ys - ys[i]) < self.width * .03)
        if near.sum() > (self.width * .05) ** 2: return None  # too big: a shadow, not a mole
        return self.face_coords([xs[near].mean(), ys[near].mean()])

    def brow_shape(self, size=(64, 20)):
        """Brow darkness map in a frame tied to the eyes, for shape comparison."""
        o = (self.pts[33] + self.pts[263]) / 2; right = self.pts[263] - self.pts[33]
        span = np.linalg.norm(right); right /= span; down = np.array([-right[1], right[0]])
        # local change: the window is centred on the brow landmarks (it sat too high and caught
        # forehead and hair), half a span tall
        brow_mid = self.pts[BROW_R + BROW_L].mean(0); dy = float(np.dot(brow_mid - o, down))
        w = span * 1.9; h = span * .45; top = o + down * (dy - h / 2) - right * w / 2
        tx = (w / size[0] * right[0], h / size[1] * down[0], top[0],
              w / size[0] * right[1], h / size[1] * down[1], top[1])
        gray = Image.fromarray((self.img @ np.array([.2126, .7152, .0722]) * 255).astype(np.uint8))
        patch = np.asarray(gray.transform(size, Image.Transform.AFFINE, tx, resample=Image.Resampling.BILINEAR), float) / 255
        # Local change: darkness relative to the skin inside this window (the forehead around the
        # brows), not the whole face, so shading and a bright photo do not turn everything "dark";
        # then scaled to its own darkest part and cleaned of faint noise, so the shape is compared
        # (a bold made-up brow and a fainter game brow of the same shape match).
        ref = float(np.percentile(patch, 80))
        m = np.clip((ref - patch) / max(ref, .05), 0, 1)
        oval = Image.fromarray((self.poly(self.FACE_OVAL) * 255).astype(np.uint8)).transform(size, Image.Transform.AFFINE, tx, resample=Image.Resampling.NEAREST)
        m[np.asarray(oval) < 128] = 0  # hair or background beside the face is not brow
        lids = self.poly(EYE_R) | self.poly(EYE_L) | self.band_above(LID_R, .035) | self.band_above(LID_L, .035)
        lids = Image.fromarray((lids * 255).astype(np.uint8)).transform(size, Image.Transform.AFFINE, tx, resample=Image.Resampling.NEAREST)
        m[np.asarray(lids) >= 128] = 0  # lashes, liner and eyeshadow are not brow
        top = float(np.percentile(m, 97))
        m = np.clip(m / max(top, .08), 0, 1)
        m[m < .3] = 0
        return m

    def brow_weights(self):
        """How much to trust each brow (image-left, image-right): a turned face shows one brow
        foreshortened, so the brow over the wider-looking eye counts more."""
        left = float(np.linalg.norm(self.pts[33] - self.pts[133])); right = float(np.linalg.norm(self.pts[263] - self.pts[362]))
        total = max(left + right, 1e-6)
        return left / total, right / total

    # --- facial hair -----------------------------------------------------------
    def hair_darkness(self):
        """Per-pixel 'darker than skin' amount (0..1), with lips and nostrils removed."""
        skin = float(self.skin_color() @ np.array([.2126, .7152, .0722]))
        gray = self.img @ np.array([.2126, .7152, .0722])
        dark = np.clip((skin - gray) / max(skin, .05) * 2.5, 0, 1)
        dark[self.poly(LIPS_OUTER) | self.poly(NOSTRILS)] = 0
        return dark

    def facial_hair_coverage(self):
        """(mustache, beard): share of each region that reads as hair."""
        dark = self.hair_darkness() > .45
        m, b = self.poly(MUSTACHE), self.poly(BEARD)
        return float(dark[m].mean() if m.any() else 0), float(dark[b].mean() if b.any() else 0)

    def lower_face_shape(self, size=(48, 40)):
        """Darkness map of the lower face (nose to below the chin) for shape comparison."""
        o = (self.pts[61] + self.pts[291]) / 2; right = self.pts[291] - self.pts[61]
        right /= np.linalg.norm(right); down = np.array([-right[1], right[0]])
        w = self.width * 1.05; h = self.width * .85; top = o - down * self.width * .3 - right * w / 2
        tx = (w / size[0] * right[0], h / size[1] * down[0], top[0],
              w / size[0] * right[1], h / size[1] * down[1], top[1])
        img = Image.fromarray((self.hair_darkness() * 255).astype(np.uint8))
        return np.asarray(img.transform(size, Image.Transform.AFFINE, tx, resample=Image.Resampling.BILINEAR), float) / 255


def brow_distance(a, b, weights=(.5, .5)):
    """Shape distance of two brow maps, each half (brow) weighted separately."""
    h = a.shape[1] // 2
    return weights[0] * shape_distance(a[:, :h], b[:, :h]) + weights[1] * shape_distance(a[:, h:], b[:, h:])

def shape_distance(a, b):
    total = float(a.sum() + b.sum())
    return 0. if total < 1e-6 else float(1 - 2 * np.minimum(a, b).sum() / total)
