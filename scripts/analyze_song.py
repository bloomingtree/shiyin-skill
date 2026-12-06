"""识音本地免费分析：一首歌 -> analysis.json / report.md / chords.md / chords.csv。

用法（必须用带 librosa + torch 的 Python 3.10/3.11 运行）：
    python analyze_song.py --audio "D:\\Music\\song.mp3" --out "D:\\out\\song"

设计原则：
- 只用本机开源模型，不调用识音云端、不消耗额度；
- 每一步都可降级，失败写进 warnings，绝不编造和弦或节拍；
- 输出结构与识音乐理分析（beats/chords/key/sections）保持同构，方便以后接云端接口。
"""

import argparse
import json
import logging
import os
import sys
import time
import warnings
from collections import Counter
from datetime import datetime

warnings.filterwarnings("ignore")

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import chordsheet
import report
import theory_engines as engines

VERSION = "1.1.0"
SITE = "https://shiyin.notalabs.cn"
PAID_FEATURES = [
    {"key": "stems", "name": "四轨分离", "url": SITE + "/separate"},
    {"key": "notes", "name": "分轨后的逐轨音符（更干净）", "url": SITE + "/"},
    {"key": "midi", "name": "MIDI 导出（专业版）", "url": SITE + "/pricing"},
    {"key": "sheet", "name": "乐谱 / MusicXML", "url": SITE + "/audio-to-sheet-music"},
]


def setup_stdout():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def log(message):
    print(message, flush=True)


def main(argv=None):
    setup_stdout()
    parser = argparse.ArgumentParser(description="识音本地免费分析")
    parser.add_argument("--audio", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--project-root", default=None,
                        help="可选：含 beat_detector.py 的目录（启用 Madmom 节拍）；和弦模型已内置")
    parser.add_argument("--model-dir", default=None, help="Chord-CNN-LSTM 模型目录")
    parser.add_argument("--fast", action="store_true", help="跳过 madmom 与 CNN，用快速算法（质量下降）")
    parser.add_argument("--no-cnn", action="store_true", help="和弦只用 chroma 模板")
    parser.add_argument("--no-chords", action="store_true", help="完全不分析和弦")
    parser.add_argument("--no-notes", action="store_true", help="跳过 Basic Pitch 音符转写")
    parser.add_argument("--notes-onset", type=float, default=0.5, help="Basic Pitch 起始阈值（默认 0.5）")
    parser.add_argument("--notes-frame", type=float, default=0.3, help="Basic Pitch 帧阈值（默认 0.3）")
    parser.add_argument("--notes-min-freq", type=float, default=40.0, help="最低频率 Hz（默认 40）")
    parser.add_argument("--notes-max-freq", type=float, default=2100.0, help="最高频率 Hz（默认 2100）")
    parser.add_argument("--no-loudness", action="store_true", help="跳过 48k 响度分析（更快）")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")

    audio_path = os.path.abspath(args.audio)
    out_dir = os.path.abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)
    if not os.path.exists(audio_path):
        raise SystemExit("找不到音频：%s" % audio_path)

    started = time.time()
    stages = {}
    warnings = []

    def tick(name, start):
        stages[name] = round(time.time() - start, 2)
        if not args.quiet:
            log("  %-14s %.1fs" % (name, stages[name]))

    # ---- 1. 元信息 ----
    stage_start = time.time()
    if not args.quiet:
        log("[1/8] 读取元信息：%s" % os.path.basename(audio_path))
    meta = engines.probe_media(audio_path)
    analysis_audio, audio_note = engines.ensure_audio(audio_path, out_dir)
    if audio_note:
        warnings.append(audio_note)
    tick("probe", stage_start)

    # ---- 2. 解码 ----
    stage_start = time.time()
    if not args.quiet:
        log("[2/8] 解码音频（22050 Hz 单声道）")
    import librosa  # 延迟导入，--help 不需要重依赖

    y, sr = librosa.load(analysis_audio, sr=22050, mono=True)
    if y.size == 0:
        raise SystemExit("音频解码为空，文件可能损坏：%s" % audio_path)
    duration = float(librosa.get_duration(y=y, sr=sr))
    if not meta.get("duration"):
        meta["duration"] = duration
    if duration > 600:
        warnings.append("音频超过 10 分钟，本地分析会明显变慢（和弦与节拍是整曲跑的）")
    tick("decode", stage_start)

    # ---- 3. 节拍 ----
    stage_start = time.time()
    if not args.quiet:
        engine_label = "librosa 快速模式" if args.fast else ("Madmom DBN" if args.project_root else "librosa")
        log("[3/8] 节拍检测（%s）" % engine_label)
    beats_result = engines.detect_beats(analysis_audio, project_root=args.project_root, fast=args.fast)
    warnings.extend(beats_result.get("warnings") or [])
    beats = beats_result.get("beats") or []
    downbeats = beats_result.get("downbeats") or []
    tick("beats", stage_start)

    # ---- 4. 调性与段落 ----
    stage_start = time.time()
    if not args.quiet:
        log("[4/8] 调性 + 段落结构")
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=2048)
    key = engines.estimate_key(chroma)
    sections = engines.estimate_sections(y, sr, duration, beats=beats, chroma=chroma)
    tick("key_sections", stage_start)

    # ---- 5. 和弦 ----
    stage_start = time.time()
    chords = []
    chord_engine = "skipped"
    if args.no_chords:
        warnings.append("已按参数跳过和弦分析")
    else:
        if not args.quiet:
            log("[5/8] 和弦识别（%s）" % ("chroma 模板" if (args.fast or args.no_cnn) else "Chord-CNN-LSTM"))
        model_dir = args.model_dir
        if not model_dir:
            bundled = os.path.normpath(os.path.join(HERE, "..", "models", "Chord-CNN-LSTM"))
            if os.path.isdir(bundled):
                model_dir = bundled
        if not model_dir and args.project_root:
            model_dir = os.path.join(args.project_root, "models", "Chord-CNN-LSTM")
        chords, chord_engine, chord_warnings = engines.detect_chords(
            analysis_audio, y, sr,
            model_dir=model_dir,
            allow_cnn=not (args.fast or args.no_cnn),
        )
        warnings.extend(chord_warnings)
    tick("chords", stage_start)

    # ---- 6. 和弦后处理：显示名 / 罗马级数 / 小节谱 ----
    stage_start = time.time()
    prefer_flats = bool(key.get("prefer_flats"))
    tonic_pc = key.get("tonic_pc")
    mode = key.get("mode") or "major"

    for chord in chords:
        parsed = chordsheet.parse_chord(chord.get("chord"), prefer_flats)
        if parsed is None:
            chord["display"] = "N"
            chord["root"] = None
            chord["quality"] = None
            chord["roman"] = ""
        else:
            chord["display"] = parsed["display"]
            chord["root"] = parsed["root"]
            chord["root_pc"] = parsed["root_pc"]
            chord["quality"] = parsed["quality"]
            chord["roman"] = chordsheet.roman_numeral(parsed, tonic_pc, mode)

    key["evidence"] = _key_evidence(chords, key, duration)

    bars = chordsheet.build_bars(
        chords,
        beats,
        downbeats,
        duration,
        time_signature=beats_result.get("time_signature") or "4/4",
    )
    for bar in bars:
        if bar.get("root_pc") is None:
            bar["roman"] = ""
            continue
        parsed = {
            "root_pc": bar["root_pc"],
            "quality": bar.get("quality") or "",
        }
        bar["roman"] = chordsheet.roman_numeral(parsed, tonic_pc, mode) if tonic_pc is not None else ""

    # 和弦统计
    displays = [chord["display"] for chord in chords if chord.get("display") and chord["display"] != "N"]
    unique = []
    for display in displays:
        if display not in unique:
            unique.append(display)
    counts = Counter(displays)

    bar_chords = [bar["chord"] for bar in bars]
    loops = _find_loops(bar_chords, size=4, min_count=2, limit=3)

    # 段落内的小节、进行、谱子
    for section in sections:
        picked = chordsheet.section_bars(bars, section["start"], section["end"])
        section["bars"] = len(picked)
        section["progression"] = chordsheet.compress_progression([bar["chord"] for bar in picked])
        if picked:
            section["chart"] = chordsheet.chart_lines(
                picked, per_line=4, start_index=picked[0]["index"] - 1)
        else:
            section["chart"] = []

    all_chart = chordsheet.chart_lines(bars, per_line=4)

    # 变调夹
    capo = chordsheet.suggest_capo(tonic_pc, mode) if tonic_pc is not None else {
        "capo": 0, "shape_key": None, "note": "调性未知，无法推荐变调夹。"}
    capo_bars = []
    if capo.get("capo"):
        for bar in bars:
            capo_bars.append({
                "index": bar["index"],
                "start": bar["start"],
                "end": bar["end"],
                "chord": chordsheet.transpose_bar(bar, -capo["capo"]),
            })
    capo["chart"] = chordsheet.chart_lines(capo_bars, per_line=4) if capo_bars else []

    tick("postprocess", stage_start)

    # ---- 6. 音符（Basic Pitch，混合音轨） ----
    stage_start = time.time()
    notes_meta = None
    tracks = None
    if args.no_notes:
        warnings.append("已按参数跳过音符转写")
        if not args.quiet:
            log("[6/8] 跳过音符转写")
    else:
        if not args.quiet:
            log("[6/8] 音符转写（Basic Pitch · 混合音轨）")
        try:
            from notes_engine import BasicPitchEngine

            notes, notes_meta = BasicPitchEngine().transcribe(
                analysis_audio,
                onset_threshold=args.notes_onset,
                frame_threshold=args.notes_frame,
                min_note_ms=80.0,
                min_frequency=args.notes_min_freq,
                max_frequency=args.notes_max_freq,
            )
            tracks = {
                "mix": {
                    "color": "#C44E1A",
                    "instrument": "mix",
                    "notes": notes,
                }
            }
        except Exception as exc:  # noqa: BLE001
            warnings.append("音符转写失败：%s" % exc)
            notes_meta = {"engine": "basic-pitch", "error": str(exc), "count": 0}
    tick("notes", stage_start)

    # ---- 7. 响度 / 音色 ----
    stage_start = time.time()
    if not args.quiet:
        log("[7/8] 响度与频谱")
    loudness = None
    if not args.no_loudness:
        try:
            loudness = engines.analyze_loudness(analysis_audio)
        except Exception as exc:  # noqa: BLE001
            warnings.append("响度分析失败：%s" % exc)
    timbre = None
    try:
        timbre = engines.analyze_timbre(y, sr)
    except Exception as exc:  # noqa: BLE001
        warnings.append("频谱分析失败：%s" % exc)
    waveform = engines.compute_waveform(y)
    tick("loudness_timbre", stage_start)

    stability = engines.beat_stability(beats)

    analysis = {
        "schema": "shiyin.analysis/1",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "engine": {
            "name": "shiyin-local-free",
            "version": VERSION,
            "tier": "free",
            "beats": beats_result.get("engine"),
            "chords": chord_engine,
            "key": "krumhansl-schmuckler",
            "sections": "chroma-agglomerative",
        },
        "source": {
            **meta,
            "path": audio_path,
            "analysis_audio": analysis_audio,
            "duration": round(duration, 2),
        },
        "key": key,
        "tempo": {
            "bpm": beats_result.get("bpm"),
            "time_signature": beats_result.get("time_signature"),
            "beat_count": len(beats),
            "downbeat_count": len(downbeats),
            "stability": stability,
        },
        "beats": beats,
        "downbeats": downbeats,
        "chords": chords,
        "chord_stats": {
            "unique": unique,
            "top": [{"chord": chord, "count": count} for chord, count in counts.most_common(12)],
            "loops": loops,
            "first": unique[0] if unique else None,
            "last": displays[-1] if displays else None,
        },
        "sections": sections,
        "bars": bars,
        "chart": {"per_line": 4, "total_bars": len(bars), "lines": all_chart},
        "capo": capo,
        "tracks": tracks,
        "notes_meta": notes_meta,
        "waveform": waveform,
        "loudness": loudness,
        "timbre": timbre,
        "warnings": warnings,
        "stats": {
            "elapsed_sec": round(time.time() - started, 2),
            "stages": stages,
            "chord_segments": len(chords),
            "bars": len(bars),
            "notes": (notes_meta or {}).get("count") or 0,
        },
        "paid": {
            "enabled": False,
            "site": SITE,
            "features": PAID_FEATURES,
            "message": "付费能力只保留入口，本地不实现：分轨、逐轨音符、MIDI、乐谱。",
        },
    }

    analysis_path = os.path.join(out_dir, "analysis.json")
    with open(analysis_path, "w", encoding="utf-8") as handle:
        json.dump(analysis, handle, ensure_ascii=False, indent=2)

    with open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8") as handle:
        handle.write(report.build(analysis))

    with open(os.path.join(out_dir, "chords.md"), "w", encoding="utf-8") as handle:
        handle.write(report.build_chords_md(analysis))

    with open(os.path.join(out_dir, "chords.csv"), "w", encoding="utf-8") as handle:
        handle.write(report.build_csv(analysis))

    if not args.quiet:
        log("[8/8] 写入完成")
        _print_summary(analysis, out_dir)
    return analysis


def _key_evidence(chords, key, duration):
    """用和弦时长占比给调性判定补一个旁证（Krumhansl 有时会把关系大小调搞反）。"""
    tonic_pc = key.get("tonic_pc")
    mode = key.get("mode") or "major"
    if tonic_pc is None:
        return None
    weights = {}
    for chord in chords:
        root_pc = chord.get("root_pc")
        if root_pc is None:
            continue
        length = max(0.0, float(chord.get("end") or 0) - float(chord.get("start") or 0))
        weights[root_pc] = weights.get(root_pc, 0.0) + length
    total = sum(weights.values()) or 1.0
    relative_pc = (tonic_pc + 3) % 12 if mode == "minor" else (tonic_pc - 3) % 12
    tonic_share = weights.get(tonic_pc, 0.0) / total
    relative_share = weights.get(relative_pc, 0.0) / total

    note = None
    if mode == "minor" and relative_share > tonic_share * 1.4 and relative_share > 0.12:
        note = "和弦更偏向关系大调，实际听感可能更接近大调"
    elif mode == "major" and relative_share > tonic_share * 1.4 and relative_share > 0.12:
        note = "和弦更偏向关系小调，实际听感可能更接近小调"

    first = next((chord["display"] for chord in chords if chord.get("display") not in (None, "N")), None)
    last = next((chord["display"] for chord in reversed(chords) if chord.get("display") not in (None, "N")), None)
    return {
        "tonic_share": round(tonic_share, 3),
        "relative_share": round(relative_share, 3),
        "relative_tonic": chordsheet.pc_to_note(relative_pc, bool(key.get("prefer_flats"))),
        "first_chord": first,
        "last_chord": last,
        "note": note,
    }


def _find_loops(bar_chords, size=4, min_count=2, limit=3):
    """找出反复出现的 4 小节和弦进行。"""
    sequences = []
    for index in range(len(bar_chords) - size + 1):
        window = bar_chords[index:index + size]
        if "N" in window or len(set(window)) == 1:
            continue
        sequences.append(tuple(window))
    counter = Counter(sequences)
    loops = []
    for sequence, count in counter.most_common(limit):
        if count < min_count:
            continue
        loops.append({"chords": list(sequence), "count": count})
    return loops


def _print_summary(analysis, out_dir):
    key = analysis.get("key") or {}
    tempo = analysis.get("tempo") or {}
    stats = analysis.get("chord_stats") or {}
    capo = analysis.get("capo") or {}
    log("")
    log("=" * 62)
    log("识音分析完成  %s" % report.summary_line(analysis))
    log("调性   %s（关系调 %s，置信度 %.2f）" % (
        key.get("display"), key.get("relative"), float(key.get("confidence") or 0)))
    log("速度   %s BPM · %s · %d 拍 / %d 小节" % (
        tempo.get("bpm"), tempo.get("time_signature"),
        tempo.get("beat_count") or 0, len(analysis.get("bars") or [])))
    log("和弦   %s" % ("、".join(stats.get("unique") or []) or "未识别"))
    loops = stats.get("loops") or []
    if loops:
        log("反复   %s" % "；".join(" – ".join(item["chords"]) for item in loops))
    if capo.get("note"):
        log("变调夹 %s" % capo["note"])
    notes_meta = analysis.get("notes_meta") or {}
    if notes_meta.get("count"):
        from notes_engine import midi_to_name

        log("音符   %d 个（Basic Pitch · 混合音轨）· 音域 %s–%s · 密度 %.1f/s" % (
            notes_meta["count"],
            midi_to_name(notes_meta.get("pitch_min")),
            midi_to_name(notes_meta.get("pitch_max")),
            float(notes_meta.get("density") or 0),
        ))
    log("输出   %s" % out_dir)
    for name in ("analysis.json", "report.md", "chords.md", "chords.csv"):
        log("       - %s" % name)
    log("卷帘   shiyin view \"%s\"" % out_dir)
    warnings = analysis.get("warnings") or []
    if warnings:
        log("告警   %d 条（详见 report.md 末尾）" % len(warnings))
    log("付费   分轨 / 逐轨音符 / MIDI / 乐谱 → %s" % SITE)
    log("=" * 62)


if __name__ == "__main__":
    main()
