import shutil
import subprocess

import pytest

from data_pipeline.multimodal import clip_video, convert_audio, extract_frames, inspect_audio, inspect_video


@pytest.mark.ffmpeg
def test_real_silent_video_probe_decode_frames_clip_and_audio_resampling(tmp_path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg + ffprobe not installed or not on PATH")
    video = tmp_path / "silent.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=128x96:r=10",
            "-t",
            "1",
            "-an",
            str(video),
        ],
        check=True,
        timeout=30,
    )
    metadata = inspect_video(video)
    assert metadata["width"] == 128 and metadata["height"] == 96
    assert metadata["duration"] == pytest.approx(1, abs=0.1)
    assert metadata["fps"] == 10
    extract_frames(video, tmp_path / "frames", fps=2, max_frames=2)
    assert len(list((tmp_path / "frames").glob("*.png"))) == 2
    clip_video(video, tmp_path / "clip.mp4", 0, 0.5)
    assert inspect_video(tmp_path / "clip.mp4")["duration"] <= 0.7
    audio = tmp_path / "silence.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono", "-t", "1", str(audio)],
        check=True,
        timeout=30,
    )
    convert_audio(audio, tmp_path / "resampled.wav", 16000)
    assert inspect_audio(tmp_path / "resampled.wav")["sample_rate"] == 16000
    video.write_bytes(b"not a valid video")
    with pytest.raises(ValueError):
        inspect_video(video)
