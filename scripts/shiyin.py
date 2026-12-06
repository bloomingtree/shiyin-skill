"""识音 Skill 命令行（纯标准库，任意 Python 3.6+ 可运行）。

    shiyin analyze "D:\\Music\\某首歌.mp3"     # 本地免费分析
    shiyin find "歌名"                          # 在曲库目录里找歌
    shiyin open separate                        # 打开识音官网对应页面
    shiyin doctor                               # 自检运行环境
    shiyin show <结果目录>                       # 查看已有分析
    shiyin list                                 # 列出历史分析
    shiyin config                               # 查看/修改配置

重活（librosa / torch / 和弦模型）都在 analyze_song.py 里用专门的 Python 环境跑。
"""

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from datetime import datetime

VERSION = "1.1.0"
HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".shiyin")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
PYTHON_HINT_PATH = os.path.join(CONFIG_DIR, "python.txt")

AUDIO_EXTENSIONS = {
    ".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma", ".aiff", ".aif",
    ".mp4", ".mkv", ".mov", ".webm", ".m4v",
}
SKIP_DIRS = {
    "node_modules", ".git", ".svn", "$RECYCLE.BIN", "System Volume Information",
    "AppData", "Windows", "Program Files", "Program Files (x86)", "ProgramData",
}

SITE = "https://shiyin.notalabs.cn"
PAGES = {
    "site": (SITE + "/", "识音首页（上传分析）"),
    "home": (SITE + "/", "识音首页（上传分析）"),
    "upload": (SITE + "/", "识音首页（上传分析）"),
    "main": (SITE + "/main", "编辑工作台（钢琴卷帘 / 试听）"),
    "practice": (SITE + "/main", "编辑工作台（练习模式）"),
    "stems": (SITE + "/separate", "四轨分离"),
    "separate": (SITE + "/separate", "四轨分离"),
    "midi": (SITE + "/pricing", "套餐与定价（MIDI 导出在专业版）"),
    "sheet": (SITE + "/audio-to-sheet-music", "音频转乐谱指南"),
    "pricing": (SITE + "/pricing", "套餐与定价"),
    "help": (SITE + "/help", "帮助中心"),
}


# ---------------------------------------------------------------------------
# 输出编码
# ---------------------------------------------------------------------------
def setup_stdout():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def say(message=""):
    print(message, flush=True)


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
def guess_project_root():
    env = os.environ.get("SHIYIN_PROJECT_ROOT")
    if env and os.path.isdir(env):
        return env
    return None


def guess_python():
    env = os.environ.get("SHIYIN_PYTHON")
    if env and os.path.isfile(env):
        return env
    candidates = [
        os.path.join(os.path.expanduser("~"), "anaconda3", "envs", "python311", "python.exe"),
        os.path.join(os.path.expanduser("~"), "miniconda3", "envs", "python311", "python.exe"),
        os.path.join(os.path.expanduser("~"), "anaconda3", "python.exe"),
        os.path.join(os.path.expanduser("~"), "miniconda3", "python.exe"),
    ]
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


def default_config():
    home = os.path.expanduser("~")
    roots = []
    for name in ("Music", "Downloads", "Desktop"):
        path = os.path.join(home, name)
        if os.path.isdir(path):
            roots.append(path)
    project_root = guess_project_root()
    if project_root:
        script_dir = os.path.join(os.path.dirname(project_root), "scripts")
        if os.path.isdir(script_dir):
            roots.append(script_dir)
    return {
        "python": guess_python() or "",
        "project_root": project_root or "",
        "output_root": os.path.join(home, "Music", "识音分析"),
        "library_roots": roots,
        "site": SITE,
        "fast": False,
        "max_seconds": 1800,
    }


def load_config():
    config = default_config()
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
                saved = json.load(handle)
            if isinstance(saved, dict):
                config.update(saved)
        except (OSError, ValueError) as exc:
            say("[warn] 配置文件读取失败，使用默认值：%s" % exc)
    return config


def save_config(config):
    if not os.path.isdir(CONFIG_DIR):
        os.makedirs(CONFIG_DIR)
    with open(CONFIG_PATH, "w", encoding="utf-8") as handle:
        json.dump(config, handle, ensure_ascii=False, indent=2)
    if config.get("python"):
        with open(PYTHON_HINT_PATH, "w", encoding="utf-8") as handle:
            handle.write(config["python"])


# ---------------------------------------------------------------------------
# Python 环境解析
# ---------------------------------------------------------------------------
def probe_audio_env(python_path, timeout=60):
    try:
        result = subprocess.run(
            [python_path, "-c", "import librosa, numpy, scipy; print('ok')"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
        )
        return result.returncode == 0 and b"ok" in result.stdout
    except (OSError, subprocess.SubprocessError):
        return False


def resolve_python(config, probe=True):
    """返回能跑音频分析的 Python；找不到返回 None。"""
    configured = config.get("python") or ""
    if configured and os.path.isfile(configured):
        if not probe or probe_audio_env(configured):
            return configured
        say("[warn] 配置的 Python 缺少 librosa/scipy，继续尝试其他环境：%s" % configured)

    env = os.environ.get("SHIYIN_PYTHON")
    candidates = [env] if env else []
    for name in ("python3.11", "python3.10", "python3", "python"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    candidates.append(sys.executable)
    seen = set()
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        if os.path.isfile(candidate) and probe_audio_env(candidate):
            return candidate
    return None


# ---------------------------------------------------------------------------
# 找歌
# ---------------------------------------------------------------------------
def iter_audio_files(root, max_depth=6):
    root = os.path.abspath(root)
    base_depth = root.rstrip("\\/").count(os.sep)
    for current, dirs, files in os.walk(root):
        depth = current.rstrip("\\/").count(os.sep) - base_depth
        if depth >= max_depth:
            dirs[:] = []
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for name in files:
            extension = os.path.splitext(name)[1].lower()
            if extension in AUDIO_EXTENSIONS:
                yield os.path.join(current, name)


def score_match(path, query):
    name = os.path.basename(path).lower()
    stem = os.path.splitext(name)[0]
    normalized = query.lower().strip()
    if not normalized:
        return 0
    tokens = [token for token in re.split(r"\s+", normalized) if token]
    score = 0
    if normalized in stem:
        score += 12
    for token in tokens:
        position = stem.find(token)
        if position < 0:
            token = re.sub(r"[^\w\u4e00-\u9fff]+", "", token)
            position = stem.find(token) if token else -1
        if position < 0:
            if normalized in name:
                score += 2
                continue
            return None
        score += 6 if position == 0 else 3
    return score


def search_songs(query, extra_roots=None, limit=10):
    config = load_config()
    roots = list(extra_roots or [])
    roots.extend(config.get("library_roots") or [])
    results = []
    seen = set()
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        for path in iter_audio_files(root):
            if path in seen:
                continue
            seen.add(path)
            score = score_match(path, query)
            if score is None or score <= 0:
                continue
            try:
                mtime = os.path.getmtime(path)
                size = os.path.getsize(path)
            except OSError:
                mtime, size = 0, 0
            results.append({
                "path": path,
                "name": os.path.basename(path),
                "score": score,
                "mtime": mtime,
                "size": size,
            })
    results.sort(key=lambda item: (item["score"], item["mtime"]), reverse=True)
    return results[:limit]


# ---------------------------------------------------------------------------
# 分析
# ---------------------------------------------------------------------------
def slugify(name):
    text = os.path.splitext(os.path.basename(name))[0]
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", text).strip(" .-")
    return (text[:60] or "song")


def cmd_analyze(args):
    config = load_config()
    target = args.target

    if target.lower().startswith(("http://", "https://")):
        say("[error] 不支持直接分析网络链接。请先把音频下载到本地，再传本地路径。")
        return 2

    if os.path.isdir(target):
        candidates = list(iter_audio_files(target, max_depth=1))
        if len(candidates) == 1:
            target = candidates[0]
        else:
            say("[error] 这是一个目录，请给出具体音频文件（目录内有 %d 个候选）" % len(candidates))
            for candidate in candidates[:10]:
                say("  - %s" % candidate)
            return 2

    if not os.path.exists(target):
        matches = search_songs(target, extra_roots=args.root, limit=args.limit)
        if not matches:
            say("[error] 没找到这首歌：%s" % target)
            say("        把歌放进曲库目录，或用 --root 指定目录，也可以直接给完整路径。")
            say("        当前曲库目录：")
            for root in config.get("library_roots") or []:
                say("          - %s" % root)
            return 2
        if len(matches) > 1 and not args.first:
            say("[info] 找到多首，请指定其中一个（原样传路径即可）：")
            for index, item in enumerate(matches, 1):
                say("  %d. %s" % (index, item["path"]))
            return 3
        target = matches[0]["path"]
        say("[info] 匹配到：%s" % target)

    target = os.path.abspath(target)
    python_path = resolve_python(config)
    if not python_path:
        say("[error] 找不到带 librosa/scipy 的 Python 环境。")
        say("        运行 `shiyin doctor` 查看缺什么；或设置 SHIYIN_PYTHON 指向 python311。")
        return 4

    if args.out:
        out_dir = os.path.abspath(args.out)
    else:
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        out_dir = os.path.join(config.get("output_root") or os.path.join(os.path.expanduser("~"), "Music", "识音分析"),
                               "%s-%s" % (slugify(target), stamp))
    os.makedirs(out_dir, exist_ok=True)

    command = [
        python_path,
        os.path.join(HERE, "analyze_song.py"),
        "--audio", target,
        "--out", out_dir,
    ]
    if config.get("project_root"):
        command.extend(["--project-root", config["project_root"]])
    if args.fast or config.get("fast"):
        command.append("--fast")
    if args.no_cnn:
        command.append("--no-cnn")
    if args.no_chords:
        command.append("--no-chords")
    if args.no_notes:
        command.append("--no-notes")
    if args.no_loudness:
        command.append("--no-loudness")

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    try:
        code = subprocess.call(command, env=env)
    except KeyboardInterrupt:
        say("\n[info] 已中断")
        return 130

    if code != 0:
        say("[error] 分析失败（退出码 %d）。可运行 `shiyin doctor` 排查环境。" % code)
        return code

    analysis_path = os.path.join(out_dir, "analysis.json")
    if os.path.exists(analysis_path):
        say("")
        say("[shiyin] ANALYSIS_JSON=%s" % analysis_path)
        say("[shiyin] REPORT_MD=%s" % os.path.join(out_dir, "report.md"))
    return 0


# ---------------------------------------------------------------------------
# 其他命令
# ---------------------------------------------------------------------------
def cmd_find(args):
    matches = search_songs(args.query, extra_roots=args.root, limit=args.limit)
    if args.json:
        say(json.dumps(matches, ensure_ascii=False, indent=2))
        return 0 if matches else 1
    if not matches:
        say("[info] 没找到匹配的音频：%s" % args.query)
        return 1
    for index, item in enumerate(matches, 1):
        say("%d. %s" % (index, item["path"]))
    return 0


def cmd_open(args):
    page = (args.page or "site").lower()
    if page not in PAGES:
        say("[error] 未知页面：%s" % page)
        say("        可用：%s" % "、".join(sorted(PAGES)))
        return 2
    url, description = PAGES[page]
    say("[info] %s：%s" % (description, url))
    if not args.print_only:
        try:
            webbrowser.open(url)
            say("[info] 已用默认浏览器打开")
        except Exception as exc:  # noqa: BLE001
            say("[warn] 自动打开失败（%s），请手动访问上面的链接" % exc)
    return 0


VIEW_STATE_PATH = os.path.join(CONFIG_DIR, "view.json")


def _http_json(url, timeout=1.5, method="GET"):
    request = urllib.request.Request(
        url,
        data=b"{}" if method == "POST" else None,
        method=method,
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _view_health(port):
    try:
        return _http_json("http://127.0.0.1:%d/api/health" % int(port), timeout=1.2)
    except Exception:  # noqa: BLE001
        return None


def _free_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def _read_view_state():
    if not os.path.exists(VIEW_STATE_PATH):
        return None
    try:
        with open(VIEW_STATE_PATH, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _write_view_state(payload):
    if not os.path.isdir(CONFIG_DIR):
        os.makedirs(CONFIG_DIR)
    with open(VIEW_STATE_PATH, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)


def _stop_view(state):
    if not state:
        return False
    try:
        _http_json("http://127.0.0.1:%d/api/shutdown" % int(state["port"]), timeout=2.0, method="POST")
    except Exception:  # noqa: BLE001
        pass
    try:
        os.unlink(VIEW_STATE_PATH)
    except OSError:
        pass
    return True


def _latest_result_dir(config):
    root = config.get("output_root") or ""
    if not root or not os.path.isdir(root):
        return None
    best = None
    best_time = 0.0
    for name in os.listdir(root):
        candidate = os.path.join(root, name, "analysis.json")
        if os.path.exists(candidate):
            mtime = os.path.getmtime(candidate)
            if mtime > best_time:
                best_time = mtime
                best = os.path.join(root, name)
    return best


def cmd_view(args):
    config = load_config()
    current = _read_view_state()

    if args.stop:
        if current:
            _stop_view(current)
            say("[info] 已关闭本地钢琴卷帘服务")
            return 0
        say("[info] 没有正在运行的本地卷帘服务")
        return 0

    result_dir = args.path
    if result_dir:
        result_dir = os.path.abspath(result_dir)
        if os.path.isfile(result_dir):
            result_dir = os.path.dirname(result_dir)
    else:
        result_dir = _latest_result_dir(config)
    if not result_dir:
        say("[error] 还没有分析结果。先运行 shiyin analyze \"歌名或路径\"。")
        return 2
    if not os.path.exists(os.path.join(result_dir, "analysis.json")):
        say("[error] 目录里没有 analysis.json：%s" % result_dir)
        return 2

    if current:
        health = _view_health(current.get("port", 0))
        if health and os.path.abspath(current.get("dir", "")) == result_dir:
            url = "http://127.0.0.1:%d/" % int(current["port"])
            say("[info] 本地钢琴卷帘已在本机运行：%s" % url)
            say("[shiyin] VIEW_URL=%s" % url)
            if not args.no_open:
                webbrowser.open(url)
            return 0
        if health:
            _stop_view(current)

    port = _free_port()
    serve_script = os.path.join(HERE, "serve_view.py")
    command = [sys.executable, serve_script, "--dir", result_dir, "--port", str(port)]
    kwargs = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    if os.name == "nt":
        kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    try:
        subprocess.Popen(command, **kwargs)
    except OSError as exc:
        say("[error] 启动本地服务失败：%s" % exc)
        return 4

    health = None
    for _ in range(80):
        time.sleep(0.12)
        health = _view_health(port)
        if health:
            break
    if not health:
        say("[error] 本地服务启动超时，可手动运行：")
        say('        python "%s" --dir "%s" --port %d' % (serve_script, result_dir, port))
        return 4

    _write_view_state({
        "port": port,
        "dir": result_dir,
        "started": datetime.now().isoformat(timespec="seconds"),
    })
    url = "http://127.0.0.1:%d/" % port
    say("[info] 本地钢琴卷帘：%s" % url)
    if health.get("title"):
        say("[info] 歌曲：%s" % health["title"])
    say("[info] 音频与音符只在本机回环地址提供，不上传。")
    say("[shiyin] VIEW_URL=%s" % url)
    if not args.no_open:
        try:
            webbrowser.open(url)
            say("[info] 已用默认浏览器打开（关闭服务：shiyin view --stop）")
        except Exception as exc:  # noqa: BLE001
            say("[warn] 自动打开失败（%s），请手动访问上面的链接" % exc)
    return 0


def cmd_show(args):
    path = os.path.abspath(args.path)
    if os.path.isdir(path):
        path = os.path.join(path, "analysis.json")
    if not os.path.exists(path):
        say("[error] 找不到分析结果：%s" % path)
        return 2
    with open(path, "r", encoding="utf-8") as handle:
        analysis = json.load(handle)

    source = analysis.get("source") or {}
    key = analysis.get("key") or {}
    tempo = analysis.get("tempo") or {}
    stats = analysis.get("chord_stats") or {}
    try:
        from chordsheet import format_time
        duration_text = format_time(source.get("duration") or 0)
    except Exception:  # noqa: BLE001
        duration_text = str(source.get("duration"))
    say("文件   %s" % source.get("path"))
    say("标题   %s" % (source.get("title") or source.get("filename")))
    say("时长   %s" % duration_text)
    say("调性   %s（%s）" % (key.get("display"), key.get("relative")))
    say("速度   %s BPM · %s" % (tempo.get("bpm"), tempo.get("time_signature")))
    say("和弦   %s" % ("、".join(stats.get("unique") or []) or "-"))
    say("段落   %s" % " / ".join(section.get("en", "") for section in analysis.get("sections") or []))
    say("引擎   节拍 %s · 和弦 %s" % (
        (analysis.get("engine") or {}).get("beats"),
        (analysis.get("engine") or {}).get("chords")))
    say("报告   %s" % os.path.join(os.path.dirname(path), "report.md"))
    return 0


def cmd_list(args):
    config = load_config()
    root = config.get("output_root") or ""
    if not root or not os.path.isdir(root):
        say("[info] 还没有分析记录：%s" % root)
        return 1
    entries = []
    for name in os.listdir(root):
        candidate = os.path.join(root, name, "analysis.json")
        if os.path.exists(candidate):
            with open(candidate, "r", encoding="utf-8") as handle:
                analysis = json.load(handle)
            entries.append((os.path.getmtime(candidate), candidate, analysis))
    if not entries:
        say("[info] 还没有分析记录：%s" % root)
        return 1
    entries.sort(reverse=True)
    for mtime, candidate, analysis in entries[: args.limit]:
        key = analysis.get("key") or {}
        tempo = analysis.get("tempo") or {}
        source = analysis.get("source") or {}
        say("[%s] %s ｜ %s ｜ %s BPM" % (
            datetime.fromtimestamp(mtime).strftime("%m-%d %H:%M"),
            source.get("title") or os.path.basename(os.path.dirname(candidate)),
            key.get("display") or "-",
            tempo.get("bpm") or "-"))
        say("          %s" % os.path.dirname(candidate))
    return 0


def cmd_config(args):
    config = load_config()
    if args.init:
        save_config(config)
        say("[info] 已写入配置：%s" % CONFIG_PATH)
    if args.set:
        for pair in args.set:
            if "=" not in pair:
                say("[warn] 忽略（不是 key=value）：%s" % pair)
                continue
            key, value = pair.split("=", 1)
            key = key.strip()
            value = value.strip()
            if key in ("library_roots", "feature") and "," in value:
                config[key] = [item.strip() for item in value.split(",") if item.strip()]
            elif key in ("fast",):
                config[key] = value.lower() in ("1", "true", "yes", "on")
            elif key in ("max_seconds",):
                config[key] = int(value)
            else:
                config[key] = value
        save_config(config)
        say("[info] 已更新配置：%s" % CONFIG_PATH)
    say(json.dumps(config, ensure_ascii=False, indent=2))
    return 0


DOCTOR_MODULES = (
    "import json, importlib, importlib.util\n"
    "mods = ['numpy','librosa','scipy','torch','madmom','pydub']\n"
    "out = {}\n"
    "for name in mods:\n"
    "    try:\n"
    "        module = importlib.import_module(name)\n"
    "        out[name] = getattr(module, '__version__', '?')\n"
    "    except Exception:\n"
    "        out[name] = None\n"
    "try:\n"
    "    out['basic_pitch'] = '已安装' if importlib.util.find_spec('basic_pitch') else None\n"
    "except Exception:\n"
    "    out['basic_pitch'] = None\n"
    "print(json.dumps(out))\n"
)


def cmd_doctor(args):
    config = load_config()
    problems = 0
    say("识音 Skill v%s 自检" % VERSION)
    say("")
    say("配置文件   %s" % (CONFIG_PATH if os.path.exists(CONFIG_PATH) else "（未创建，使用默认值）"))

    python_path = resolve_python(config, probe=not args.no_probe)
    if python_path:
        version = _python_version(python_path)
        say("Python     %s（%s）" % (python_path, version or "版本未知"))
        modules = _check_modules(python_path)
        if modules:
            missing = [name for name, value in modules.items() if value is None]
            for name, value in modules.items():
                shown = "已安装" if value == "?" else (value or "缺失")
                say("  %-11s %s" % (name, shown))
            missing_core = [name for name in missing if name != "basic_pitch"]
            if missing_core:
                problems += 1
                say("  [warn] 缺少：%s（分析会降级或失败）" % "、".join(missing_core))
            if modules.get("basic_pitch") is None:
                say("  [warn] basic_pitch 缺失：音符转写会跳过（pip install \"basic-pitch[tf]\"）")
    else:
        problems += 1
        say("Python     [error] 没有找到带 librosa 的 Python 环境")

    for tool in ("ffmpeg", "ffprobe"):
        import shutil
        found = shutil.which(tool) or ""
        say("%-10s %s" % (tool, found or "[warn] 未在 PATH 中找到（视频抽音轨 / 元信息会受影响）"))
        if not found:
            problems += 0 if tool == "ffprobe" else 1

    project_root = config.get("project_root") or ""
    bundled_model = os.path.join(SKILL_DIR, "models", "Chord-CNN-LSTM")
    if os.path.isdir(bundled_model):
        model_dir = bundled_model
    elif project_root:
        model_dir = os.path.join(project_root, "models", "Chord-CNN-LSTM")
    else:
        model_dir = ""
    say("识音后端   %s" % (project_root or "未配置（可选，仅用于 Madmom 节拍）"))
    say("和弦模型   %s" % (model_dir if model_dir and os.path.isdir(model_dir) else "[warn] 未找到"))

    output_root = config.get("output_root") or ""
    say("输出目录   %s" % output_root)
    try:
        if not os.path.isdir(output_root):
            os.makedirs(output_root)
        probe_path = os.path.join(output_root, ".write-test")
        with open(probe_path, "w", encoding="utf-8") as handle:
            handle.write("ok")
        os.unlink(probe_path)
        say("           可写 ✓")
    except OSError as exc:
        problems += 1
        say("           [error] 不可写：%s" % exc)

    say("曲库目录")
    for root in config.get("library_roots") or []:
        say("  - %s %s" % (root, "✓" if os.path.isdir(root) else "（不存在）"))

    if args.deep and python_path and model_dir and os.path.isdir(model_dir):
        say("")
        say("深度检查：加载 Chord-CNN-LSTM（约 10-30 秒）…")
        code = (
            "import os, sys\n"
            "sys.path.insert(0, %r)\n"
            "os.chdir(%r)\n"
            "sys.path.insert(0, %r)\n"
            "from chord_recognition import chord_recognition\n"
            "print('CHORD_MODEL_OK')\n"
        ) % (project_root or model_dir, model_dir, model_dir)
        try:
            result = subprocess.run([python_path, "-c", code], stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=300)
            output = result.stdout.decode("utf-8", "replace")
            if "CHORD_MODEL_OK" in output:
                say("  和弦模型可加载 ✓")
            else:
                problems += 1
                say("  [error] 和弦模型加载失败：\n%s" % output[-1200:])
        except subprocess.SubprocessError as exc:
            problems += 1
            say("  [error] 深度检查失败：%s" % exc)

    say("")
    if problems:
        say("自检完成：%d 个问题需要处理。" % problems)
        return 1
    say("自检完成：环境正常。")
    return 0


def _python_version(python_path):
    try:
        result = subprocess.run(
            [python_path, "-c", "import sys; print('.'.join(map(str, sys.version_info[:3])))"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
        )
        return result.stdout.decode("utf-8", "replace").strip()
    except (OSError, subprocess.SubprocessError):
        return None


def _check_modules(python_path):
    try:
        result = subprocess.run(
            [python_path, "-c", DOCTOR_MODULES],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
        )
        output = result.stdout.decode("utf-8", "replace").strip()
        if not output:
            return None
        return json.loads(output.splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def cmd_version(args):
    say("shiyin-skill %s" % VERSION)
    return 0


# ---------------------------------------------------------------------------
def build_parser():
    parser = argparse.ArgumentParser(prog="shiyin", description="识音：本地免费歌曲分析")
    parser.add_argument("--version", action="version", version="shiyin-skill %s" % VERSION)
    sub = parser.add_subparsers(dest="command")

    analyze = sub.add_parser("analyze", help="分析一首歌（本地免费版）")
    analyze.add_argument("target", help="音频路径，或歌名关键词（会在曲库里搜）")
    analyze.add_argument("--out", help="输出目录")
    analyze.add_argument("--root", action="append", help="额外曲库目录（可多次）")
    analyze.add_argument("--limit", type=int, default=10)
    analyze.add_argument("--first", action="store_true", help="匹配到多首时直接用第一首")
    analyze.add_argument("--fast", action="store_true", help="跳过 madmom / CNN，速度快但质量降")
    analyze.add_argument("--no-cnn", action="store_true", help="和弦只用 chroma 模板")
    analyze.add_argument("--no-chords", action="store_true")
    analyze.add_argument("--no-notes", action="store_true", help="跳过 Basic Pitch 音符转写")
    analyze.add_argument("--no-loudness", action="store_true")
    analyze.set_defaults(func=cmd_analyze)

    find = sub.add_parser("find", help="在曲库目录里找歌")
    find.add_argument("query")
    find.add_argument("--root", action="append")
    find.add_argument("--limit", type=int, default=10)
    find.add_argument("--json", action="store_true")
    find.set_defaults(func=cmd_find)

    open_cmd = sub.add_parser("open", help="打开识音官网页面")
    open_cmd.add_argument("page", nargs="?", default="site",
                          help="site / separate / main / pricing / midi / sheet / help")
    open_cmd.add_argument("--print-only", action="store_true", help="只打印链接，不打开浏览器")
    open_cmd.set_defaults(func=cmd_open)

    view_cmd = sub.add_parser("view", help="打开本地钢琴卷帘（本机浏览器）")
    view_cmd.add_argument("path", nargs="?", help="分析结果目录（默认最近一次）")
    view_cmd.add_argument("--no-open", action="store_true", help="只打印链接，不打开浏览器")
    view_cmd.add_argument("--stop", action="store_true", help="关闭正在运行的本地卷帘服务")
    view_cmd.set_defaults(func=cmd_view)

    show = sub.add_parser("show", help="查看已有分析")
    show.add_argument("path")
    show.set_defaults(func=cmd_show)

    list_cmd = sub.add_parser("list", help="列出历史分析")
    list_cmd.add_argument("--limit", type=int, default=20)
    list_cmd.set_defaults(func=cmd_list)

    config = sub.add_parser("config", help="查看/修改配置")
    config.add_argument("--init", action="store_true", help="写入默认配置")
    config.add_argument("--set", action="append", help="修改配置，如 --set output_root=D:/out")
    config.set_defaults(func=cmd_config)

    doctor = sub.add_parser("doctor", help="自检运行环境")
    doctor.add_argument("--deep", action="store_true", help="深入检查和弦模型能否加载")
    doctor.add_argument("--no-probe", action="store_true", help="不探测音频依赖")
    doctor.set_defaults(func=cmd_doctor)

    version = sub.add_parser("version", help="显示版本")
    version.set_defaults(func=cmd_version)
    return parser


def main(argv=None):
    setup_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except KeyboardInterrupt:
        say("\n[info] 已中断")
        return 130


if __name__ == "__main__":
    sys.exit(main())
