"""Ground-grid and fisheye projection shared by the BEV entry points."""

import cv2
import numpy as np


def ground_grid(width, height, pixels_per_meter, x_max, y_max):
    """Return vehicle XYZ in BEV image order, with +X up and +Y left."""
    u, v = np.meshgrid(np.arange(width), np.arange(height))
    x = x_max - v / pixels_per_meter
    y = y_max - u / pixels_per_meter
    return np.stack((x, y, np.zeros_like(x)), axis=-1).astype(np.float32)


def project_fisheye_grid(ground, rvec, tvec, K, D):
    """Return raw-image UV coordinates for each grid point."""
    points = ground.reshape(-1, 1, 3)
    uv = np.empty((len(points), 2), dtype=np.float32)
    # OpenCV returns a Jacobian with every projection even when unused.
    batch_size = 100_000
    for start in range(0, len(points), batch_size):
        stop = min(start + batch_size, len(points))
        projected, jacobian = cv2.fisheye.projectPoints(
            points[start:stop], rvec, tvec, K, D
        )
        del jacobian
        uv[start:stop] = projected.reshape(-1, 2)
    return uv.reshape(*ground.shape[:2], 2)
