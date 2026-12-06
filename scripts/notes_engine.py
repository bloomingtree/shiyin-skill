"""Basic Pitch 本地音符转写（免费版）。

识音云端用 Demucs 分离后逐轨检测（paid）；本地免费版直接在**混合音轨**上跑
Spotify Basic Pitch，得到一份多声部音符序列，供钢琴卷帘查看。不分轨，
所以鼓点可能带来少量伪音符，报告和界面里都会标注。

模型：basic_pitch 0.4.0 自带的 ICASSP 2022 NMP（TensorFlow CPU）。
一首 3 分钟歌约 8-15 秒。
"""

import logging
import os
import warnings

LOG = logging.getLogger("shiyin.notes")

DEFAULT_ONSET_THRESHOLD = 0.5
DEFAULT_FRAME_THRESHOLD = 0.3
DEFAULT_MIN_NOTE_MS = 80.0
DEFAULT_MIN_FREQUENCY = 40.0    # E1，覆盖常见贝斯最低音
DEFAULT_MAX_FREQUENCY = 2100.0  # C7


class BasicPitchUnavailable(RuntimeError):
    pass


class BasicPitchEngine:
    def __init__(self):
        self._model = None

    def load(self):
        if self._model is not None:
            return self._model
        os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
        warnings.filterwarnings("ignore")

        # basic_pitch / tensorflow 在 import 阶段就会 print/log，先全局压掉
        previous_disable = logging.root.manager.disable
        logging.disable(logging.WARNING)
        try:
            from basic_pitch import ICASSP_2022_MODEL_PATH
            from basic_pitch.inference import Model
            logging.getLogger("basic_pitch").setLevel(logging.ERROR)
            logging.getLogger("tensorflow").setLevel(logging.ERROR)
            self._model = Model(ICASSP_2022_MODEL_PATH)
        except ImportError as exc:
            raise BasicPitchUnavailable(
                "basic_pitch 未安装或不可用：%s（pip install basic-pitch[tf]）" % exc
            )
        finally:
            logging.disable(previous_disable)
        return self._model

    def transcribe(self, audio_path,
                   onset_threshold=DEFAULT_ONSET_THRESHOLD,
                   frame_threshold=DEFAULT_FRAME_THRESHOLD,
                   min_note_ms=DEFAULT_MIN_NOTE_MS,
                   min_frequency=DEFAULT_MIN_FREQUENCY,
                   max_frequency=DEFAULT_MAX_FREQUENCY):
        """返回 (notes, meta)。notes 按 onset 排序，字段与识音 tracks.notes 同构。"""
        model = self.load()
        from basic_pitch.inference import predict

        import contextlib
        import io

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            _, _, events = predict(
                str(audio_path),
                model,
                onset_threshold=float(onset_threshold),
                frame_threshold=float(frame_threshold),
                minimum_note_length=float(min_note_ms),
                minimum_frequency=float(min_frequency),
                maximum_frequency=float(max_frequency),
                multiple_pitch_bends=False,
                melodia_trick=True,
            )

        notes = []
        for event in events:
            start, end, pitch, amplitude = event[0], event[1], event[2], event[3]
            if end is None or start is None:
                continue
            start = float(start)
            end = float(end)
            if end <= start:
                continue
            notes.append({
                "pitch": int(pitch),
                "onset": round(start, 4),
                "offset": round(end, 4),
                "velocity": round(max(0.0, min(1.0, float(amplitude))), 3),
            })
        notes.sort(key=lambda note: (note["onset"], note["pitch"]))

        meta = summarize(notes, {
            "engine": "basic-pitch",
            "model": "icassp_2022_nmp",
            "full_mix": True,
            "params": {
                "onset_threshold": onset_threshold,
                "frame_threshold": frame_threshold,
                "min_note_ms": min_note_ms,
                "min_frequency": min_frequency,
                "max_frequency": max_frequency,
            },
        })
        return notes, meta


def summarize(notes, meta=None):
    """音符统计：数量、音域、密度、复音数、音级分布。"""
    from collections import Counter

    meta = dict(meta or {})
    if not notes:
        meta.update({
            "count": 0, "pitch_min": None, "pitch_max": None,
            "median_duration": None, "density": 0, "polyphony": 0,
            "pitch_classes": [0] * 12,
        })
        return meta

    pitches = [note["pitch"] for note in notes]
    durations = sorted(note["offset"] - note["onset"] for note in notes)
    median_duration = durations[len(durations) // 2]
    last_onset = max(note["onset"] for note in notes)
    span = max(0.1, last_onset - min(note["onset"] for note in notes))
    pitch_classes = Counter(pitch % 12 for pitch in pitches)

    # 最大复音数（同一时刻最多几个音在响）
    events = []
    for note in notes:
        events.append((note["onset"], 1))
        events.append((note["offset"], -1))
    events.sort()
    current = 0
    polyphony = 0
    for _, delta in events:
        current += delta
        polyphony = max(polyphony, current)

    meta.update({
        "count": len(notes),
        "pitch_min": min(pitches),
        "pitch_max": max(pitches),
        "median_duration": round(median_duration, 3),
        "density": round(len(notes) / span, 2),
        "polyphony": polyphony,
        "pitch_classes": [pitch_classes.get(index, 0) for index in range(12)],
    })
    return meta


NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def midi_to_name(pitch):
    if pitch is None:
        return "-"
    return "%s%d" % (NOTE_NAMES[int(pitch) % 12], int(pitch) // 12 - 1)
