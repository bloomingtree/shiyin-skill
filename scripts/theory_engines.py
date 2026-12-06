"""识音本地免费分析引擎。

只用开源模型（Madmom 节拍 / Chord-CNN-LSTM 和弦 / librosa 调性与段落），
不调用云端、不消耗识音额度。任何一步失败都降级，绝不伪造结果。

对外主要入口：
    probe_media(path)                  # ffprobe 元信息
    ensure_audio(path, work_dir)       # 视频/容器 -> 可分析音频
    detect_beats(path)                 # BPM / 拍号 / 节拍网格
    detect_chords(path)                # 和弦序列（CNN，失败降级 chroma 模板）
    estimate_key(chroma)               # 调性
    estimate_sections(...)             # 段落结构
    analyze_loudness(path)             # LUFS / 峰值 / 动态范围
    analyze_timbre(y, sr)              # 频谱与频段占比
"""

import json
import logging
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time

import numpy as np
LOG = logging.getLogger("shiyin.engine")

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

SECTION_LABELS = {
    "Intro": "前奏",
    "Verse": "主歌",
    "Chorus": "副歌",
    "Bridge": "桥段",
    "Outro": "尾奏",
}

SECTION_COLORS = {
    "前奏": "oklch(0.55 0.04 230)",
    "主歌": "oklch(0.58 0.06 200)",
    "副歌": "oklch(0.62 0.10 165)",
    "桥段": "oklch(0.58 0.08 280)",
    "尾奏": "oklch(0.50 0.04 230)",
    "其他": "oklch(0.58 0.04 60)",
}

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v", ".flv", ".ts", ".wmv"}


# ----------------------------------------------------------------------------
# 基础工具
# ----------------------------------------------------------------------------
def find_tool(name):
    """查找 ffmpeg / ffprobe：PATH -> 常见安装目录。"""
    found = shutil.which(name)
    if found:
        return found
    candidates = [
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "ffmpeg", "bin", name + ".exe"),
        os.path.expanduser(r"~\scoop\shims\%s.exe" % name),
        "/usr/local/bin/" + name,
        "/opt/homebrew/bin/" + name,
        "/usr/bin/" + name,
    ]
    for candidate in candidates:
        if os.path.exists(candidate):
            return candidate
    return None


def run(cmd, timeout=120):
    return subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
    )


def _parse_float(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _parse_int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def probe_media(path):
    """用 ffprobe 读取格式、时长、码率、标签；失败返回基础信息。"""
    meta = {
        "filename": os.path.basename(path),
        "size_bytes": os.path.getsize(path) if os.path.exists(path) else 0,
        "format": os.path.splitext(path)[1].lstrip(".").lower(),
        "duration": 0.0,
        "sample_rate": None,
        "channels": None,
        "bit_rate": None,
        "codec": None,
        "container": None,
        "tags": {},
        "has_video": False,
    }
    ffprobe = find_tool("ffprobe")
    if not ffprobe:
        return meta

    try:
        result = run([ffprobe, "-v", "quiet", "-print_format", "json",
                      "-show_format", "-show_streams", path], timeout=60)
        if result.returncode != 0:
            return meta
        data = json.loads(result.stdout.decode("utf-8", "replace") or "{}")
    except Exception as exc:  # noqa: BLE001
        LOG.warning("ffprobe 解析失败：%s", exc)
        return meta

    fmt = data.get("format") or {}
    meta["container"] = fmt.get("format_name")
    meta["duration"] = _parse_float(fmt.get("duration"), 0.0) or 0.0
    meta["bit_rate"] = _parse_int(fmt.get("bit_rate"))
    meta["tags"] = {
        key.lower(): value for key, value in (fmt.get("tags") or {}).items()
        if isinstance(value, str)
    }

    for stream in data.get("streams") or []:
        kind = stream.get("codec_type")
        if kind == "audio" and meta["sample_rate"] is None:
            meta["sample_rate"] = _parse_int(stream.get("sample_rate"))
            meta["channels"] = _parse_int(stream.get("channels"))
            meta["codec"] = stream.get("codec_name")
            if not meta["duration"]:
                meta["duration"] = _parse_float(stream.get("duration"), 0.0) or 0.0
        elif kind == "video":
            meta["has_video"] = True

    title = meta["tags"].get("title") or os.path.splitext(meta["filename"])[0]
    meta["title"] = title
    meta["artist"] = meta["tags"].get("artist") or meta["tags"].get("album_artist")
    meta["album"] = meta["tags"].get("album")
    return meta


def ensure_audio(path, work_dir, keep_name="source"):
    """视频容器抽取音轨；普通音频原样返回。"""
    extension = os.path.splitext(path)[1].lower()
    if extension not in VIDEO_EXTENSIONS:
        return path, None

    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("这是视频文件，需要 ffmpeg 抽取音轨，但系统里找不到 ffmpeg")
    out_path = os.path.join(work_dir, keep_name + ".wav")
    LOG.info("视频文件，正在抽取音轨 -> %s", out_path)
    result = run([ffmpeg, "-y", "-i", path, "-vn", "-acodec", "pcm_s16le",
                  "-ar", "44100", "-ac", "2", out_path], timeout=600)
    if result.returncode != 0 or not os.path.exists(out_path):
        raise RuntimeError("ffmpeg 抽取音轨失败：" + result.stderr.decode("utf-8", "replace")[-400:])
    return out_path, "已从视频中抽取音轨再分析"


def fmt_duration(seconds):
    try:
        seconds = max(0, int(round(float(seconds))))
    except (TypeError, ValueError):
        return "0:00"
    return "%d:%02d" % (seconds // 60, seconds % 60)


# ----------------------------------------------------------------------------
# 节拍
# ----------------------------------------------------------------------------
def detect_beats(path, project_root=None, fast=False):
    """Madmom DBN 优先；失败或 --fast 时用 librosa。"""
    warnings = []
    if not fast and project_root:
        try:
            if project_root not in sys.path:
                sys.path.insert(0, project_root)
            from beat_detector import detect_beats as project_detect_beats  # type: ignore

            result = project_detect_beats(path, prefer_madmom=True)
            if result and result.get("success") and result.get("beats"):
                return {
                    "bpm": round(float(result.get("bpm") or 0.0), 1),
                    "time_signature": result.get("time_signature") or "4/4",
                    "beats": [round(float(t), 4) for t in result.get("beats") or []],
                    "downbeats": [round(float(t), 4) for t in result.get("downbeats") or []],
                    "engine": result.get("model_used") or "madmom",
                    "warnings": warnings,
                }
            warnings.append("madmom 未返回有效节拍，已降级到 librosa")
        except Exception as exc:  # noqa: BLE001
            warnings.append("madmom 节拍检测失败，已降级到 librosa：%s" % exc)
            LOG.warning("madmom 节拍检测失败：%s", exc)

    import librosa

    y, sr = librosa.load(path, sr=22050, mono=True)
    tempo, beat_frames = librosa.beat.beat_track(y=y, sr=sr, units="frames", trim=False)
    beats = librosa.frames_to_time(beat_frames, sr=sr)
    tempo_value = float(np.atleast_1d(tempo)[0]) if tempo is not None else 0.0
    if not beats.size and tempo_value:
        interval = 60.0 / tempo_value
        beats = np.arange(0, len(y) / sr, interval)
    return {
        "bpm": round(tempo_value, 1),
        "time_signature": "4/4",
        "beats": [round(float(t), 4) for t in beats],
        "downbeats": [round(float(t), 4) for t in beats[::4]],
        "engine": "librosa",
        "warnings": warnings,
    }


def beat_stability(beats):
    if not beats or len(beats) < 4:
        return None
    intervals = np.diff(np.asarray(beats, dtype=float))
    mean = float(np.mean(intervals))
    if mean <= 0:
        return None
    cv = float(np.std(intervals) / mean)
    return {
        "mean_interval": round(mean, 4),
        "cv": round(cv, 3),
        "stability": round(max(0.0, min(1.0, 1.0 - cv)), 3),
    }


# ----------------------------------------------------------------------------
# 调性
# ----------------------------------------------------------------------------
_MAJOR_TEMPLATE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MINOR_TEMPLATE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def estimate_key(chroma):
    """Krumhansl-Schmuckler，返回主调、关系调与相关系数。"""
    if chroma is None or chroma.size == 0:
        return {"tonic": None, "mode": "major", "label": "unknown", "confidence": 0.0}
    profile = np.mean(chroma, axis=1)
    norm = np.linalg.norm(profile) or 1.0
    profile = profile / norm

    best_score = -1.0
    best = (0, "major")
    for root in range(12):
        for mode, template in (("major", _MAJOR_TEMPLATE), ("minor", _MINOR_TEMPLATE)):
            score = float(np.corrcoef(profile, np.roll(template, root))[0, 1])
            if score > best_score:
                best_score = score
                best = (root, mode)

    tonic, mode = best
    relative = (tonic + 3) % 12 if mode == "minor" else (tonic - 3) % 12
    prefer_flats = key_prefers_flats(tonic, mode)
    return {
        "tonic": NOTE_NAMES[tonic],
        "tonic_pc": tonic,
        "mode": mode,
        "label": "%s %s" % (NOTE_NAMES[tonic], mode),
        "display": "%s %s" % (_spell(tonic, prefer_flats),
                              "小调" if mode == "minor" else "大调"),
        "relative": "%s %s" % (_spell(relative, key_prefers_flats(relative, "major" if mode == "minor" else "minor")),
                               "大调" if mode == "minor" else "小调"),
        "confidence": round(max(0.0, best_score), 3),
        "prefer_flats": prefer_flats,
    }


def _spell(pc, prefer_flats):
    name = NOTE_NAMES[pc % 12]
    if not prefer_flats:
        return name
    return {"C#": "Db", "D#": "Eb", "F#": "Gb", "G#": "Ab", "A#": "Bb"}.get(name, name)


def key_prefers_flats(tonic_pc, mode="major"):
    if mode == "major":
        return tonic_pc in (1, 3, 5, 6, 8, 10)  # Db Eb F Gb Ab Bb
    return tonic_pc in (0, 2, 3, 5, 7, 10)      # Cm Dm Ebm Fm Gm Bbm


# ----------------------------------------------------------------------------
# 段落
# ----------------------------------------------------------------------------
def estimate_sections(y, sr, duration, beats=None, chroma=None):
    """按 chroma 自相似做段落切分，再用重复度推断标签。"""
    import librosa

    if duration < 20:
        return [{
            "id": "s1", "label": "全曲", "type": "全曲", "en": "Full",
            "start": 0.0, "end": round(duration, 2), "duration": round(duration, 2),
            "color": SECTION_COLORS["其他"], "cluster": 0,
        }]

    hop = 2048
    if chroma is None:
        chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop)

    # 特征 = chroma（和声）+ MFCC（音色）+ RMS（能量）。
    # 只靠 chroma 会把「同一调式的不同段落」糊成一段，加音色和能量才分得开主歌/副歌。
    mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=20, hop_length=hop)
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=hop)[0]
    frames_total = min(chroma.shape[1], mfcc.shape[1], rms.shape[0])
    if frames_total < 8:
        return [{
            "id": "s1", "label": "全曲", "type": "全曲", "en": "Full",
            "start": 0.0, "end": round(duration, 2), "duration": round(duration, 2),
            "color": SECTION_COLORS["其他"], "cluster": 0,
        }]
    feature_all = np.vstack([
        chroma[:, :frames_total],
        mfcc[:, :frames_total],
        rms[None, :frames_total],
    ])

    feat = None
    beat_times = None
    if beats and len(beats) >= 8:
        frames = librosa.time_to_frames(np.asarray(beats, dtype=float), sr=sr, hop_length=hop)
        frames = np.unique(frames[(frames > 0) & (frames < frames_total - 1)])
        if len(frames) >= 8:
            feat = librosa.util.sync(feature_all, frames, aggregate=np.median)
            beat_times = librosa.frames_to_time(frames, sr=sr, hop_length=hop)
    if feat is None:
        feat = feature_all[:, ::8]

    # 行标准化，避免 20 维 MFCC 压过 12 维 chroma
    feat = (feat - feat.mean(axis=1, keepdims=True)) / (feat.std(axis=1, keepdims=True) + 1e-6)

    k = int(round(duration / 40.0)) + 2
    k = max(3, min(10, k))
    k = min(k, max(2, feat.shape[1] - 1))

    try:
        boundary_idx = librosa.segment.agglomerative(feat, k)
        if beat_times is not None and len(beat_times) >= feat.shape[1]:
            times = [float(beat_times[min(i, len(beat_times) - 1)]) for i in boundary_idx]
        else:
            times = librosa.frames_to_time(
                np.asarray(boundary_idx) * 8, sr=sr, hop_length=hop,
            ).tolist()
            times = [float(t) for t in times]
        points = [0.0] + [t for t in times if 1.0 < t < duration - 1.0] + [float(duration)]
        points = sorted(set(round(p, 3) for p in points))
        if len(points) < 3:
            raise RuntimeError("段落边界不足")
    except Exception as exc:  # noqa: BLE001
        LOG.warning("段落切分失败，平均分段：%s", exc)
        count = max(3, min(6, int(duration // 40) + 1))
        points = [round(duration * i / count, 3) for i in range(count + 1)]

    # 合并过短片段
    min_len = max(6.0, duration * 0.04)
    merged = [points[0]]
    for point in points[1:]:
        if point - merged[-1] < min_len and point != points[-1]:
            continue
        merged.append(point)
    if len(merged) < 3:
        merged = points

    # 每段特征签名（用于判断哪些段是同一段落的重复）
    signatures = []
    for index in range(len(merged) - 1):
        start, end = merged[index], merged[index + 1]
        if beat_times is not None:
            frame_start = int(np.searchsorted(beat_times, start))
            frame_end = int(np.searchsorted(beat_times, end))
        else:
            frame_start = int(start * sr / hop / 8.0)
            frame_end = int(end * sr / hop / 8.0)
        frame_start = max(0, min(frame_start, feat.shape[1] - 1))
        frame_end = max(frame_start + 1, min(frame_end, feat.shape[1]))
        signature = np.mean(feat[:, frame_start:frame_end], axis=1)
        norm = np.linalg.norm(signature) or 1.0
        signatures.append(signature / norm)

    clusters = []
    cluster_signatures = []
    for signature in signatures:
        best_index = None
        best_similarity = 0.0
        for index, center in enumerate(cluster_signatures):
            similarity = float(np.dot(signature, center))
            if similarity > best_similarity:
                best_similarity = similarity
                best_index = index
        if best_index is not None and best_similarity >= 0.985:
            clusters.append(best_index)
        else:
            clusters.append(len(cluster_signatures))
            cluster_signatures.append(signature)

    energies = []
    for index in range(len(merged) - 1):
        segment = y[int(merged[index] * sr):int(merged[index + 1] * sr)]
        if segment.size:
            energies.append(20.0 * math.log10(float(np.sqrt(np.mean(segment ** 2))) + 1e-12))
        else:
            energies.append(-120.0)

    labels = _label_clusters(clusters, merged, duration, energies)
    sections = []
    for index in range(len(merged) - 1):
        start, end = merged[index], merged[index + 1]
        en = labels[index]
        label = SECTION_LABELS[en]
        sections.append({
            "id": "s%d" % (index + 1),
            "label": label,
            "type": label,
            "en": en,
            "start": round(start, 2),
            "end": round(end, 2),
            "duration": round(end - start, 2),
            "color": SECTION_COLORS.get(label, SECTION_COLORS["其他"]),
            "cluster": clusters[index],
            "rms_dbfs": round(energies[index], 1),
        })
    return sections


def _label_clusters(clusters, points, duration, energies=None):
    """按位置、重复度与能量给段落起名（推断，不保证音乐学准确）。

    副歌通常比主歌响，所以用每段 RMS 决定谁是副歌，而不是用「谁最长」。
    """
    count = len(clusters)
    if count <= 1:
        return ["Verse"] * count

    totals = {}
    counts = {}
    energy_by_cluster = {}
    for index, cluster in enumerate(clusters):
        length = points[index + 1] - points[index]
        totals[cluster] = totals.get(cluster, 0.0) + length
        counts[cluster] = counts.get(cluster, 0) + 1
        energy = energies[index] if energies else 0.0
        energy_by_cluster.setdefault(cluster, []).append((energy, length))

    mean_energy = {}
    for cluster, values in energy_by_cluster.items():
        weight = sum(length for _, length in values) or 1.0
        mean_energy[cluster] = sum(energy * length for energy, length in values) / weight

    labels = ["Verse"] * count
    intro_cluster = None
    if counts[clusters[0]] == 1 and totals[clusters[0]] <= duration * 0.3:
        labels[0] = "Intro"
        intro_cluster = clusters[0]

    outro_cluster = None
    if (clusters[-1] != clusters[0] and counts[clusters[-1]] == 1
            and totals[clusters[-1]] <= duration * 0.3):
        labels[-1] = "Outro"
        outro_cluster = clusters[-1]

    candidates = [cluster for cluster in totals if cluster not in (intro_cluster, outro_cluster)]
    if candidates:
        ordered = sorted(candidates, key=lambda cluster: mean_energy.get(cluster, -120.0), reverse=True)
        chorus_cluster = ordered[0]
        chorus_energy = mean_energy.get(chorus_cluster, -120.0)
        verse_cluster = ordered[1] if len(ordered) > 1 else None

        for index, cluster in enumerate(clusters):
            if labels[index] in ("Intro", "Outro"):
                continue
            if cluster == chorus_cluster:
                labels[index] = "Chorus"
            elif mean_energy.get(cluster, -120.0) >= chorus_energy - 1.5:
                labels[index] = "Chorus"
            elif cluster == verse_cluster:
                labels[index] = "Verse"
            elif (counts.get(cluster, 0) == 1 and "Bridge" not in labels
                  and "Chorus" in labels[:index]):
                # 只在副歌之后、且只出现一次的中段才叫桥段
                labels[index] = "Bridge"
            else:
                labels[index] = "Verse"
    return labels


# ----------------------------------------------------------------------------
# 和弦
# ----------------------------------------------------------------------------
class ChordModel:
    """Chord-CNN-LSTM 封装（与识音云端同一个模型）。"""

    def __init__(self, model_dir):
        self.model_dir = model_dir
        self._function = None
        self.loaded = False
        self.error = None

    def load(self):
        if self.loaded:
            return self._function is not None
        self.loaded = True
        if not self.model_dir or not os.path.isdir(self.model_dir):
            self.error = "和弦模型目录不存在：%s" % self.model_dir
            return False
        cwd = os.getcwd()
        try:
            os.chdir(self.model_dir)
            if self.model_dir not in sys.path:
                sys.path.insert(0, self.model_dir)
            from chord_recognition import chord_recognition  # type: ignore
            self._function = chord_recognition
            return True
        except Exception as exc:  # noqa: BLE001
            self.error = "和弦模型加载失败：%s" % exc
            LOG.warning(self.error)
            return False
        finally:
            try:
                os.chdir(cwd)
            except OSError:
                pass

    def detect(self, audio_path):
        if not self.load():
            return None, self.error
        cwd = os.getcwd()
        fd, lab_path = tempfile.mkstemp(suffix=".lab")
        os.close(fd)
        try:
            os.chdir(self.model_dir)
            # 模型内部会 print 加载日志，收进缓冲区避免污染分析输出
            import contextlib
            import io
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                ok = self._function(os.path.abspath(audio_path), lab_path, "submission")
            if not ok:
                return None, "和弦模型返回失败"
            chords = []
            with open(lab_path, "r", encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    parts = line.strip().split("\t")
                    if len(parts) >= 3:
                        chords.append({
                            "start": round(float(parts[0]), 3),
                            "end": round(float(parts[1]), 3),
                            "chord": parts[2].strip(),
                            "confidence": 1.0,
                        })
            if not chords:
                return None, "和弦模型没有输出"
            return chords, None
        except Exception as exc:  # noqa: BLE001
            LOG.warning("和弦识别失败：%s", exc)
            return None, "和弦识别失败：%s" % exc
        finally:
            try:
                os.chdir(cwd)
            except OSError:
                pass
            try:
                os.unlink(lab_path)
            except OSError:
                pass


def detect_chords_chroma(y, sr):
    """应急方案：chroma 模板匹配（质量一般，但绝不给假数据）。"""
    import librosa
    from scipy.ndimage import median_filter
    import chordsheet

    hop = 2048
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop, bins_per_octave=24)
    chroma = librosa.util.normalize(chroma, axis=0)
    times = librosa.frames_to_time(np.arange(chroma.shape[1]), sr=sr, hop_length=hop)

    templates = chordsheet.chord_templates()
    template_matrix = np.asarray([item[2] for item in templates], dtype=float)
    template_matrix = template_matrix / (np.linalg.norm(template_matrix, axis=1, keepdims=True) + 1e-9)
    scores = template_matrix @ chroma  # (n_templates, n_frames)

    # 低能量帧判为无和弦
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=hop)[0]
    rms = np.pad(rms, (0, max(0, scores.shape[1] - len(rms))))[:scores.shape[1]]
    threshold = max(1e-4, float(np.percentile(rms, 15)))
    best = np.argmax(scores, axis=0)
    best_score = np.max(scores, axis=0)
    best[rms < threshold] = -1

    best = median_filter(best, size=5, mode="nearest")
    labels = []
    for index, template_index in enumerate(best):
        if template_index < 0 or best_score[index] < 0.35:
            labels.append(None)
        else:
            root, suffix, _ = templates[template_index]
            labels.append(chordsheet.chord_label_from_parts(root, suffix))

    segments = []
    start = None
    current = None
    for index, label in enumerate(labels):
        if label != current:
            if current is not None and start is not None:
                segments.append({
                    "start": round(float(times[start]), 3),
                    "end": round(float(times[index]), 3),
                    "chord": current,
                    "confidence": 0.5,
                })
            start = index
            current = label
    if current is not None and start is not None:
        segments.append({
            "start": round(float(times[start]), 3),
            "end": round(float(times[-1]), 3),
            "chord": current,
            "confidence": 0.5,
        })

    # 合并 < 0.4s 的碎片
    cleaned = []
    for segment in segments:
        if segment["end"] - segment["start"] < 0.4 and cleaned:
            cleaned[-1]["end"] = segment["end"]
        else:
            cleaned.append(segment)
    return cleaned


def detect_chords(path, y, sr, model_dir=None, allow_cnn=True):
    """优先 CNN；不可用时降级 chroma 模板，并明确回报引擎。"""
    warnings = []
    if allow_cnn and model_dir:
        model = ChordModel(model_dir)
        chords, error = model.detect(path)
        if chords:
            return chords, "chord-cnn-lstm", warnings
        if error:
            warnings.append(error + "（已降级到 chroma 模板，准确度下降）")
    chords = detect_chords_chroma(y, sr)
    return chords, "chroma-template", warnings


# ----------------------------------------------------------------------------
# 响度（ITU-R BS.1770-4 / EBU R128 近似实现）
# ----------------------------------------------------------------------------
def analyze_loudness(path):
    """综合响度 LUFS、采样峰值、RMS、动态范围。"""
    import librosa

    # 峰值/RMS 用原始采样率算（重采样会让峰值虚高超过 0 dBFS），
    # K 加权才重采样到 48 kHz 套标准系数。
    y, native_sr = librosa.load(path, sr=None, mono=True)
    if y.size == 0:
        return None
    if native_sr != 48000:
        weighted_source = librosa.resample(y, orig_sr=native_sr, target_sr=48000)
    else:
        weighted_source = y
    sr = 48000

    # K 加权：高架滤波 + 高通（48 kHz 标准系数）
    b1 = [1.53512485958697, -2.69169618940638, 1.19839281085285]
    a1 = [1.0, -1.69065929318241, 0.73248077421585]
    b2 = [1.0, -2.0, 1.0]
    a2 = [1.0, -1.99004745483398, 0.99007225036621]

    from scipy.signal import lfilter
    weighted = lfilter(b1, a1, weighted_source)
    weighted = lfilter(b2, a2, weighted)

    block = int(0.4 * sr)
    step = int(0.1 * sr)
    if len(weighted) < block:
        weighted = np.pad(weighted, (0, block - len(weighted)))
    block_energy = []
    for start in range(0, len(weighted) - block + 1, step):
        chunk = weighted[start:start + block]
        block_energy.append(float(np.mean(chunk ** 2)))
    block_energy = np.asarray(block_energy, dtype=float)
    if block_energy.size == 0:
        return None
    block_lufs = -0.691 + 10.0 * np.log10(block_energy + 1e-12)

    abs_gate = block_lufs > -70.0
    if not np.any(abs_gate):
        return None
    relative_threshold = -0.691 + 10.0 * math.log10(float(np.mean(block_energy[abs_gate])) + 1e-12) - 10.0
    keep = abs_gate & (block_lufs > relative_threshold)
    if not np.any(keep):
        keep = abs_gate
    integrated = -0.691 + 10.0 * math.log10(float(np.mean(block_energy[keep])) + 1e-12)

    # 短时响度（3 s）用于动态范围
    short_block = int(3.0 * sr)
    short_step = int(1.0 * sr)
    short_values = []
    if len(weighted) >= short_block:
        for start in range(0, len(weighted) - short_block + 1, short_step):
            chunk = weighted[start:start + short_block]
            energy = float(np.mean(chunk ** 2))
            value = -0.691 + 10.0 * math.log10(energy + 1e-12)
            short_values.append(value)
    lra = None
    if len(short_values) >= 4:
        values = np.asarray(short_values)
        values = values[values > -70.0]
        if values.size >= 4:
            low = float(np.percentile(values, 10))
            high = float(np.percentile(values, 95))
            lra = round(high - low, 1)

    peak = float(np.max(np.abs(y)))
    peak_dbfs = 20.0 * math.log10(peak + 1e-12) if peak > 0 else -120.0
    rms = float(np.sqrt(np.mean(y ** 2)))
    rms_dbfs = 20.0 * math.log10(rms + 1e-12) if rms > 0 else -120.0

    return {
        "lufs": round(integrated, 1),
        "peak_dbfs": round(peak_dbfs, 1),
        "rms_dbfs": round(rms_dbfs, 1),
        "crest_db": round(peak_dbfs - rms_dbfs, 1),
        "lra": lra,
        "sample_rate": sr,
    }


# ----------------------------------------------------------------------------
# 音色 / 频谱
# ----------------------------------------------------------------------------
def compute_waveform(y, buckets=1200):
    """峰值包络，给本地钢琴卷帘的概览波形用（0-1，1200 个点）。"""
    if y is None or len(y) == 0:
        return []
    length = int(len(y))
    step = max(1, length // max(1, buckets))
    peaks = []
    for start in range(0, length, step):
        chunk = y[start:start + step]
        if chunk.size:
            peaks.append(float(abs(chunk).max()))
    highest = max(peaks) or 1.0
    return [round(min(1.0, value / highest), 3) for value in peaks[:buckets]]


def analyze_timbre(y, sr):
    import librosa

    if y.size == 0:
        return None
    stft = np.abs(librosa.stft(y, n_fft=2048, hop_length=512))
    if stft.size == 0:
        return None

    centroid = float(np.mean(librosa.feature.spectral_centroid(S=stft, sr=sr)))
    rolloff = float(np.mean(librosa.feature.spectral_rolloff(S=stft, sr=sr, roll_percent=0.85)))
    flatness = float(np.mean(librosa.feature.spectral_flatness(S=stft)))
    zcr = float(np.mean(librosa.feature.zero_crossing_rate(y)))

    mel = librosa.feature.melspectrogram(S=stft ** 2, sr=sr, n_mels=64, fmax=sr / 2.0)
    freqs = librosa.mel_frequencies(n_mels=64, fmax=sr / 2.0)
    power = np.mean(mel, axis=1)
    total = float(np.sum(power)) or 1.0
    bands = {
        "low": float(np.sum(power[freqs < 250]) / total),
        "mid": float(np.sum(power[(freqs >= 250) & (freqs < 2000)]) / total),
        "high": float(np.sum(power[(freqs >= 2000) & (freqs < 6000)]) / total),
        "air": float(np.sum(power[freqs >= 6000]) / total),
    }

    tuning = None
    try:
        tuning = float(librosa.estimate_tuning(y=y, sr=sr))
    except Exception:  # noqa: BLE001
        tuning = None

    return {
        "spectral_centroid_hz": round(centroid, 1),
        "spectral_rolloff_hz": round(rolloff, 1),
        "spectral_flatness": round(flatness, 4),
        "zero_crossing_rate": round(zcr, 4),
        "tuning_cents": None if tuning is None else round(tuning * 100.0, 1),
        "bands": {key: round(value, 3) for key, value in bands.items()},
    }
