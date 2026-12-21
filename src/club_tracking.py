"""Schlaegerkopf in den Bildern vor dem Treffer finden.

Alle Positionen gelten relativ zum ruhenden Ball und in Balldurchmessern (1 D = 42,67 mm).
Damit sind Kamerahoehe, Aufloesung und Zoom herausgerechnet.

Ohne Training sucht ``guess`` den dicksten bewegten Fleck neben dem Ball. ``HeadDetector`` lernt
aus den von Hand gesetzten Schlaegerkopf-Punkten: ein Korrelationsfilter fuer das Aussehen des
Kopfs und die uebliche Position pro Bild vor dem Treffer. Beides ist eine geschlossene
Loesung, das Training dauert deshalb nur Sekundenbruchteile.
"""
import base64

import cv2
import numpy as np

SCALE = 5.0   # Pixel pro Balldurchmesser im Suchfenster
SIZE = 128    # Kantenlaenge des Suchfensters, Ball in der Mitte
OFFSETS = tuple(range(-6, 0))  # Bilder vor dem Treffer
MIN_SHOTS = 3


def background(gray, i0, fps):
    """Standbild ohne Schlaeger: Median aus dem Rueckschwung (0,65 bis 0,12 s vor dem Treffer)."""
    first, last = max(0, i0 - int(0.65 * fps)), max(1, i0 - int(0.12 * fps))
    picks = np.linspace(first, last - 1, num=min(21, last - first)).astype(int)
    return np.median(np.stack([gray[i] for i in picks]), axis=0).astype(np.float32)


def window(image, ball, diam):
    """Ausschnitt um den Ball auf einheitlicher Groesse."""
    s = SCALE / diam
    matrix = np.float32([[s, 0, SIZE / 2 - ball[0] * s], [0, s, SIZE / 2 - ball[1] * s]])
    if s < 1:
        image = cv2.GaussianBlur(image, (0, 0), 0.45 / s)
    return cv2.warpAffine(image, matrix, (SIZE, SIZE))


def to_px(point, ball, diam):
    return ball[0] + point[0] * diam, ball[1] + point[1] * diam


def to_rel(point, ball, diam):
    return (point[0] - ball[0]) / diam, (point[1] - ball[1]) / diam


def _grid():
    axis = (np.arange(SIZE) - SIZE / 2) / SCALE
    return np.meshgrid(axis, axis)


GX, GY = _grid()
BALL_MASK = np.hypot(GX, GY) < 0.75


def difference(gray, back, ball, diam):
    d = window(gray.astype(np.float32) - back, ball, diam)
    noise = max(1.5, float(np.median(np.abs(d))) * 1.5)
    d = np.clip(d / noise, -12, 12)
    d[BALL_MASK] = 0
    return d


def guess(diff, offset):
    """Startvorschlag ohne Training: (Position, Sicherheit 0..1) oder None."""
    mask = (np.abs(cv2.GaussianBlur(diff, (3, 3), 0)) > 2.2).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))  # entfernt den duennen Schaft
    thick = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    n, lab, stats, centers = cv2.connectedComponentsWithStats(thick)
    best = None
    for i in range(1, n):
        area = stats[i][4] / SCALE ** 2  # in D²
        x, y = (centers[i] - SIZE / 2) / SCALE
        distance = float(np.hypot(x, y))
        if not 0.8 < area < 25 or distance > 2.5 + 3.6 * abs(offset):
            continue
        score = min(area, 6) / (1 + 0.35 * distance)
        if best is None or score > best[1]:
            best = ((float(x), float(y)), score)
    return (best[0], float(min(1.0, best[1] / 3))) if best else None


class HeadDetector:
    """Korrelationsfilter ueber drei Kanaele (heller, dunkler, Kanten) plus Lagevorwissen."""

    def __init__(self):
        self.filter = None
        self.prior = {}
        self.shots = 0

    @property
    def ready(self):
        return self.filter is not None

    @staticmethod
    def channels(diff):
        edge = np.hypot(cv2.Sobel(diff, cv2.CV_32F, 1, 0), cv2.Sobel(diff, cv2.CV_32F, 0, 1)) / 4
        taper = np.outer(np.hanning(SIZE + 2)[1:-1], np.hanning(SIZE + 2)[1:-1]) ** 0.25
        return np.stack([np.fft.rfft2(np.log1p(np.maximum(c, 0)) * taper) for c in (diff, -diff, edge)])

    def fit(self, samples, shots):
        """samples: Liste (diff, offset, Position)."""
        self.filter, self.prior, self.shots = None, {}, shots
        if shots < MIN_SHOTS or len(samples) < 6:
            return False
        a = np.zeros((SIZE, SIZE // 2 + 1, 3, 3), complex)
        b = np.zeros((SIZE, SIZE // 2 + 1, 3), complex)
        for diff, _, (x, y) in samples:
            f = np.moveaxis(self.channels(diff), 0, -1)
            target = np.fft.rfft2(np.exp(-((GX - x) ** 2 + (GY - y) ** 2) / (2 * 0.35 ** 2)))
            a += np.conj(f)[..., :, None] * f[..., None, :]
            b += np.conj(f) * target[..., None]
        ridge = 0.02 * np.trace(a, axis1=2, axis2=3).real.mean() / 3
        self.filter = np.linalg.solve(a + ridge * np.eye(3), b[..., None])[..., 0]
        for offset in OFFSETS:
            points = np.array([p for _, k, p in samples if k == offset])
            if len(points) >= 2:
                spread = np.maximum(points.std(0) * 2.0, 1.0)
                self.prior[offset] = (*points.mean(0).tolist(), *spread.tolist())
        return True

    def find(self, diff, offset):
        if not self.ready or offset not in self.prior:
            return None
        response = np.fft.irfft2((np.moveaxis(self.channels(diff), 0, -1) * self.filter).sum(-1), s=(SIZE, SIZE))
        mx, my, sx, sy = self.prior[offset]
        weight = np.exp(-0.5 * (((GX - mx) / sx) ** 2 + ((GY - my) / sy) ** 2))
        score = np.maximum(response, 0) * weight
        iy, ix = np.unravel_index(int(score.argmax()), score.shape)
        y0, y1, x0, x1 = max(0, iy - 2), iy + 3, max(0, ix - 2), ix + 3
        patch = score[y0:y1, x0:x1]
        if patch.sum() <= 1e-9:
            return None
        x = float((patch * GX[y0:y1, x0:x1]).sum() / patch.sum())
        y = float((patch * GY[y0:y1, x0:x1]).sum() / patch.sum())
        return (x, y), float(min(1.0, score[iy, ix] / 0.35))

    def to_dict(self):
        if not self.ready:
            return None
        return {"filter": base64.b64encode(self.filter.astype(np.complex64).tobytes()).decode("ascii"),
                "prior": {str(k): v for k, v in self.prior.items()}, "shots": self.shots}

    @classmethod
    def from_dict(cls, data):
        detector = cls()
        if data:
            raw = np.frombuffer(base64.b64decode(data["filter"]), np.complex64)
            detector.filter = raw.reshape(SIZE, SIZE // 2 + 1, 3)
            detector.prior = {int(k): tuple(v) for k, v in data["prior"].items()}
            detector.shots = data["shots"]
        return detector
