"""识音 Skill 冒烟测试：和弦解析 / 小节对齐 / 变调夹 / 报告渲染 / 端到端。

跑法：
    python -m unittest discover -s tests -v
"""

import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import chordsheet  # noqa: E402
import notes_engine  # noqa: E402
import report  # noqa: E402


class ChordParsingTest(unittest.TestCase):
    def test_basic_qualities(self):
        cases = {
            "A:maj": "A",
            "F#:min": "F#m",
            "C:maj7": "Cmaj7",
            "D:min7": "Dm7",
            "E:7": "E7",
            "B:hdim7": "Bm7b5",
            "C:sus4(b7)": "C7sus4",
            "G:13": "G13",
        }
        for raw, expected in cases.items():
            self.assertEqual(chordsheet.parse_chord(raw)["display"], expected, raw)

    def test_slash_bass(self):
        self.assertEqual(chordsheet.parse_chord("C:maj/3")["display"], "C/E")
        self.assertEqual(chordsheet.parse_chord("A:min/b7")["display"], "Am/G")
        self.assertEqual(chordsheet.parse_chord("C:maj/5")["display"], "C/G")
        # 低音等于根音时不显示斜杠
        self.assertEqual(chordsheet.parse_chord("C:maj/1")["display"], "C")

    def test_no_chord(self):
        self.assertIsNone(chordsheet.parse_chord("N"))
        self.assertIsNone(chordsheet.parse_chord(""))

    def test_transpose(self):
        parsed = chordsheet.parse_chord("F#:min")
        self.assertEqual(chordsheet.transpose_chord(parsed, -2)["display"], "Em")
        parsed = chordsheet.parse_chord("A:maj")
        self.assertEqual(chordsheet.transpose_chord(parsed, 2)["display"], "B")

    def test_roman_numerals(self):
        key_tonic, mode = 6, "minor"  # F# minor
        cases = {"A:maj": "III", "B:min": "iv", "C#:min": "v", "D:maj": "VI", "E:maj": "VII", "F#:min": "i"}
        for raw, expected in cases.items():
            value = chordsheet.roman_numeral(chordsheet.parse_chord(raw), key_tonic, mode)
            self.assertEqual(value, expected, "%s -> %s" % (raw, value))

    def test_capo(self):
        self.assertEqual(chordsheet.suggest_capo(6, "minor")["capo"], 2)   # F#m -> Em 指法
        self.assertEqual(chordsheet.suggest_capo(0, "major")["capo"], 0)   # C 不用夹
        self.assertEqual(chordsheet.suggest_capo(2, "minor")["capo"], 0)   # Dm 不用夹


class BarAlignmentTest(unittest.TestCase):
    def test_bars_and_chart(self):
        chords = [
            {"start": 0.0, "end": 2.0, "chord": "C:maj"},
            {"start": 2.0, "end": 4.0, "chord": "A:min"},
            {"start": 4.0, "end": 6.0, "chord": "F:maj"},
            {"start": 6.0, "end": 8.0, "chord": "G:maj"},
        ]
        beats = [i * 0.5 for i in range(16)]
        downbeats = [0.0, 2.0, 4.0, 6.0]
        bars = chordsheet.build_bars(chords, beats, downbeats, 8.0, "4/4")
        self.assertEqual([bar["chord"] for bar in bars], ["C", "Am", "F", "G"])
        lines = chordsheet.chart_lines(bars, per_line=4)
        self.assertEqual(lines[0]["text"], "| C | Am | F | G |")

    def test_progression_compression(self):
        self.assertEqual(
            chordsheet.compress_progression(["C", "C", "G", "Am", "Am", "F"]),
            ["C", "G", "Am", "F"],
        )


class NotesSummaryTest(unittest.TestCase):
    def test_summarize(self):
        notes = [
            {"pitch": 60, "onset": 0.0, "offset": 0.5, "velocity": 0.8},
            {"pitch": 64, "onset": 0.2, "offset": 0.7, "velocity": 0.6},
            {"pitch": 67, "onset": 4.0, "offset": 5.0, "velocity": 0.9},
        ]
        meta = notes_engine.summarize(notes, {"engine": "basic-pitch"})
        self.assertEqual(meta["count"], 3)
        self.assertEqual(meta["pitch_min"], 60)
        self.assertEqual(meta["pitch_max"], 67)
        self.assertEqual(meta["polyphony"], 2)
        self.assertAlmostEqual(meta["density"], 3 / 4.0, places=2)
        self.assertEqual(sum(meta["pitch_classes"]), 3)

    def test_empty(self):
        meta = notes_engine.summarize([])
        self.assertEqual(meta["count"], 0)
        self.assertEqual(meta["pitch_classes"], [0] * 12)

    def test_midi_name(self):
        self.assertEqual(notes_engine.midi_to_name(60), "C4")
        self.assertEqual(notes_engine.midi_to_name(28), "E1")
        self.assertEqual(notes_engine.midi_to_name(None), "-")


class ReportTest(unittest.TestCase):
    def _analysis(self):
        return {
            "schema": "shiyin.analysis/1",
            "generated_at": "2026-12-06T00:00:00+08:00",
            "engine": {"beats": "librosa", "chords": "chroma-template"},
            "source": {"filename": "test.mp3", "title": "测试", "duration": 30.0},
            "key": {"display": "C 大调", "relative": "A 小调", "confidence": 0.8,
                    "tonic_pc": 0, "mode": "major", "prefer_flats": False,
                    "evidence": {"note": None}},
            "tempo": {"bpm": 120.0, "time_signature": "4/4", "beat_count": 60,
                      "downbeat_count": 15, "stability": {"stability": 0.9, "cv": 0.1}},
            "beats": [0.5] * 60,
            "downbeats": [2.0] * 15,
            "chords": [{"start": 0, "end": 2, "chord": "C:maj", "display": "C", "roman": "I"}],
            "tracks": {"mix": {"notes": [
                {"pitch": 60, "onset": 0.0, "offset": 0.5, "velocity": 0.8},
                {"pitch": 64, "onset": 0.6, "offset": 1.0, "velocity": 0.7},
            ]}},
            "notes_meta": {"count": 2, "pitch_min": 60, "pitch_max": 64, "density": 2.0,
                           "polyphony": 1, "median_duration": 0.3,
                           "pitch_classes": [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 1]},
            "chord_stats": {"unique": ["C", "G"], "top": [{"chord": "C", "count": 2}],
                            "loops": [{"chords": ["C", "G", "Am", "F"], "count": 2}]},
            "sections": [{
                "id": "s1", "label": "前奏", "en": "Intro", "start": 0, "end": 30,
                "duration": 30, "rms_dbfs": -20, "progression": ["C", "G"],
                "chart": [{"start": 0, "end": 8, "bar_from": 1, "bar_to": 4, "text": "| C | G | Am | F |"}],
            }],
            "bars": [{"index": 1, "start": 0, "end": 2, "chord": "C", "roman": "I"}],
            "capo": {"capo": 0, "shape_key": "C", "note": "原调即可", "chart": []},
            "loudness": {"lufs": -14.0, "peak_dbfs": -0.1, "rms_dbfs": -14.0, "lra": 8.0, "crest_db": 13.9},
            "timbre": {"spectral_centroid_hz": 2000, "spectral_rolloff_hz": 5000,
                       "spectral_flatness": 0.1, "zero_crossing_rate": 0.05,
                       "tuning_cents": 1.0, "bands": {"low": 0.3, "mid": 0.6, "high": 0.1, "air": 0.0}},
            "warnings": [],
            "stats": {"elapsed_sec": 10.0},
            "paid": {"site": "https://shiyin.notalabs.cn", "features": []},
        }

    def test_build(self):
        text = report.build(self._analysis())
        self.assertIn("测试", text)
        self.assertIn("C 大调", text)
        self.assertIn("| C | G | Am | F |", text)
        self.assertIn("音符转写", text)
        self.assertIn("https://shiyin.notalabs.cn", text)

    def test_summary(self):
        line = report.summary_line(self._analysis())
        self.assertIn("120.0 BPM", line)
        self.assertIn("0:30", line)


def _write_wav(path, seconds=6.0, sample_rate=22050, freq=220.0):
    frames = int(seconds * sample_rate)
    with wave.open(path, "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        data = bytearray()
        for index in range(frames):
            value = int(0.3 * 32767 * math.sin(2 * math.pi * freq * index / sample_rate))
            data += struct.pack("<h", value)
        handle.writeframes(bytes(data))


class EndToEndTest(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("SHIYIN_E2E"), "设置 SHIYIN_E2E=1 才跑端到端（需要 librosa）")
    def test_analyze_short_wav(self):
        with tempfile.TemporaryDirectory() as workdir:
            audio = os.path.join(workdir, "tone.wav")
            out_dir = os.path.join(workdir, "out")
            _write_wav(audio)
            command = [
                sys.executable, os.path.join(SCRIPTS, "analyze_song.py"),
                "--audio", audio, "--out", out_dir,
                "--fast", "--no-chords", "--no-loudness",
            ]
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    timeout=300, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace")[-2000:])
            analysis_path = os.path.join(out_dir, "analysis.json")
            self.assertTrue(os.path.exists(analysis_path))
            with open(analysis_path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            self.assertEqual(data["schema"], "shiyin.analysis/1")
            for key in ("source", "key", "tempo", "sections", "paid", "stats"):
                self.assertIn(key, data)
            self.assertAlmostEqual(data["source"]["duration"], 6.0, delta=0.5)


if __name__ == "__main__":
    unittest.main()
