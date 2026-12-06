"""把 analysis.json 渲染成中文报告 / 和弦谱（不依赖第三方库）。"""

from chordsheet import format_time, format_time_ms

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def midi_name(pitch):
    try:
        pitch = int(pitch)
    except (TypeError, ValueError):
        return "-"
    return "%s%d" % (NOTE_NAMES[pitch % 12], pitch // 12 - 1)


def _pct(value):
    try:
        return "%d%%" % int(round(float(value) * 100))
    except (TypeError, ValueError):
        return "-"


def _db(value):
    try:
        return "%.1f dBFS" % float(value)
    except (TypeError, ValueError):
        return "-"


def _lufs(value):
    try:
        return "%.1f LUFS" % float(value)
    except (TypeError, ValueError):
        return "-"


def summary_line(analysis):
    """一行概览，给 AI 和终端看。"""
    key = analysis.get("key") or {}
    tempo = analysis.get("tempo") or {}
    sections = analysis.get("sections") or []
    return "%s｜%.1f BPM｜%s｜%d 段｜%s" % (
        key.get("display") or "调性未知",
        float(tempo.get("bpm") or 0.0),
        tempo.get("time_signature") or "4/4",
        len(sections),
        format_time((analysis.get("source") or {}).get("duration") or 0),
    )


def build(analysis):
    """完整 Markdown 报告。"""
    source = analysis.get("source") or {}
    key = analysis.get("key") or {}
    tempo = analysis.get("tempo") or {}
    loudness = analysis.get("loudness") or {}
    timbre = analysis.get("timbre") or {}
    sections = analysis.get("sections") or []
    chords = analysis.get("chords") or []
    stats = analysis.get("chord_stats") or {}
    capo = analysis.get("capo") or {}
    notes_meta = analysis.get("notes_meta") or {}
    warnings = analysis.get("warnings") or []
    engine = analysis.get("engine") or {}

    title = source.get("title") or source.get("filename") or "未命名歌曲"
    artist = source.get("artist")

    lines = []
    lines.append("# 《%s》— 识音分析报告" % title)
    lines.append("")
    if artist:
        lines.append("> 歌手/来源：%s ｜ 分析时间：%s" % (artist, analysis.get("generated_at", "")))
    else:
        lines.append("> 分析时间：%s" % analysis.get("generated_at", ""))
    lines.append("> 引擎：识音本地免费版（节拍 %s · 和弦 %s）｜ 用时 %.1f 秒" % (
        engine.get("beats") or "-",
        engine.get("chords") or "-",
        float((analysis.get("stats") or {}).get("elapsed_sec") or 0.0),
    ))
    lines.append("")

    lines.append("## 一、一句话概览")
    lines.append("")
    lines.append("- 调性：**%s**（关系调 %s，置信度 %.2f）" % (
        key.get("display") or "未知", key.get("relative") or "-", float(key.get("confidence") or 0.0)))
    evidence = key.get("evidence") or {}
    if evidence.get("note"):
        lines.append("  - ⚠️ %s（首和弦 %s，末和弦 %s；关系调和弦占比 %s）" % (
            evidence["note"], evidence.get("first_chord") or "-",
            evidence.get("last_chord") or "-", _pct(evidence.get("relative_share"))))
    lines.append("- 速度：**%s BPM**，%s，共 %d 个节拍 / %d 个小节起始" % (
        tempo.get("bpm") or "-", tempo.get("time_signature") or "4/4",
        len(analysis.get("beats") or []), len(analysis.get("downbeats") or [])))
    lines.append("- 结构：%d 段（%s）" % (
        len(sections), " / ".join(section["en"] for section in sections)))
    lines.append("- 和弦：%d 个片段、%d 个不同和弦；逐小节谱见第三节" % (
        len(chords), len(stats.get("unique") or [])))
    if notes_meta.get("count"):
        lines.append("- 音符：**%d 个**（Basic Pitch · 混合音轨），音域 %s – %s" % (
            notes_meta["count"], midi_name(notes_meta.get("pitch_min")), midi_name(notes_meta.get("pitch_max"))))
    if loudness:
        lines.append("- 响度：综合 %s，峰值 %s，动态范围 %s" % (
            _lufs(loudness.get("lufs")), _db(loudness.get("peak_dbfs")),
            ("%.1f LU" % loudness["lra"]) if loudness.get("lra") is not None else "未知"))
    lines.append("")

    lines.append("## 二、基本信息")
    lines.append("")
    lines.append("| 项目 | 值 |")
    lines.append("|---|---|")
    lines.append("| 文件 | `%s` |" % source.get("filename", "-"))
    lines.append("| 时长 | %s |" % format_time(source.get("duration") or 0))
    lines.append("| 格式 | %s / %s |" % (
        (source.get("format") or "-").upper(), source.get("codec") or "-"))
    lines.append("| 采样率 / 声道 | %s Hz / %s |" % (
        source.get("sample_rate") or "-", source.get("channels") or "-"))
    if source.get("bit_rate"):
        lines.append("| 码率 | %d kbps |" % int(int(source["bit_rate"]) / 1000))
    if source.get("album"):
        lines.append("| 专辑 | %s |" % source["album"])
    lines.append("| 响度（LUFS） | %s |" % _lufs(loudness.get("lufs")))
    lines.append("| 峰值 / RMS | %s / %s |" % (_db(loudness.get("peak_dbfs")), _db(loudness.get("rms_dbfs"))))
    lines.append("| 频谱质心 | %s Hz |" % (timbre.get("spectral_centroid_hz") or "-"))
    if timbre.get("tuning_cents") is not None:
        lines.append("| 调音偏差 | %.1f 音分 |" % timbre["tuning_cents"])
    lines.append("")

    lines.append("## 三、段落结构与和弦")
    lines.append("")
    lines.append("| # | 段落 | 时间 | 时长 | 主要和弦 | 段内响度 |")
    lines.append("|---|---|---|---|---|---|")
    for index, section in enumerate(sections, 1):
        progression = section.get("progression") or []
        chord_text = " – ".join(progression[:6]) if progression else "-"
        lines.append("| %d | %s | %s – %s | %s | %s | %s |" % (
            index, section.get("label") or section.get("en"),
            format_time(section.get("start")), format_time(section.get("end")),
            format_time(section.get("duration")), chord_text,
            _db(section.get("rms_dbfs"))))
    lines.append("")

    for index, section in enumerate(sections, 1):
        chart = section.get("chart") or []
        if not chart:
            continue
        lines.append("### %d. %s（%s – %s）" % (
            index, section.get("label") or section.get("en"),
            format_time_ms(section.get("start")), format_time_ms(section.get("end"))))
        lines.append("")
        lines.append("```")
        for row in chart:
            lines.append(row["text"])
        lines.append("```")
        lines.append("")

    lines.append("## 四、和弦池与反复进行")
    lines.append("")
    unique = stats.get("unique") or []
    lines.append("- 和弦池：%s" % ("、".join(unique) if unique else "未识别"))
    top = stats.get("top") or []
    if top:
        lines.append("- 出现最多：%s" % ("，".join("%s（%d 次）" % (item["chord"], item["count"]) for item in top[:8])))
    loops = stats.get("loops") or []
    if loops:
        lines.append("- 反复出现的进行：")
        for loop in loops:
            lines.append("  - %s（%d 次）" % (" – ".join(loop["chords"]), loop["count"]))
    lines.append("")

    if capo and capo.get("capo") is not None:
        lines.append("## 五、变调夹与指法")
        lines.append("")
        lines.append("- %s" % capo.get("note", ""))
        transposed = capo.get("chart") or []
        if transposed:
            lines.append("")
            lines.append("按变调夹指法（实际音高不变）：")
            lines.append("")
            lines.append("```")
            for row in transposed:
                lines.append(row["text"])
            lines.append("```")
        lines.append("")

    lines.append("## 六、声音与制作特征")
    lines.append("")
    if timbre:
        bands = timbre.get("bands") or {}
        lines.append("- 频段占比：低频 %s · 中频 %s · 高频 %s · 空气感 %s" % (
            _pct(bands.get("low")), _pct(bands.get("mid")),
            _pct(bands.get("high")), _pct(bands.get("air"))))
        lines.append("- 频谱质心 %s Hz，滚降点 %s Hz，平坦度 %.3f，过零率 %.3f" % (
            timbre.get("spectral_centroid_hz"), timbre.get("spectral_rolloff_hz"),
            float(timbre.get("spectral_flatness") or 0), float(timbre.get("zero_crossing_rate") or 0)))
    if loudness:
        lines.append("- 综合响度 %s，峰值 %s，RMS %s，峰均比 %.1f dB，响度范围 %s" % (
            _lufs(loudness.get("lufs")), _db(loudness.get("peak_dbfs")),
            _db(loudness.get("rms_dbfs")), float(loudness.get("crest_db") or 0),
            ("%.1f LU" % loudness["lra"]) if loudness.get("lra") is not None else "未知"))
    stability = tempo.get("stability") or {}
    if stability:
        lines.append("- 节奏稳定度 %.3f（拍间距变异系数 %.3f，越接近 1 越稳）" % (
            float(stability.get("stability") or 0), float(stability.get("cv") or 0)))
    lines.append("")

    lines.append("## 七、音符转写（本地免费）")
    lines.append("")
    if notes_meta.get("count"):
        lines.append("- 引擎：Basic Pitch（ICASSP 2022 NMP），在**混合音轨**上转写，未分轨")
        lines.append("- 音符：%d 个；音域 %s – %s；密度 %.1f 个/秒；最大复音 %d" % (
            notes_meta["count"],
            midi_name(notes_meta.get("pitch_min")),
            midi_name(notes_meta.get("pitch_max")),
            float(notes_meta.get("density") or 0),
            int(notes_meta.get("polyphony") or 0),
        ))
        if notes_meta.get("median_duration"):
            lines.append("- 音符中位时长：%.0f ms" % (float(notes_meta["median_duration"]) * 1000))
        classes = notes_meta.get("pitch_classes") or []
        if classes:
            ranked = sorted(enumerate(classes), key=lambda item: item[1], reverse=True)[:6]
            lines.append("- 音级分布（前 6）：%s" % " · ".join(
                "%s %d" % (NOTE_NAMES[index], count) for index, count in ranked if count))
        lines.append("- 查看：运行 `shiyin view \"<结果目录>\"` 打开本地钢琴卷帘，可试听、缩放、对照段落")
        lines.append("- 说明：鼓点、混响与多人声会带来少量伪音符；分轨后的逐轨转写更干净。")
    else:
        lines.append("- 本次没有音符数据（可能用了 `--no-notes`，或 Basic Pitch 未安装）。")
        lines.append("- 重新分析时去掉 `--no-notes`，并确认 `basic-pitch` 已安装。")
    lines.append("")

    lines.append("## 八、说明与局限")
    lines.append("")
    lines.append("- 免费版在**本机**完成：节拍、调性、和弦、段落、响度、频谱，以及 Basic Pitch 混合音轨音符转写；音频不上传、不消耗识音额度。")
    lines.append("- 和弦来自 Chord-CNN-LSTM（与识音云端同款模型）；若降级为 chroma 模板，准确度会明显下降。")
    lines.append("- 段落标签是按重复度推断的（Intro/Verse/Chorus…），不是人工标注，可能有偏差。")
    lines.append("- 音符是混合音轨转写（未分轨），鼓点会带来少量伪音符；分轨后的逐轨转写、MIDI/乐谱导出属于付费能力。")
    lines.append("")
    if warnings:
        lines.append("### 本次告警")
        lines.append("")
        for warning in warnings:
            lines.append("- %s" % warning)
        lines.append("")

    paid = analysis.get("paid") or {}
    if paid.get("site"):
        lines.append("## 九、想要更细的结果？")
        lines.append("")
        lines.append("分轨（人声/鼓/贝斯/其他）、分轨后的逐轨音符、MIDI 导出、乐谱生成需要识音云端能力：")
        lines.append("")
        lines.append("- 打开 **%s** 上传同一首歌即可" % paid["site"])
        for feature in paid.get("features") or []:
            lines.append("- %s：%s" % (feature.get("name"), feature.get("url")))
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def build_chords_md(analysis):
    """只含和弦谱的精简版，方便打印/夹在谱架上。"""
    source = analysis.get("source") or {}
    key = analysis.get("key") or {}
    tempo = analysis.get("tempo") or {}
    capo = analysis.get("capo") or {}
    sections = analysis.get("sections") or []

    lines = []
    lines.append("# 和弦谱｜%s" % (source.get("title") or source.get("filename")))
    lines.append("")
    lines.append("调性：%s ｜ %s BPM ｜ %s" % (
        key.get("display") or "-", tempo.get("bpm") or "-", tempo.get("time_signature") or "4/4"))
    if capo.get("capo"):
        lines.append("变调夹：%s" % capo.get("note"))
    lines.append("")

    for section in sections:
        chart = section.get("chart") or []
        if not chart:
            continue
        lines.append("## %s（%s – %s）" % (
            section.get("label") or section.get("en"),
            format_time(section.get("start")), format_time(section.get("end"))))
        lines.append("")
        lines.append("```")
        for row in chart:
            lines.append(row["text"])
        lines.append("```")
        lines.append("")

    lines.append("---")
    capo_chart = capo.get("chart") or []
    if capo.get("capo") and capo_chart:
        lines.append("")
        lines.append("## 变调夹谱（%d 品 · %s 指法）" % (capo["capo"], capo.get("shape_key") or "-"))
        lines.append("")
        lines.append("```")
        for row in capo_chart:
            lines.append(row["text"])
        lines.append("```")
        lines.append("")
    lines.append("识音本地免费版生成 · 和弦为 AI 识别结果，仅供参考")
    return "\n".join(lines).rstrip() + "\n"


def build_csv(analysis):
    """逐小节 CSV：小节号、开始、结束、和弦、罗马级数。"""
    rows = [["bar", "start", "end", "chord", "roman"]]
    for bar in analysis.get("bars") or []:
        rows.append([
            str(bar.get("index")),
            "%.2f" % float(bar.get("start") or 0),
            "%.2f" % float(bar.get("end") or 0),
            bar.get("chord") or "",
            bar.get("roman") or "",
        ])
    return "\n".join(",".join(row) for row in rows) + "\n"
