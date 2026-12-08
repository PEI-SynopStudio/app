import math
from itertools import accumulate, cycle, islice

import av
import numpy as np
import pytest

from app.core.config import AspectRatioEnum, JobErrorCodeEnum
from app.core.exceptions import MediaRejectedError
from app.schemas.render import RenderPart
from app.services.video.render import RenderTarget, render_clip
from timed_media import (
    AMPLITUDE,
    FRAME_RATE,
    SAMPLE_RATE,
    TONE_FREQUENCY,
    audio_samples,
    beep_times,
    colours,
    expected_beeps,
    frame_numbers,
    shown_number,
    source_time,
    write_timed_video,
)

CONTAINERS = [
    ("mp4", "h264", "aac"),
    ("mov", "h264", "aac"),
    ("mkv", "hevc", "opus"),
    ("webm", "libvpx-vp9", "libopus"),
    ("avi", "h264", "mp3"),
]
# Three parts cut in the middle of groups of pictures; the third comes from before the second.
PARTS = [(1.37, 3.11), (6.02, 7.5), (4.4, 5.2)]
# The MP3 encoder of the AVI sample delays its own audio by 23 ms; with the other codecs the error is under 2 ms.
BEEP_TOLERANCE_SECONDS = 0.03
# One AAC frame of 1024 samples.
AUDIO_LENGTH_TOLERANCE_SECONDS = 0.025


def targets(tmp_path):
    return [
        RenderTarget(aspect_ratio=AspectRatioEnum.LANDSCAPE, width=320, height=180, path=tmp_path / "landscape.mp4"),
        RenderTarget(aspect_ratio=AspectRatioEnum.PORTRAIT, width=180, height=320, path=tmp_path / "portrait.mp4"),
    ]


def render(source, parts, outputs, **options):
    return render_clip(source, [RenderPart(start=start, end=end) for start, end in parts], outputs, **options)


@pytest.mark.parametrize("extension,video_codec,audio_codec", CONTAINERS)
def test_the_clip_shows_and_plays_exactly_its_parts(tmp_path, extension, video_codec, audio_codec):
    source = write_timed_video(tmp_path / f"source.{extension}", 10, video_codec, audio_codec)
    outputs = targets(tmp_path)

    result = render(source, PARTS, outputs)

    clip_seconds = sum(end - start for start, end in PARTS)
    for output in outputs:
        frames = frame_numbers(output.path)
        assert len(frames) == math.ceil(clip_seconds * FRAME_RATE)
        for time, number in frames:
            assert number == shown_number(source_time(PARTS, result.part_starts, time)), (output.aspect_ratio, time)
        beeps, wanted = beep_times(output.path), expected_beeps(PARTS, result.part_starts)
        assert len(beeps) == len(wanted)
        assert all(abs(beep - want) <= BEEP_TOLERANCE_SECONDS for beep, want in zip(beeps, wanted))
        samples, _ = audio_samples(output.path)
        assert abs(len(samples) / SAMPLE_RATE - clip_seconds) <= AUDIO_LENGTH_TOLERANCE_SECONDS


def test_the_result_tells_where_each_part_starts(tmp_path):
    source = write_timed_video(tmp_path / "source.mp4", 10)

    result = render(source, PARTS, targets(tmp_path))

    assert result.part_starts == pytest.approx([0.0, 1.74, 3.22])
    assert (result.duration_seconds, result.frame_rate) == (pytest.approx(4.02), FRAME_RATE)


def test_a_variable_frame_rate_source_comes_out_at_a_constant_rate(tmp_path):
    times_ms = list(accumulate(islice(cycle((20, 40, 40, 66, 100)), 200), initial=0))
    source = write_timed_video(tmp_path / "source.mkv", 10, frame_times_ms=times_ms)
    outputs = targets(tmp_path)

    result = render(source, PARTS, outputs)

    starts = [time / 1000 for time in times_ms]
    frames = frame_numbers(outputs[0].path)
    assert [time for time, _ in frames] == pytest.approx([n / result.frame_rate for n in range(len(frames))])
    for time, number in frames:
        assert number == shown_number(source_time(PARTS, result.part_starts, time), starts)


def test_parts_at_both_ends_of_the_source(tmp_path):
    source = write_timed_video(tmp_path / "source.mp4", 10)
    parts = [(0.0, 1.0), (9.5, 10.0)]
    outputs = targets(tmp_path)

    result = render(source, parts, outputs)

    frames = frame_numbers(outputs[0].path)
    assert len(frames) == math.ceil(1.5 * FRAME_RATE)
    assert frames[0][1] == 0 and frames[-1][1] == 10 * FRAME_RATE - 1
    assert beep_times(outputs[0].path) == pytest.approx(expected_beeps(parts, result.part_starts), abs=0.002)


def test_the_joins_fade_instead_of_clicking(tmp_path):
    source = write_timed_video(tmp_path / "source.mp4", 10, tone=True)
    outputs = targets(tmp_path)

    result = render(source, PARTS, outputs)

    samples, _ = audio_samples(outputs[0].path)
    clean_step = AMPLITUDE * 2 * math.pi * TONE_FREQUENCY / SAMPLE_RATE
    assert np.max(np.abs(np.diff(samples))) < 2 * clean_step
    for join in result.part_starts[1:]:
        around = samples[round(join * SAMPLE_RATE) - 48:round(join * SAMPLE_RATE) + 48]
        assert np.max(np.abs(around)) < AMPLITUDE / 5


def test_each_format_is_a_centre_crop_of_the_source(tmp_path):
    source = write_timed_video(tmp_path / "source.mp4", 3, thirds=True)
    landscape, portrait = targets(tmp_path)

    render(source, [(0.5, 1.5)], [landscape, portrait])

    wide, tall = colours(landscape.path), colours(portrait.path)
    assert np.argmax(wide[:, 10].mean(axis=0)) == 0 and np.argmax(wide[:, -10].mean(axis=0)) == 2
    assert np.argmax(tall[:, 5].mean(axis=0)) == 1 and np.argmax(tall[:, -5].mean(axis=0)) == 1


def test_the_files_are_h264_and_aac_mp4_ready_for_the_web(tmp_path):
    source = write_timed_video(tmp_path / "source.mov", 3)
    outputs = targets(tmp_path)

    render(source, [(0.5, 1.5)], outputs)

    for output in outputs:
        with av.open(str(output.path)) as container:
            video, audio = container.streams.video[0], container.streams.audio[0]
            assert (video.codec_context.name, video.codec_context.width, video.codec_context.height) == (
                "h264", output.width, output.height,
            )
            assert video.codec_context.pix_fmt == "yuv420p"
            assert (audio.codec_context.name, audio.codec_context.sample_rate, audio.codec_context.channels) == (
                "aac", 48000, 2,
            )
        data = output.path.read_bytes()
        assert data.find(b"moov") < data.find(b"mdat")  # +faststart: playable before the download ends


def test_the_decorate_hook_gets_every_frame_with_its_clip_time(tmp_path):
    source = write_timed_video(tmp_path / "source.mp4", 3)
    outputs = targets(tmp_path)
    calls = []

    def decorate(frame, clip_seconds, target):
        calls.append((target.aspect_ratio, clip_seconds))
        return frame

    render(source, [(0.5, 1.5)], outputs, decorate=decorate)

    times = [n / FRAME_RATE for n in range(FRAME_RATE)]
    for ratio in AspectRatioEnum:
        assert [seconds for kind, seconds in calls if kind == ratio] == pytest.approx(times)


def test_progress_reaches_100_and_can_stop_the_render(tmp_path):
    source = write_timed_video(tmp_path / "source.mp4", 3)
    reports = []

    render(source, [(0.5, 1.5)], targets(tmp_path), on_progress=reports.append)

    assert reports == sorted(reports) and reports[-1] == 100.0

    class Stop(Exception):
        pass

    def stop_halfway(percent):
        if percent >= 50:
            raise Stop()

    with pytest.raises(Stop):
        render(source, [(0.5, 1.5)], targets(tmp_path / "stopped"), on_progress=stop_halfway)


def test_a_part_after_the_end_of_the_source_is_rejected(tmp_path):
    source = write_timed_video(tmp_path / "source.mp4", 3)

    with pytest.raises(ValueError):
        render(source, [(4.0, 5.0)], targets(tmp_path))


def test_a_missing_source_is_reported(tmp_path):
    with pytest.raises(FileNotFoundError):
        render(tmp_path / "missing.mp4", [(0.0, 1.0)], targets(tmp_path))


def test_a_source_without_audio_is_rejected(tmp_path, make_sample):
    with pytest.raises(MediaRejectedError) as error:
        render(make_sample("mp4", audio_codec=None), [(0.0, 1.0)], targets(tmp_path))

    assert error.value.code == JobErrorCodeEnum.NO_AUDIO_TRACK
