"""Overlay six constant-curvature guide trajectories on one ground-plane BEV."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from .generate_real_bev import Grid, write_manifest

OVERVIEW_TILE_WIDTH = 405
MANEUVERS = (
    ("01_forward_straight", "Forward straight", 1, 0),
    ("02_forward_left", "Forward left", 1, 1),
    ("03_forward_right", "Forward right", 1, -1),
    ("04_reverse_straight", "Reverse straight", -1, 0),
    ("05_reverse_left", "Reverse left", -1, 1),
    ("06_reverse_right", "Reverse right", -1, -1),
)


def trace_edges(args, motion, steering):
    # Signed travel reverses the yaw change while keeping the steering direction.
    distance = np.linspace(0.0, motion * args.distance, 501)
    curvature = steering / args.radius
    yaw = curvature * distance
    if steering:
        axle_x = args.rear_axle_x + np.sin(yaw) / curvature
        axle_y = (1.0 - np.cos(yaw)) / curvature
    else:
        axle_x = args.rear_axle_x + distance
        axle_y = np.zeros_like(distance)
    bumper = args.front_x if motion > 0 else args.rear_x
    longitudinal_offset = bumper - args.rear_axle_x
    corners = []
    for lateral_offset in (args.width / 2, -args.width / 2):
        x = axle_x + longitudinal_offset * np.cos(yaw) - lateral_offset * np.sin(yaw)
        y = axle_y + longitudinal_offset * np.sin(yaw) + lateral_offset * np.cos(yaw)
        corners.append(np.column_stack((x, y)))
    return corners


def pixel_points(path, grid):
    coordinates = np.asarray((grid.y_max, grid.x_max)) - path[:, ::-1]
    return coordinates * grid.pixels_per_meter


def write_image(path, image):
    ok, buffer = cv2.imencode(path.suffix, image)
    if not ok:
        raise OSError(f"Could not encode {path}")
    path.write_bytes(buffer.tobytes())


def make_overview(panels, case, timestamp):
    height, tile_width = panels[0][1].shape[:2]
    width = OVERVIEW_TILE_WIDTH
    margin, gap, caption = 20, 14, 34
    top = 84
    canvas = np.full(
        (
            top + 2 * (height + caption) + gap + margin,
            3 * width + 2 * gap + 2 * margin,
            3,
        ),
        (25, 23, 22),
        dtype=np.uint8,
    )
    font = cv2.FONT_HERSHEY_SIMPLEX
    ink = (238, 239, 242)
    cv2.putText(
        canvas, "BEV trajectory guides", (margin, 34), font, 0.88, ink, 2, cv2.LINE_AA
    )
    cv2.putText(
        canvas,
        f"{case}  |  {timestamp}",
        (margin, 62),
        font,
        0.56,
        (185, 187, 192),
        1,
        cv2.LINE_AA,
    )
    for index, (title, image) in enumerate(panels):
        row, column = divmod(index, 3)
        x = margin + column * (width + gap)
        y = top + row * (height + caption + gap)
        cv2.putText(canvas, title, (x, y + 20), font, 0.65, ink, 1, cv2.LINE_AA)
        y += caption
        x += (width - tile_width) // 2
        canvas[y : y + height, x : x + tile_width] = image
    return canvas


def run(args):
    dimensions = (
        args.distance,
        args.radius,
        args.width,
        args.front_x,
        args.rear_x,
        args.rear_axle_x,
    )
    if not all(math.isfinite(value) for value in dimensions):
        raise ValueError("All dimensions must be finite.")
    if min(args.distance, args.radius, args.width) <= 0:
        raise ValueError("Distance, radius and width must be positive.")
    if not args.rear_x < args.rear_axle_x < args.front_x:
        raise ValueError("Rear-axle X must lie between the bumper X coordinates.")

    output = args.output_dir.resolve()
    if output.exists():
        raise ValueError(
            f"Output directory already exists: {output}. Choose a fresh output path."
        )

    bev = args.bev.absolute()
    manifest_path = bev.with_name("bev_manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    matches = [frame for frame in manifest["frames"] if frame["bev"] == bev.name]
    if len(matches) != 1:
        raise ValueError(f"Expected one frame for {bev.name} in {manifest_path}.")
    timestamp = matches[0]["timestamp_us"]
    grid_meta = manifest["grid"]
    grid = Grid(
        grid_meta["x_min"],
        grid_meta["x_max"],
        grid_meta["y_min"],
        grid_meta["y_max"],
        grid_meta["pixels_per_meter"],
    )
    grid.validate()
    source = bev.read_bytes()
    base = cv2.imdecode(np.frombuffer(source, np.uint8), cv2.IMREAD_COLOR)
    if (
        base is None
        or base.shape[:2] != grid.shape
        or grid.shape != (grid_meta["height_px"], grid_meta["width_px"])
        or grid_meta["z_m"] != 0
    ):
        raise ValueError(f"Expected {bev} to match the recorded Z=0 grid.")
    thickness = max(2, round(0.05 * grid.pixels_per_meter))
    height, width = grid.shape
    scale = min(OVERVIEW_TILE_WIDTH / width, 527 / height)
    tile_size = (max(1, round(width * scale)), max(1, round(height * scale)))
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".guides-", dir=output.parent) as staging:
        out = Path(staging) / "rendered"
        out.mkdir()
        panels, records = [], []
        for name, title, motion, steering in MANEUVERS:
            edges = trace_edges(args, motion, steering)
            points = [
                np.rint(pixel_points(edge, grid) * 16).astype(np.int32)
                for edge in edges
            ]
            marked = base.copy()
            cv2.polylines(
                marked, points, False, (7, 12, 255), thickness, cv2.LINE_AA, shift=4
            )
            filename = f"{name}.png"
            write_image(out / filename, marked)
            thumbnail = cv2.resize(marked, tile_size, interpolation=cv2.INTER_AREA)
            panels.append((title, thumbnail))
            records.append(
                {
                    "image": filename,
                    "start_corners_xy_m": [edge[0].tolist() for edge in edges],
                    "end_corners_xy_m": [edge[-1].tolist() for edge in edges],
                }
            )
        write_image(
            out / "overview.png",
            make_overview(panels, bev.parent.name, timestamp),
        )
        metadata = {
            "base_bev": str(bev),
            "base_bev_sha256": hashlib.sha256(source).hexdigest(),
            "timestamp_us": timestamp,
            "grid": grid_meta,
            "model": "Constant curvature at rear axle; guide lines trace the leading bumper corners",
            "parameters": {
                "rear_axle_travel_m": args.distance,
                "rear_axle_turn_radius_m": args.radius,
                "approximate_width_m": args.width,
                "approximate_front_bumper_x_m": args.front_x,
                "approximate_rear_bumper_x_m": args.rear_x,
                "assumed_rear_axle_x_m": args.rear_axle_x,
            },
            "maneuvers": records,
        }
        write_manifest(out / "manifest.json", metadata)
        out.rename(output)
    print(f"6 BEV trajectory guides saved to {output}", flush=True)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    parser.add_argument("bev", type=Path, help="BEV PNG beside its bev_manifest.json")
    parser.add_argument(
        "--output-dir", required=True, type=Path, help="New output directory"
    )
    parser.add_argument(
        "--distance", type=float, default=3.75, help="Rear-axle travel, metres"
    )
    parser.add_argument(
        "--radius", type=float, default=5.0, help="Rear-axle turning radius, metres"
    )
    parser.add_argument("--width", type=float, default=1.84, help="Guide width, metres")
    parser.add_argument(
        "--front-x", type=float, default=4.10, help="Front bumper X, metres"
    )
    parser.add_argument(
        "--rear-x", type=float, default=-1.22, help="Rear bumper X, metres"
    )
    parser.add_argument(
        "--rear-axle-x", type=float, default=0.0, help="Initial rear-axle X, metres"
    )
    try:
        run(parser.parse_args())
    except (OSError, KeyError, ValueError, cv2.error) as error:
        print(f"BEV trajectory error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
