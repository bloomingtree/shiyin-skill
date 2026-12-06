# 识音 Skill（shiyin-skill）

把「识音」的扒歌/分析能力做成一个可安装的 Agent Skill：**告诉 AI 歌在哪，它自己找歌、本地跑分析、在本机打开钢琴卷帘、用中文给你讲。**

- 免费、本地：调性、BPM/拍号、和弦进行、段落结构、响度、频谱、变调夹谱、Basic Pitch 音符转写、本地钢琴卷帘。
- 不上传音频、不消耗识音额度；只有打开官网链接时才会联网。
- 付费能力（四轨分离、分轨后的逐轨音符、MIDI、乐谱、变速跟练）**只保留官网入口**。

![本地钢琴卷帘](docs/preview.png)

## 功能

| 能力 | 说明 |
|---|---|
| 调性 / BPM / 拍号 / 节拍网格 | Krumhansl-Schmuckler + Madmom（可选）/ librosa |
| 和弦进行 / 逐小节和弦谱 | 内置 Chord-CNN-LSTM（MIT，5 折模型 + XHMM 解码） |
| 段落结构 / 反复进行 | chroma + MFCC + 能量聚类（标签是推断） |
| 响度 / 频谱 / 调音偏差 | BS.1770 近似 + librosa |
| 变调夹推荐 / 移调谱 | 只按开放和弦调推荐 |
| 混合音轨音符转写 | Basic Pitch（可选安装），未分轨 |
| 本地钢琴卷帘 | 段落/和弦/波形/卷帘/键盘试听，付费入口跳官网 |

## 安装

### 前提

- Python **3.10 / 3.11**
- `ffmpeg` / `ffprobe` 在 PATH（视频抽音轨、元信息）
- 音符转写需要额外的 TensorFlow（约 600 MB，可选）

### Windows

```powershell
# 1) 克隆到技能目录（或任意目录）
git clone https://github.com/bloomingtree/shiyin-skill.git "$env:USERPROFILE\.agents\skills\shiyin"
cd "$env:USERPROFILE\.agents\skills\shiyin"

# 2) 安装依赖 + 写配置 + 自检（已在该目录，不需要再建链接）
powershell -ExecutionPolicy Bypass -File install.ps1 -NoLink

# 3) 可选：安装 Basic Pitch 音符转写（很大）
powershell -ExecutionPolicy Bypass -File install.ps1 -NoLink -WithNotes
```

不想自己装依赖，也可以先：

```powershell
python -m pip install -r requirements.txt
python -m pip install -r requirements-notes.txt   # 可选
```

### macOS / Linux

```bash
git clone https://github.com/bloomingtree/shiyin-skill.git ~/.agents/skills/shiyin
cd ~/.agents/skills/shiyin
./install.sh
```

`install.sh` 会找带 `librosa` 的 Python、写 `~/.shiyin/config.json`、建 `~/.agents/skills/shiyin` 软链接并自检。

### 可选：更强的节拍检测

默认用 librosa 的节拍跟踪。若你已装 `madmom`，把 `SHIYIN_PROJECT_ROOT` 指向含 `beat_detector.py` 的目录即可启用 Madmom DBN（不是必需）。

## 用法

```powershell
$shiyin = "$env:USERPROFILE\.agents\skills\shiyin\bin\shiyin.cmd"

& $shiyin find "大约在冬季"                 # 在曲库里找歌
& $shiyin analyze "C:\Music\某首歌.mp3"      # 本地分析（含音符，若装了 Basic Pitch）
& $shiyin analyze "某首歌"                   # 只给歌名也行
& $shiyin analyze "C:\a.mp4"                # 视频自动抽音轨
& $shiyin analyze "C:\a.mp3" --fast         # 快速版（质量下降）
& $shiyin view "分析结果目录"                 # 本机浏览器打开钢琴卷帘
& $shiyin view                              # 打开最近一次分析
& $shiyin view --stop                       # 关掉本地服务
& $shiyin open separate                     # 打开识音四轨分离页
& $shiyin doctor                            # 自检
```

macOS / Linux 用 `~/.agents/skills/shiyin/bin/shiyin`。

分析输出（默认 `~/Music/识音分析/<歌名>-<时间>/`）：

| 文件 | 内容 |
|---|---|
| `analysis.json` | 调性/节拍/和弦/段落/响度/音色/音符/变调夹/波形 |
| `report.md` | 中文分析报告，含分段和弦谱与音符统计 |
| `chords.md` | 纯和弦谱，适合打印/夹在谱架 |
| `chords.csv` | 逐小节和弦 + 罗马级数 |

## 本地钢琴卷帘

`shiyin view` 启动一个只监听 `127.0.0.1` 的小服务（自动挑空闲端口），并打开浏览器：

- 段落条 / 和弦条（按根音配色）/ 波形 / 时间刻度
- 钢琴卷帘：小节与拍网格、左侧琴键、播放头、缩放、跟随、滚轮换音区
- 底部键盘：点键试听，播放时高亮当前音
- 右侧：当前段落/和弦、音符统计、官网付费入口
- 音频走本地 `/audio`，支持 Range，可拖动进度
- 服务是独立进程，命令结束不会关；闲置 6 小时自动退出；`view --stop` 手动关

## 隐私

- 分析全程在本机完成，不上传音频、不保存到云端。
- 卷帘服务只绑定 `127.0.0.1`，不对外网开放。
- 只有点击界面上的官网链接时才会访问 `shiyin.notalabs.cn`。
- 不读取、不保存任何识音账号或 Token。

## 免费 / 付费边界

| 能力 | 本地免费 | 付费入口 |
|---|---|---|
| 调性、BPM、拍号、节拍网格 | ✅ | — |
| 和弦、段落、响度、频谱、变调夹 | ✅ | — |
| 混合音轨音符 + 本地钢琴卷帘 | ✅ | — |
| 四轨分离 | ❌ | https://shiyin.notalabs.cn/separate |
| 分轨后的逐轨音符 | ❌ | https://shiyin.notalabs.cn/ |
| MIDI 导出 | ❌ | https://shiyin.notalabs.cn/pricing |
| 乐谱 / MusicXML | ❌ | https://shiyin.notalabs.cn/audio-to-sheet-music |

## 实现

- `scripts/analyze_song.py`：主流水线（节拍 → 调性/段落 → 和弦 → 音符 → 响度/频谱）。
- `scripts/theory_engines.py`：节拍/调性/段落/响度/音色/波形。
- `models/Chord-CNN-LSTM/`：内置和弦模型（MIT，Music X Lab）。
- `scripts/notes_engine.py`：Basic Pitch 音符转写（可选）。
- `viewer/`：本地钢琴卷帘（原生 HTML/CSS/JS，无构建步骤）。
- `scripts/serve_view.py`：本地静态服务 + Range 音频。

## 限制

- 段落标签是启发式推断；爵士、转调、复杂编配下和弦可能出错。
- 音符是混合音轨转写，鼓点和混响会带来伪音符，无法区分乐器。
- 4 分钟左右的歌约 60–100 秒；长音频更慢。
- 没有变速跟练、节拍器、分轨试听——这些在网页端。

## 开发 / 测试

```bash
python -m unittest discover -s tests -v
python scripts/analyze_song.py --audio "/path/to/song.mp3" --out ".tmp-out"
python scripts/serve_view.py --dir ".tmp-out" --port 8765
```

## 第三方与许可

- 本仓库代码：MIT（见 `LICENSE`）。
- `models/Chord-CNN-LSTM`：MIT，Copyright (c) 2023 Music X Lab，见该目录 `LICENSE`。
- Basic Pitch：Apache-2.0（Spotify），通过 pip 安装，不随仓库分发。
- 「识音 / Know Note」名称、官网与云端服务归项目作者所有，MIT 许可不包含商标授权。
