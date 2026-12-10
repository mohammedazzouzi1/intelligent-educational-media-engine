import unittest

import numpy as np

from edu_media_engine.quality import motion as q


def texture(seed=0):
    rng = np.random.default_rng(seed)
    f = np.fft.fft2(rng.standard_normal((q.H, q.W)))
    fy, fx = np.meshgrid(np.fft.fftfreq(q.H), np.fft.fftfreq(q.W), indexing='ij')
    img = np.fft.ifft2(f / (1 + (np.hypot(fx, fy) * 40) ** 2)).real
    return ((img - img.min()) / (img.max() - img.min()) * 200 + 20).astype(np.float32)


class MotionMetricTest(unittest.TestCase):
    def test_still_is_static(self):
        img = texture()
        r, raw, area = q.motion_metrics(img, img.copy())
        self.assertLess(r, 0.05)
        self.assertLess(raw, 0.05)

    def test_zoom_and_pan_on_still_is_camera_only(self):
        img = texture(1)
        for p in [(0, 0, 0.006, 0), (1.5, -1.0, 0.0, 0), (0.8, 0.5, 0.004, 0.002)]:
            moved, _ = q.warp_similarity(img, p)
            r, raw, area = q.motion_metrics(img, moved)
            self.assertLess(r, q.REAL_MOTION, p)
            self.assertLess(area, q.REAL_AREA / 2, p)
            self.assertGreater(raw, q.REAL_MOTION, p)  # the frame did change (camera move)

    def test_grain_on_zooming_still_is_not_motion(self):
        img = texture(4)
        moved, _ = q.warp_similarity(img, (0.5, 0.3, 0.005, 0))
        rng = np.random.default_rng(5)
        f0, f1 = (q.smooth(x + rng.normal(0, 5, x.shape).astype(np.float32)[None])[0] for x in (img, moved))
        residual, _, area = q.motion_metrics(f0, f1)
        self.assertLess(residual, q.REAL_MOTION)
        self.assertLess(area, q.REAL_AREA)

    def test_moving_objects_detected(self):
        img = texture(2)
        f0, f1 = img.copy(), img.copy()
        rng = np.random.default_rng(3)
        for _ in range(25):  # objects moving independently
            y, x = rng.integers(20, q.H - 40), rng.integers(20, q.W - 40)
            f0[y:y + 18, x:x + 18] = 240
            dy, dx = rng.integers(-6, 7, 2)
            f1[y + dy:y + dy + 18, x + dx:x + dx + 18] = 240
        r, _, area = q.motion_metrics(f0, f1)
        self.assertGreater(r, q.REAL_MOTION)
        self.assertGreater(area, q.REAL_AREA)

    def test_small_gesture_detected_by_area(self):
        img = texture(6)
        f0, f1 = img.copy(), img.copy()
        f0[300:330, 120:126] = 235          # a thin 'arm' that swings (~0.5 % of the frame)
        f1[300:306, 120:150] = 235
        f0[200:240, 100:130] = 30; f1[205:245, 104:134] = 30  # a small body that shifts
        _, _, area = q.motion_metrics(f0, f1)
        self.assertGreater(area, q.REAL_AREA)


if __name__ == '__main__':
    unittest.main()
