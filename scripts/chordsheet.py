"""和弦谱工具：解析识音和弦标注、小节对齐、变调夹、罗马级数。

这个模块只依赖标准库，方便在任意 Python 下运行和单独测试。
和弦原始格式来自 Chord-CNN-LSTM（识音云端同款模型）：
    "C:maj"  "F#:min7"  "A:maj/3"  "N"
斜杠后面是「低音相对根音的音级」，例如 "C:maj/3" 表示 C/E。
"""

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

FLAT_TO_SHARP = {
    "Cb": "B", "Db": "C#", "Eb": "D#", "Fb": "E",
    "Gb": "F#", "Ab": "G#", "Bb": "A#",
}
SHARP_TO_FLAT = {"C#": "Db", "D#": "Eb", "F#": "Gb", "G#": "Ab", "A#": "Bb"}

# 和弦质量 -> 显示后缀（与 pitch-show chordParser.js / 后端 simplifyChord 对齐）
QUALITY_DISPLAY = {
    "maj": "", "major": "",
    "min": "m", "minor": "m",
    "dim": "dim", "aug": "aug",
    "maj7": "maj7", "major7": "maj7",
    "min7": "m7", "minor7": "m7",
    "7": "7", "dom7": "7",
    "dim7": "dim7",
    "hdim7": "m7b5",
    "maj9": "maj9", "min9": "m9", "9": "9",
    "11": "11", "13": "13",
    "sus2": "sus2", "sus4": "sus4",
    "sus4(b7)": "7sus4",
    "maj6": "6", "min6": "m6",
    "add9": "add9", "power": "5",
}

# 显示后缀 -> 构成音（相对根音半音）
QUALITY_INTERVALS = {
    "": [0, 4, 7],
    "m": [0, 3, 7],
    "dim": [0, 3, 6],
    "aug": [0, 4, 8],
    "maj7": [0, 4, 7, 11],
    "m7": [0, 3, 7, 10],
    "7": [0, 4, 7, 10],
    "dim7": [0, 3, 6, 9],
    "m7b5": [0, 3, 6, 10],
    "maj9": [0, 4, 7, 11, 14],
    "m9": [0, 3, 7, 10, 14],
    "9": [0, 4, 7, 10, 14],
    "11": [0, 4, 7, 10, 14, 17],
    "13": [0, 4, 7, 10, 14, 21],
    "sus2": [0, 2, 7],
    "sus4": [0, 5, 7],
    "7sus4": [0, 5, 7, 10],
    "6": [0, 4, 7, 9],
    "m6": [0, 3, 7, 9],
    "add9": [0, 4, 7, 14],
    "5": [0, 7],
}

# 低音音级（斜杠后）-> 相对根音半音
BASS_DEGREE = {
    "1": 0, "b2": 1, "2": 2, "b3": 3, "3": 4, "4": 5,
    "b5": 6, "5": 7, "b6": 8, "6": 9, "b7": 10, "7": 11,
}

MAJOR_SHAPES = {0: "C", 2: "D", 4: "E", 5: "F", 7: "G", 9: "A", 10: "Bb"}
# 只保留真正好按的开放和弦调；F#m / Bm 这类大横按不算「好按」
MINOR_SHAPES = {0: "Cm", 2: "Dm", 4: "Em", 7: "Gm", 9: "Am"}


def note_to_pc(name):
    """音名 -> 0-11；无法识别返回 None。"""
    if not name:
        return None
    name = name.strip()
    name = FLAT_TO_SHARP.get(name, name)
    try:
        return NOTE_NAMES.index(name)
    except ValueError:
        return None


def pc_to_note(pc, prefer_flats=False):
    pc = int(pc) % 12
    name = NOTE_NAMES[pc]
    if prefer_flats:
        return SHARP_TO_FLAT.get(name, name)
    return name


def parse_chord(raw, prefer_flats=False):
    """把 "F#:min7/b3" 解析成结构化字典；无和弦返回 None。"""
    if raw is None:
        return None
    raw = str(raw).strip()
    if not raw or raw in ("N", "X"):
        return None

    if ":" in raw:
        root_raw, suffix = raw.split(":", 1)
    else:
        root_raw, suffix = raw, ""

    root_pc = note_to_pc(root_raw)
    if root_pc is None:
        return None

    bass_semi = None
    if "/" in suffix:
        suffix, bass_token = suffix.split("/", 1)
        bass_semi = BASS_DEGREE.get(bass_token.strip())

    quality_raw = suffix.strip()
    quality = QUALITY_DISPLAY.get(quality_raw)
    if quality is None:
        # 未知扩展：保留原始写法，去掉常见前缀，避免丢信息
        quality = (
            quality_raw.replace("major", "")
            .replace("minor", "m")
            .replace("dom", "")
        )
    display = pc_to_note(root_pc, prefer_flats) + quality
    if bass_semi is not None:
        bass_pc = (root_pc + bass_semi) % 12
        if bass_pc != root_pc:
            display += "/" + pc_to_note(bass_pc, prefer_flats)

    return {
        "raw": raw,
        "root": pc_to_note(root_pc, prefer_flats),
        "root_pc": root_pc,
        "quality_raw": quality_raw,
        "quality": quality,
        "display": display,
        "tones": QUALITY_INTERVALS.get(quality, QUALITY_INTERVALS[""]),
        "bass_pc": None if bass_semi is None else (root_pc + bass_semi) % 12,
    }


def transpose_chord(parsed, semitones, prefer_flats=False):
    """按半音移调，返回新的解析结果（保持和弦性质与低音关系）。"""
    if not parsed:
        return parsed
    root_pc = (parsed["root_pc"] + semitones) % 12
    quality = parsed["quality"]
    display = pc_to_note(root_pc, prefer_flats) + quality
    bass_pc = parsed.get("bass_pc")
    if bass_pc is not None:
        new_bass = (bass_pc + semitones) % 12
        if new_bass != root_pc:
            display += "/" + pc_to_note(new_bass, prefer_flats)
    return {
        "raw": parsed["raw"],
        "root": pc_to_note(root_pc, prefer_flats),
        "root_pc": root_pc,
        "quality_raw": parsed["quality_raw"],
        "quality": quality,
        "display": display,
        "tones": parsed["tones"],
        "bass_pc": None if bass_pc is None else (bass_pc + semitones) % 12,
    }


# 罗马级数：大调 / 小调各 12 个半音位置
_ROMAN_MAJOR = {
    0: "I", 1: "bII", 2: "II", 3: "bIII", 4: "III", 5: "IV",
    6: "#IV", 7: "V", 8: "bVI", 9: "VI", 10: "bVII", 11: "VII",
}
_ROMAN_MINOR = {
    0: "I", 1: "bII", 2: "II", 3: "III", 4: "#III", 5: "IV",
    6: "#IV", 7: "V", 8: "VI", 9: "#VI", 10: "VII", 11: "#VII",
}


def roman_numeral(parsed, tonic_pc, mode="major"):
    """给和弦配罗马级数，例如 Am -> vi（C 大调）。"""
    if not parsed:
        return ""
    table = _ROMAN_MAJOR if mode == "major" else _ROMAN_MINOR
    numeral = table.get((parsed["root_pc"] - tonic_pc) % 12, "?")
    quality = parsed["quality"]

    is_minor = quality.startswith("m") and not quality.startswith("maj")
    if is_minor or quality in ("dim", "dim7", "m7b5"):
        numeral = numeral.lower()

    if quality == "dim":
        numeral += "°"
    elif quality == "dim7":
        numeral += "°7"
    elif quality == "m7b5":
        numeral += "ø7"
    elif quality == "m7":
        numeral += "7"
    elif quality in ("maj7", "maj9"):
        numeral += quality
    elif quality in ("7", "9", "11", "13"):
        numeral += quality
    elif quality in ("sus2", "sus4"):
        numeral += "sus"
    return numeral


def format_time(seconds):
    try:
        seconds = max(0, int(round(float(seconds))))
    except (TypeError, ValueError):
        return "0:00"
    return "%d:%02d" % (seconds // 60, seconds % 60)


def format_time_ms(seconds):
    """0:00.0 形式，段落边界用。"""
    try:
        seconds = max(0.0, float(seconds))
    except (TypeError, ValueError):
        return "0:00.0"
    minutes = int(seconds // 60)
    rest = seconds - minutes * 60
    return "%d:%04.1f" % (minutes, rest)


def _parse_ts(time_signature):
    try:
        num = int(str(time_signature).split("/")[0])
        return num if 1 <= num <= 12 else 4
    except (TypeError, ValueError):
        return 4


def build_bars(chords, beats, downbeats, duration, time_signature="4/4"):
    """把和弦片段对齐到小节，返回 [{start,end,chord}]。"""
    if not chords or duration <= 0:
        return []

    ts_num = _parse_ts(time_signature)
    starts = []
    if downbeats and len(downbeats) >= 2:
        starts = [float(t) for t in downbeats if 0 <= float(t) < duration]
    elif beats and len(beats) >= 2:
        starts = [float(t) for i, t in enumerate(beats) if i % ts_num == 0 and 0 <= float(t) < duration]
    if not starts:
        # 没有节拍信息：按 2 秒固定网格降级，至少保证和弦谱可读
        starts = [t * 2.0 for t in range(int(duration / 2.0) + 1)]
    starts = sorted(set(starts))
    if not starts or starts[0] > 0.5:
        starts = [0.0] + starts
    bounds = starts + [duration]

    bars = []
    prev_display = None
    prev_parsed = None
    for index in range(len(bounds) - 1):
        start, end = bounds[index], bounds[index + 1]
        if end <= start:
            continue
        best = None
        best_overlap = 0.0
        for chord in chords:
            overlap = min(end, float(chord["end"])) - max(start, float(chord["start"]))
            if overlap > best_overlap:
                best_overlap = overlap
                best = chord
        span = end - start
        parsed = None
        if best is not None and best_overlap >= min(0.12, span * 0.2):
            parsed = parse_chord(best.get("chord"))
        if parsed is None and prev_parsed is None:
            display = "N"
        elif parsed is None:
            display = prev_display
            parsed = prev_parsed
        else:
            display = parsed["display"]
        if parsed is not None:
            prev_display = display
            prev_parsed = parsed
        bars.append({
            "index": index + 1,
            "start": round(start, 2),
            "end": round(end, 2),
            "chord": display,
            "root_pc": None if parsed is None else parsed["root_pc"],
            "quality": None if parsed is None else parsed["quality"],
            "bass_pc": None if parsed is None else parsed.get("bass_pc"),
        })
    return bars


def transpose_bar(bar, semitones, prefer_flats=False):
    """把小节和弦整体移调，返回显示名（变调夹用）。"""
    root_pc = bar.get("root_pc")
    if root_pc is None:
        return bar.get("chord") or "N"
    root_pc = (int(root_pc) + int(semitones)) % 12
    quality = bar.get("quality") or ""
    display = pc_to_note(root_pc, prefer_flats) + quality
    bass_pc = bar.get("bass_pc")
    if bass_pc is not None:
        new_bass = (int(bass_pc) + int(semitones)) % 12
        if new_bass != root_pc:
            display += "/" + pc_to_note(new_bass, prefer_flats)
    return display


def chart_lines(bars, per_line=4, start_index=0):
    """把小节排成 `| A | E | F#m | D |` 的多行文本。"""
    lines = []
    for offset in range(0, len(bars), per_line):
        chunk = bars[offset:offset + per_line]
        text = "| " + " | ".join(bar["chord"] for bar in chunk) + " |"
        lines.append({
            "start": chunk[0]["start"],
            "end": chunk[-1]["end"],
            "bar_from": start_index + offset + 1,
            "bar_to": start_index + offset + len(chunk),
            "text": text,
        })
    return lines


def compress_progression(displays, limit=12):
    """去掉连续重复，得到段落和弦进行。"""
    result = []
    previous = None
    for display in displays:
        if display and display != previous and display != "N":
            result.append(display)
            previous = display
        elif display == "N":
            previous = display
    if len(result) > limit:
        result = result[:limit] + ["…"]
    return result


def section_bars(bars, start, end):
    """取落在 [start, end) 范围内的小节（按重叠判断）。"""
    picked = []
    for bar in bars:
        overlap = min(end, bar["end"]) - max(start, bar["start"])
        if overlap > 0:
            picked.append(bar)
    return picked


def suggest_capo(tonic_pc, mode="major", max_capo=7):
    """推荐变调夹：返回 {capo, shape_key, note}。0 表示不用夹。"""
    shapes = MAJOR_SHAPES if mode == "major" else MINOR_SHAPES
    best = None
    for capo in range(0, max_capo + 1):
        shape_pc = (int(tonic_pc) - capo) % 12
        if shape_pc in shapes:
            # 夹得越少越优先；小调指法优先（更常用）
            rank = capo
            if best is None or rank < best[0]:
                best = (rank, capo, shapes[shape_pc])
    if best is None:
        return {"capo": 0, "shape_key": None, "note": "该调没有特别顺手的开放和弦指法，建议用原调或改用变调夹自行尝试。"}

    _, capo, shape = best
    if capo == 0:
        note = "原调即可，不需要变调夹。"
    else:
        note = "夹 %d 品，按 %s 指法弹，实际发声音高与原调一致。" % (capo, shape)
    return {"capo": capo, "shape_key": shape, "note": note}


def chord_templates():
    """给 chroma 模板匹配用的和弦模板（应急方案，不依赖深度学习模型）。"""
    templates = []
    qualities = {"": [0, 4, 7], "m": [0, 3, 7], "7": [0, 4, 7, 10],
                 "maj7": [0, 4, 7, 11], "m7": [0, 3, 7, 10]}
    for root in range(12):
        for suffix, intervals in qualities.items():
            vec = [0.0] * 12
            for interval in intervals:
                vec[(root + interval) % 12] = 1.0
            templates.append((root, suffix, vec))
    return templates


def chord_label_from_parts(root_pc, suffix):
    """应急方案输出统一成 "C:maj" / "A:min" 格式。"""
    quality = {"": "maj", "m": "min", "7": "7", "maj7": "maj7", "m7": "min7"}[suffix]
    return "%s:%s" % (NOTE_NAMES[root_pc], quality)
