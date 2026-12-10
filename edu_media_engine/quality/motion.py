"""Camera-compensated motion estimation for 270 by 480 grayscale frames."""

import numpy as np

W, H, QFPS = 270, 480, 12
REAL_MOTION = 0.25
FLOOR = 3.0


def smooth(f, k=2):
    """Box blur (2k+1)^2 per frame: removes film grain / encoder noise so it is not counted as motion."""
    out = f.copy()
    for ax in (-1, -2):
        acc = np.zeros_like(out)
        for d in range(-k, k + 1):
            acc += np.roll(out, d, axis=ax)
        out = acc / (2 * k + 1)
    return out


def block_shift(a, b):
    """Phase correlation shift (dy, dx) of block b relative to a, and peak confidence."""
    fa, fb = np.fft.fft2(a - a.mean()), np.fft.fft2(b - b.mean())
    c = fa.conj() * fb
    c /= np.abs(c) + 1e-6
    r = np.fft.ifft2(c).real
    i = np.unravel_index(np.argmax(r), r.shape)
    sub = []
    for ax in (0, 1):  # parabolic sub-pixel refinement
        n = r.shape[ax]
        im, ip = list(i), list(i)
        im[ax], ip[ax] = (i[ax] - 1) % n, (i[ax] + 1) % n
        a, b, c = r[tuple(im)], r[i], r[tuple(ip)]
        den = a - 2 * b + c
        sub.append(0.5 * (a - c) / den if abs(den) > 1e-9 else 0.0)
    dy, dx = [(v if v < s // 2 else v - s) + d for v, s, d in zip(i, r.shape, sub)]
    return dy, dx, r.max()


def warp_similarity(img, p):
    """img sampled at (x', y') = model(x, y); p = (tx, ty, s, rot) about the centre; bilinear."""
    tx, ty, s, rt = p
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    cx, cy = W / 2, H / 2
    X, Y = xx - cx, yy - cy
    xs = X + tx + s * X - rt * Y + cx
    ys = Y + ty + s * Y + rt * X + cy
    x0, y0 = np.clip(np.floor(xs).astype(int), 0, W - 2), np.clip(np.floor(ys).astype(int), 0, H - 2)
    fx, fy = np.clip(xs - x0, 0, 1), np.clip(ys - y0, 0, 1)
    v = (img[y0, x0] * (1 - fx) * (1 - fy) + img[y0, x0 + 1] * fx * (1 - fy) +
         img[y0 + 1, x0] * (1 - fx) * fy + img[y0 + 1, x0 + 1] * fx * fy)
    valid = (xs >= 0) & (xs < W - 1) & (ys >= 0) & (ys < H - 1)
    return v, valid


def excess(d, valid):
    """Mean of |d| above the noise floor (inside the valid area, 8 px border excluded)."""
    m = valid.copy()
    m[:8], m[-8:], m[:, :8], m[:, -8:] = False, False, False, False
    a = np.abs(d)[m]
    return float(np.where(a > FLOOR, a - FLOOR, 0).mean())


def motion_metrics(f0, f1, bs=48):
    """Mean |f1 - warp(f0)| after the best global similarity transform (camera motion removed)."""
    f0, f1 = np.asarray(f0, dtype=np.float32), np.asarray(f1, dtype=np.float32)
    if f0.shape != (H, W) or f1.shape != (H, W) or bs < 2:
        raise ValueError("Motion QC requires two 270 by 480 grayscale frames.")
    A, bvec = [], []
    for y in range(0, H - bs + 1, bs):
        for x in range(0, W - bs + 1, bs):
            dy, dx, conf = block_shift(f0[y:y + bs, x:x + bs], f1[y:y + bs, x:x + bs])
            if conf < 0.08:
                continue
            X, Y = x + bs / 2 - W / 2, y + bs / 2 - H / 2
            A += [[1, 0, X, -Y], [0, 1, Y, X]]
            bvec += [-dx, -dy]
    p = np.zeros(4)
    if len(A) >= 8:  # robust fit: drop blocks that disagree (moving objects, bad correlations), refit
        A, bvec = np.array(A, float), np.array(bvec, float)
        keep = np.ones(len(A) // 2, bool)
        for _ in range(4):
            rows_ = np.repeat(keep, 2)
            if rows_.sum() < 8:
                break
            p = np.linalg.lstsq(A[rows_], bvec[rows_], rcond=None)[0]
            err = np.hypot(*(A @ p - bvec).reshape(-1, 2).T)
            keep = err <= max(0.35, 2.0 * np.median(err[keep]))
    def cost(c):
        wv, valid = warp_similarity(f0, c)
        m = valid.copy()
        m[:8], m[-8:], m[:, :8], m[:, -8:] = False, False, False, False
        return float(np.abs(f1 - wv)[m].mean()) if m.sum() >= 0.3 * m.size else 1e9

    best_p = min((np.asarray(p, float), np.zeros(4)), key=cost)
    best = cost(best_p)
    steps = np.array([0.3, 0.3, 0.0015, 0.0015])
    for _ in range(4):  # coordinate refinement of the camera model (minimises intensity residual)
        for k in range(4):
            for sgn in (1, -1):
                c = best_p.copy()
                c[k] += sgn * steps[k]
                v = cost(c)
                if v < best:
                    best, best_p = v, c
        steps /= 2
    if best >= 1e9:
        best = None
        area = 0.0
    else:
        wv, valid = warp_similarity(f0, best_p)
        best = excess(f1 - wv, valid)
        m = valid.copy()
        m[:8], m[-8:], m[:, :8], m[:, -8:] = False, False, False, False
        area = float((np.abs(f1 - wv)[m] > AREA_DIFF).mean())  # share of pixels that really moved
    raw = excess(f1 - f0, np.ones_like(f0, bool))
    return (best if best is not None else raw), raw, area


REAL_AREA = 0.004    # or: at least 0.4 % of the frame really moving (localized action: a gesture)
AREA_DIFF = 10.0     # a pixel "moved" if it differs by more than this after camera compensation (0-255, blurred)
