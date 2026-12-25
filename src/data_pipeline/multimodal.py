"""Local asset validation and transformations. No media or model is downloaded."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import wave


def resource_path(root: Path, name: str) -> Path:
    candidate = (root / name).resolve()
    if candidate == root or root not in candidate.parents:
        raise ValueError("resource escapes configured root")
    if not candidate.is_file():
        raise FileNotFoundError("resource not found")
    return candidate


def inspect_image(path: str | Path) -> dict:
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(path) as image:
        image.verify()
    with Image.open(path) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        width, height = image.size
        # Evaluate sharpness on a bounded thumbnail to avoid a second full-resolution float array.
        image.thumbnail((1024, 1024))
        grey = np.asarray(image.convert("L"), dtype=np.float32)
        if min(grey.shape) >= 3:
            laplacian = (
                -4 * grey[1:-1, 1:-1] + grey[:-2, 1:-1] + grey[2:, 1:-1] + grey[1:-1, :-2] + grey[1:-1, 2:]
            )
            sharpness = float(laplacian.var())
        else:
            sharpness = 0.0
        return {
            "width": width,
            "height": height,
            "aspect_ratio": max(width / height, height / width),
            "sharpness_laplacian_variance_thumbnail": sharpness,
        }


def transform_image(source, destination, size=(512, 512), crop=False, format=None):
    from PIL import Image, ImageOps

    destination = Path(destination)
    if Path(source).resolve() == destination.resolve():
        raise ValueError("image transform must use a different output path")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        image = ImageOps.fit(image, size) if crop else ImageOps.contain(image, size)
        image.save(destination, format=format)
    return inspect_image(destination)


def _tool(name):
    binary = shutil.which(name)
    if binary is None:
        raise RuntimeError(f"{name} is required; install FFmpeg and add it to PATH")
    return binary


def probe_media(path) -> dict:
    completed = subprocess.run(
        [_tool("ffprobe"), "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
        capture_output=True,
        timeout=60,
    )
    if completed.returncode:
        raise ValueError("ffprobe rejected media")
    return json.loads(completed.stdout)


def decode_check(path) -> None:
    completed = subprocess.run(
        [_tool("ffmpeg"), "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"],
        capture_output=True,
        timeout=120,
    )
    if completed.returncode:
        raise ValueError("media failed full decode")


def inspect_audio(path) -> dict:
    """PCM WAV streaming inspection; other codecs use ffprobe, librosa and FFmpeg."""
    import numpy as np

    if Path(path).suffix.lower() == ".wav":
        with wave.open(str(path), "rb") as handle:
            sample_rate, channels = handle.getframerate(), handle.getnchannels()
            frames, width = handle.getnframes(), handle.getsampwidth()
            if width not in {1, 2, 4}:
                raise ValueError("unsupported PCM width; use librosa adapter")
            silent, count = 0, 0
            while raw := handle.readframes(sample_rate):
                values = np.frombuffer(raw, dtype={1: "u1", 2: "<i2", 4: "<i4"}[width]).astype(np.float64)
                if width == 1:
                    values -= 128
                values /= 2 ** (width * 8 - 1)
                silent += int(np.count_nonzero(np.abs(values) < 0.01))
                count += len(values)
            if count != frames * channels:
                raise ValueError("truncated WAV frames")
            return {
                "sample_rate": sample_rate,
                "channels": channels,
                "duration": frames / sample_rate,
                "silence_ratio": silent / count if count else 1.0,
            }
    import librosa

    metadata = probe_media(path)
    decode_check(path)
    audio, sample_rate = librosa.load(path, sr=None, mono=False)
    return {
        "sample_rate": sample_rate,
        "channels": 1 if audio.ndim == 1 else len(audio),
        "duration": audio.shape[-1] / sample_rate,
        "silence_ratio": float((abs(audio) < 0.01).mean()),
        "format": metadata["format"]["format_name"],
    }


def inspect_video(path) -> dict:
    data = probe_media(path)
    decode_check(path)
    video = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
    if not video:
        raise ValueError("no video stream")
    numerator, denominator = video.get("avg_frame_rate", "0/1").split("/")
    return {
        "width": video["width"],
        "height": video["height"],
        "fps": float(numerator) / float(denominator) if float(denominator) else 0.0,
        "duration": float(data["format"].get("duration", video.get("duration", 0))),
    }


def convert_audio(source, destination, sample_rate=16000, channels=1):
    return _convert(source, destination, ["-ar", str(sample_rate), "-ac", str(channels)])


def clip_video(source, destination, start, duration):
    if start < 0 or duration <= 0:
        raise ValueError("invalid video interval")
    return _convert(source, destination, ["-ss", str(start), "-t", str(duration)])


def extract_frames(source, directory, fps=1.0, max_frames=100):
    if fps <= 0 or max_frames < 1:
        raise ValueError("invalid extraction limits")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    if any(directory.iterdir()):
        raise ValueError("frame output directory must be empty")
    return _convert(source, directory / "frame-%06d.png", ["-vf", f"fps={fps}", "-frames:v", str(max_frames)])


def _convert(source, destination, options):
    destination = Path(destination)
    if destination.resolve() == Path(source).resolve():
        raise ValueError("media conversion cannot overwrite source")
    destination.parent.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        [_tool("ffmpeg"), "-v", "error", "-n", "-i", str(source), *options, str(destination)],
        capture_output=True,
        timeout=180,
    )
    if completed.returncode:
        raise ValueError("FFmpeg conversion failed (existing output is not overwritten)")
    return str(destination)


def validate_resources(record, config):
    errors, metrics = [], []
    resources = list(record.get("resources", []))
    if record.get("image"):
        resources.append({"modality": "image", "path": record["image"]})
    for resource in resources:
        modality = resource["modality"]
        try:
            path = resource_path(Path(config["root"]), resource["path"])
            value = {"image": inspect_image, "audio": inspect_audio, "video": inspect_video}[modality](path)
            if modality == "image":
                if min(value["width"], value["height"]) < config["image_min_size"]:
                    errors.append("image_resolution")
                if value["aspect_ratio"] > config["image_max_aspect"]:
                    errors.append("image_aspect")
                if value["sharpness_laplacian_variance_thumbnail"] < config["image_min_sharpness"]:
                    errors.append("image_blur")
            if (
                modality == "audio"
                and config["audio_sample_rate"]
                and value["sample_rate"] != config["audio_sample_rate"]
            ):
                errors.append("audio_sample_rate")
            if (
                value.get("duration", 0)
                and config["max_duration"]
                and value["duration"] > config["max_duration"]
            ):
                errors.append("media_duration")
            metrics.append({"modality": modality, **value})
        except (OSError, ValueError, wave.Error):
            errors.append(f"invalid_{modality}_resource")
        # Missing tools/dependencies intentionally propagate: infrastructure failures are not bad data.
    return list(dict.fromkeys(errors)), metrics
