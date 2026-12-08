"""Generate ground-plane BEV frames from calibrated challenge-case fisheye images."""

import argparse
from bisect import bisect_left
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
from zipfile import BadZipFile

import cv2
import numpy as np
import yaml

from .projection import ground_grid, project_fisheye_grid

CAMERAS = {"cam_9": "front", "cam_10": "left", "cam_11": "rear", "cam_12": "right"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
DEFAULT_CACHE = Path(__file__).resolve().parents[2] / "data/bev_2d/real_luts"
LUT_FORMAT = 1
FEATHER_PIXELS = 180.0


@dataclass(frozen=True)
class Grid:
    x_min: float
    x_max: float
    y_min: float
    y_max: float
    pixels_per_meter: int

    @property
    def shape(self):
        scale = self.pixels_per_meter
        return round((self.x_max - self.x_min) * scale), round(
            (self.y_max - self.y_min) * scale
        )

    def validate(self):
        extent = (
            (self.x_max - self.x_min) * self.pixels_per_meter,
            (self.y_max - self.y_min) * self.pixels_per_meter,
        )
        if (
            self.pixels_per_meter < 1
            or not np.isfinite(extent).all()
            or not all(0 < size < 32767 for size in self.shape)
        ):
            raise ValueError(
                "Use increasing grid bounds and a BEV width and height from 1 to 32766 pixels."
            )


@dataclass(frozen=True)
class Calibration:
    width: int
    height: int
    K: np.ndarray
    D: np.ndarray
    rotation: np.ndarray
    translation: np.ndarray
    roi: np.ndarray


def case_directories(source):
    if (source / "picture").is_dir():
        return [(Path(source.name), source)]
    pictures = {
        path
        for pattern in ("*/picture", "*/*/picture")
        for path in source.glob(pattern)
        if path.is_dir()
    }
    if not pictures:
        raise ValueError(f"No case picture directories found under {source}")
    return [(path.parent.relative_to(source), path.parent) for path in sorted(pictures)]


def image_index(picture_dir):
    images = {}
    for path in sorted(picture_dir.glob("*")):
        if (
            not path.is_file()
            or path.suffix.lower() not in IMAGE_EXTENSIONS
            or not path.stem.isdecimal()
        ):
            continue
        timestamp = int(path.stem)
        if timestamp in images:
            raise ValueError(
                f"Multiple files for timestamp {timestamp} in {picture_dir}"
            )
        images[timestamp] = path
    return images


def nearest_image(images, timestamps, anchor):
    index = bisect_left(timestamps, anchor)
    nearby = timestamps[max(0, index - 1) : index + 1]
    return images[min(nearby, key=lambda stamp: (abs(stamp - anchor), stamp))]


def select_image(camera, images, timestamps, anchor, views):
    record = views.get(camera.removeprefix("cam_"), {})
    listed_frame = record.get("frame")
    if listed_frame is None:
        return nearest_image(images, timestamps, anchor)
    name = Path(listed_frame).name
    image = images.get(int(Path(name).stem)) if Path(name).stem.isdecimal() else None
    if image is None or image.name != name:
        raise ValueError(f"{camera} manifest image missing: {name}")
    return image


def frame_plan(case, max_skew_us, only_timestamp):
    images = {camera: image_index(case / "picture" / camera) for camera in CAMERAS}
    missing = [camera for camera, entries in images.items() if not entries]
    if missing:
        reason = "No timestamped images for " + ", ".join(missing)
        return [], [{"reason": reason}]

    manifest_path = case / "manifest.json"
    moments = {}
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        moments = {
            int(key): value for key, value in manifest.get("moments", {}).items()
        }
    timestamps = {camera: sorted(entries) for camera, entries in images.items()}
    if only_timestamp is not None:
        anchors = [only_timestamp]
    else:
        anchors = sorted(moments) if moments else timestamps["cam_11"]

    frames, skipped, used = [], [], set()
    for anchor in anchors:
        moment = moments.get(anchor, {})
        try:
            sources = {
                camera: select_image(
                    camera,
                    images[camera],
                    timestamps[camera],
                    anchor,
                    moment.get("views", {}),
                )
                for camera in CAMERAS
            }
            actual = {camera: int(path.stem) for camera, path in sources.items()}
            skew = max(actual.values()) - min(actual.values())
            if skew > max_skew_us or any(
                abs(stamp - anchor) > max_skew_us for stamp in actual.values()
            ):
                raise ValueError(
                    f"Frame time difference exceeds {max_skew_us} us: {actual}"
                )
            if used.intersection(sources.values()):
                raise ValueError(
                    "A source frame is already assigned to an earlier moment"
                )
        except ValueError as error:
            skipped.append({"timestamp_us": anchor, "reason": str(error)})
            continue
        used.update(sources.values())
        distances = [
            item["dist_cm"] for item in moment.get("annotated", []) if "dist_cm" in item
        ]
        frames.append((anchor, sources, actual, skew, distances))
    return frames, skipped


def read_calibration(case, camera):
    path = case / "conf" / f"{camera}.yaml"
    fields = yaml.safe_load(path.read_text(encoding="utf-8-sig"))[camera]
    if fields["camera_model"] != "fisheye":
        raise ValueError(f"Expected a fisheye camera in {path}")

    def array(key, shape):
        value = np.array(fields[key]["data"], dtype=np.float64).reshape(shape)
        if not np.isfinite(value).all():
            raise ValueError(f"Non-finite {key} in {path}")
        return value

    width = int(fields["resolution"]["width"])
    height = int(fields["resolution"]["height"])
    fx, fy, cx, cy = array("intrinsics", (4,))
    if fx <= 0 or fy <= 0 or not (0 < width < 32767 and 0 < height < 32767):
        raise ValueError(f"Invalid intrinsics or resolution in {path}")
    K = np.array([[fx, 0, cx], [0, fy, cy], [0, 0, 1]])
    D = array("distortion_coeffs", (4, 1))
    R = array("rotation_veh2cam_matrix", (3, 3))
    t_key = (
        "tanslation_veh2cam_matrix"
        if "tanslation_veh2cam_matrix" in fields
        else "translation_veh2cam_matrix"
    )
    t = array(t_key, (3, 1))
    roi = np.rint(array("mask_roi", (-1, 2))).astype(np.int32)
    if (
        len(roi) < 3
        or not np.allclose(R.T @ R, np.eye(3), atol=1e-3)
        or np.linalg.det(R) < 0
    ):
        raise ValueError(f"Invalid camera rotation or mask polygon in {path}")
    return Calibration(width, height, K, D, R, t, roi)


def make_camera_lut(ground, calib):
    rvec, _ = cv2.Rodrigues(calib.rotation)
    uv = project_fisheye_grid(ground, rvec, calib.translation, calib.K, calib.D)
    R = calib.rotation
    depth = (
        ground[..., 0] * R[2, 0] + ground[..., 1] * R[2, 1] + calib.translation[2, 0]
    )
    valid = (depth > 0) & (uv[..., 0] >= 0) & (uv[..., 0] < calib.width - 1)
    valid &= (uv[..., 1] >= 0) & (uv[..., 1] < calib.height - 1)
    uv[~valid] = -1

    roi = np.zeros((calib.height, calib.width), dtype=np.uint8)
    cv2.fillPoly(roi, [calib.roi], 255)
    distance = cv2.distanceTransform(roi, cv2.DIST_L2, 3)
    raw_weight = np.minimum(distance / FEATHER_PIXELS, 1.0)
    weight = cv2.remap(raw_weight, uv, None, cv2.INTER_LINEAR)
    return uv, weight


def lut_key(grid, calibrations):
    parts = {
        "format": LUT_FORMAT,
        "grid": asdict(grid),
        "feather_pixels": FEATHER_PIXELS,
        "cameras": {},
    }
    for camera, calib in calibrations.items():
        parts["cameras"][camera] = {
            key: value.tolist() if isinstance(value, np.ndarray) else value
            for key, value in vars(calib).items()
        }
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def load_or_build_luts(grid, calibrations, cache_dir):
    key = lut_key(grid, calibrations)
    path = cache_dir / f"{key}.npz"
    if path.is_file():
        try:
            with np.load(path, allow_pickle=False) as data:
                luts = [
                    (data[f"{camera}_uv"], data[f"{camera}_weight"])
                    for camera in CAMERAS
                ]
                if all(
                    uv.shape == (*grid.shape, 2)
                    and weight.shape == grid.shape
                    and uv.dtype == weight.dtype == np.float32
                    for uv, weight in luts
                ):
                    print(f"Reusing LUT {path.name}", flush=True)
                    return luts, key
        except (OSError, ValueError, EOFError, KeyError, BadZipFile):
            pass
        print(f"Rebuilding invalid LUT {path.name}", flush=True)

    print(f"Building LUT {path.name}", flush=True)
    height, width = grid.shape
    ground = ground_grid(width, height, grid.pixels_per_meter, grid.x_max, grid.y_max)
    luts = [make_camera_lut(ground, calibrations[camera]) for camera in CAMERAS]
    arrays = {}
    for camera, (uv, weight) in zip(CAMERAS, luts):
        arrays[f"{camera}_uv"] = uv
        arrays[f"{camera}_weight"] = weight
    cache_dir.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        dir=cache_dir, prefix=".lut-", suffix=".npz", delete=False
    ) as temporary:
        temp_path = Path(temporary.name)
    try:
        np.savez_compressed(temp_path, **arrays)
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)
    return luts, key


def compose(sources, calibrations, luts, denominator):
    image = np.zeros((*denominator.shape[:2], 3), dtype=np.float32)
    for camera, (uv, weight) in zip(CAMERAS, luts):
        source = sources[camera]
        rgb = cv2.imdecode(
            np.frombuffer(source.read_bytes(), np.uint8), cv2.IMREAD_COLOR
        )
        calib = calibrations[camera]
        if rgb is None or rgb.shape[:2] != (calib.height, calib.width):
            raise ValueError(
                f"Image cannot be decoded or its size does not match the calibration: {source}"
            )
        image += cv2.remap(rgb, uv, None, cv2.INTER_LINEAR) * weight[..., None]
    np.divide(image, denominator, out=image)
    return np.rint(image).clip(0, 255).astype(np.uint8)


def write_manifest(path, data):
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def render_case(case, destination, grid, frames, luts, key, calibrations):
    destination.mkdir(parents=True, exist_ok=True)
    weight_sum = np.zeros(grid.shape, dtype=np.float32)
    for _, weights in luts:
        weight_sum += weights
    coverage = float(np.mean(weight_sum > 0.01))
    denominator = np.maximum(weight_sum[..., None], 1e-6)
    records = []
    for anchor, sources, actual, skew, distances in frames:
        name = f"{anchor}.png"
        output = destination / name
        image = compose(sources, calibrations, luts, denominator)
        encoded, png = cv2.imencode(".png", image)
        if not encoded:
            raise ValueError(f"Could not encode {output}")
        output.write_bytes(png.tobytes())
        records.append(
            {
                "timestamp_us": anchor,
                "bev": name,
                "rgb": {
                    camera: path.relative_to(case).as_posix()
                    for camera, path in sources.items()
                },
                "camera_timestamps_us": actual,
                "skew_us": skew,
                "annotation_distances_cm": distances,
            }
        )
    height, width = grid.shape
    return {
        "grid": {**asdict(grid), "width_px": width, "height_px": height, "z_m": 0},
        "cameras": CAMERAS,
        "lut_key": key,
        "covered_fraction": coverage,
        "covered_area_m2": coverage * width * height / grid.pixels_per_meter**2,
        "frames": records,
    }


def run(args):
    grid = Grid(*args.x_range, *args.y_range, args.pixels_per_meter)
    grid.validate()
    if args.max_skew_us < 0:
        raise ValueError("--max-skew-us must be nonnegative.")
    source = args.source.resolve()
    output = args.output_dir.resolve()
    if output.exists():
        raise ValueError(
            f"Output directory already exists: {output}. Choose a fresh output path."
        )
    cases = case_directories(source)
    output.parent.mkdir(parents=True, exist_ok=True)
    counts = {}
    skipped_cases = {}
    cv2.setNumThreads(4)
    with TemporaryDirectory(prefix=".bev-", dir=output.parent) as workspace:
        result = Path(workspace) / "result"
        result.mkdir()
        for relative, case in cases:
            frames, skipped = frame_plan(case, args.max_skew_us, args.timestamp)
            case_id = relative.as_posix()
            if skipped:
                print(
                    f"{case_id}: skipped {len(skipped)} input group(s); first issue: {skipped[0]['reason']}",
                    flush=True,
                )
            if not frames:
                skipped_cases[case_id] = skipped
                continue
            calibrations = {
                camera: read_calibration(case, camera) for camera in CAMERAS
            }
            luts, key = load_or_build_luts(grid, calibrations, args.cache_dir)
            destination = result / relative
            details = render_case(
                case, destination, grid, frames, luts, key, calibrations
            )
            details["skipped"] = skipped
            write_manifest(destination / "bev_manifest.json", details)
            counts[case_id] = len(frames)
            print(
                f"{case_id}: {len(frames)} BEV frames, {details['covered_fraction']:.1%} grid coverage",
                flush=True,
            )
        if not counts:
            raise ValueError("No complete four-camera frame groups were found.")
        write_manifest(
            result / "run_manifest.json",
            {
                "source": str(source),
                "max_skew_us": args.max_skew_us,
                "cases": counts,
                "skipped_cases": skipped_cases,
            },
        )
        result.rename(output)
    print(f"{sum(counts.values())} BEV frames saved to {output}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source",
        type=Path,
        help="Case directory or dataset root containing collections/cases",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
        help="New output directory for this run",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_CACHE,
        help="Reusable per-calibration LUT cache",
    )
    parser.add_argument(
        "--x-range",
        nargs=2,
        type=float,
        default=(-5.0, 8.0),
        metavar=("MIN", "MAX"),
        help="Rear/front bounds in metres",
    )
    parser.add_argument(
        "--y-range",
        nargs=2,
        type=float,
        default=(-5.0, 5.0),
        metavar=("MIN", "MAX"),
        help="Right/left bounds in metres",
    )
    parser.add_argument("--pixels-per-meter", type=int, default=100)
    parser.add_argument(
        "--max-skew-us",
        type=int,
        default=5_000,
        help="Maximum timestamp difference within a group",
    )
    parser.add_argument(
        "--timestamp", type=int, help="Process only this anchor timestamp"
    )
    args = parser.parse_args()
    try:
        run(args)
    except (OSError, KeyError, ValueError, cv2.error, yaml.YAMLError) as error:
        print(f"BEV error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
