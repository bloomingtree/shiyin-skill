---
name: shiyin-skill
description: 识音（拾音）本地免费歌曲分析。用户给音频/视频路径或歌名，自动找歌并分析调性、BPM/拍号、和弦进行、段落结构、响度与音色，用 Basic Pitch 转写音符，并在本机浏览器打开钢琴卷帘试听；分轨、逐轨音符、MIDI、乐谱等付费能力只给官网入口。当用户说"分析这首歌""扒一下这首歌""这歌什么调/多快/什么和弦""识音/拾音/钢琴卷帘""帮我扒歌"时使用。
---

# 识音（shiyin-skill）

**分工：脚本负责信号处理与界面，你负责音乐解读。** 不要自己写 librosa/ffmpeg 分析代码，也不要绕过这里的命令。

- 技能目录（安装后）：`~/.agents/skills/shiyin`（Windows：`%USERPROFILE%\.agents\skills\shiyin`）
- 入口：`bin\shiyin.cmd`（Windows）或 `bin/shiyin`（macOS/Linux），在 PowerShell 里用 `& "路径\bin\shiyin.cmd" ...`

## 一、触发场景

用户表达以下意图时使用：

- 分析一首歌 / 扒这首歌 / 这歌什么调、多快、什么和弦、什么结构
- 想听旋律、看钢琴卷帘、看音符落在哪里、试听某一小段
- 给了一个 mp3/wav/flac/m4a 路径，或一段 mv/mp4，或只说歌名
- 想给歌曲配和弦、找变调夹、判断难度、总结风格与编曲
- 提到"识音""拾音""pitch"且语境是分析歌曲

不适用：要四轨分离/分轨后的逐轨音符/MIDI/乐谱（付费，见第五节）、要生成音乐、要下载歌曲。

## 二、标准流程

### 1. 定位歌曲

- 用户给了**存在的文件路径** → 直接用。
- 只给歌名 → 先找：
  ```powershell
  & "$env:USERPROFILE\.agents\skills\shiyin\bin\shiyin.cmd" find "歌名关键词"
  ```
  唯一匹配就直接分析；多首把候选列给用户选；没找到就让用户给完整路径，或用 `--root "D:\某目录"` 追加曲库。

### 2. 运行分析

```powershell
& "$env:USERPROFILE\.agents\skills\shiyin\bin\shiyin.cmd" analyze "D:\Music\某首歌.mp3"
```

- 默认输出到 `~/Music/识音分析/<歌名>-<时间>/`，也可 `--out "目录"` 指定。
- 3–5 分钟的歌约 **60–100 秒**（装了 madmom 时节拍最慢；没装则用 librosa，通常更快），先告诉用户在跑。
- 赶时间可加 `--fast`：跳过 Madmom 和和弦 CNN（约 20 秒），但 BPM/和弦准确度下降，**必须提前说明**。
- 视频文件（mp4/mkv/mov/webm）会自动用 ffmpeg 抽音轨。
- 只想重跑音符、不要其他：`--no-chords --no-loudness`。

### 3. 打开本地钢琴卷帘（强烈推荐）

```powershell
& "$env:USERPROFILE\.agents\skills\shiyin\bin\shiyin.cmd" view "结果目录"
```

- 只监听 `127.0.0.1`，自动找空闲端口，**不经过任何外网**；命令会顺手打开默认浏览器。
- 界面：段落条 / 和弦条 / 波形 / 钢琴卷帘 / 底部键盘试听 / 右侧当前段落与和弦 / 官网付费入口。
- 再次执行 `view` 会复用已开着的服务；换结果目录会自动切。
- 关掉服务：`shiyin.cmd view --stop`（闲置 6 小时也会自动退出）。
- 不传路径时打开**最近一次**分析。
- 用户说"界面打不开"时先 `view --stop` 再 `view`；浏览器打不开就只把 `VIEW_URL` 给用户。

### 4. 读结果

分析完成后终端会打印摘要，同时生成：

| 文件 | 用途 |
|---|---|
| `analysis.json` | 结构化结果，你写解读时以它为准 |
| `report.md` | 已排版好的中文报告，可直接给用户 |
| `chords.md` | 分段和弦谱（含变调夹版） |
| `chords.csv` | 逐小节和弦，可导入表格 |

`analysis.json` 关键字段：

- `key`：`display`（如 "F# 小调"）、`relative`、`confidence`、`evidence.note`（调性歧义）
- `tempo`：`bpm`、`time_signature`、`stability.stability`
- `chords[]`：`start/end/display/roman`
- `tracks.mix.notes[]`：Basic Pitch 音符 `{pitch, onset, offset, velocity}`（混合音轨，未分轨）
- `notes_meta`：`count`、`pitch_min/max`、`density`（个/秒）、`polyphony`、`pitch_classes`
- `sections[]`：`label`、`start`、`end`、`progression`、`chart`
- `capo`：`capo`、`shape_key`、`note`、`chart`
- `loudness` / `timbre` / `waveform`
- `engine.chords`：`chord-cnn-lstm` 或 `chroma-template`（后者准确度低）
- `warnings[]`：任何降级/异常

### 5. 用中文讲给用户

按这个结构写，**不要直接贴 JSON、也不要罗列 1800 个音符**：

1. **一句话结论**：调性、速度、拍号、时长、段落数、音符数。
2. **段落结构**：时间轴 + 每段主要和弦。
3. **核心和弦进行**：每段给 4–8 个；有 `loops` 就点出反复进行。
4. **旋律/音符特征**：音域、密度、复音、音级分布；告诉用户在卷帘里能看到什么。
5. **怎么弹/怎么练**：变调夹、难点和弦、建议练习速度（原速 60–70%）。
6. **声音与制作特征**：引用 LUFS、频段占比等数字，再给克制的解读。
7. **明确标注**：哪些是模型识别结果，哪些是你的推断。

示例开头：

> 《大约在冬季》· F# 小调 · 130.4 BPM · 4/4 · 3:22
> 结构：前奏 → 主歌 → 副歌 → 主歌 → 副歌 → 尾奏；核心进行 A–C#m–D–E。
> 1832 个音符，音域 E1–G6；变调夹夹 2 品，按 Em 指法最好弹。

## 三、找歌命令

```powershell
& "...\bin\shiyin.cmd" find "关键词"            # 搜索曲库
& "...\bin\shiyin.cmd" find "关键词" --json     # 机器可读
& "...\bin\shiyin.cmd" find "关键词" --root "D:\Music"
```

曲库目录在 `~/.shiyin/config.json` 的 `library_roots`，默认是 音乐 / 下载 / 桌面 / 项目测试音频。

## 四、本地钢琴卷帘

- 数据全部来自本地 `analysis.json`，音频由本地服务经 `/audio` 提供（支持拖动进度）。
- 界面是识音工作台的本地复刻：段落条、和弦条、波形、钢琴卷帘、键盘试听、右侧段落/和弦/统计。
- 付费功能在界面里都有入口：四轨分离、MIDI、乐谱、升级专业版（新标签打开官网）。
- 服务是独立进程，不会因为命令结束而关闭；用户随时可以再打开同一个链接。
- 不要把 `127.0.0.1` 链接发给别人（只在本机有效）。

## 五、免费与付费的边界（必须遵守）

| 能力 | 本地免费版 | 说明 |
|---|---|---|
| 调性、BPM、拍号、节拍网格 | ✅ | Krumhansl + Madmom（可选）/ librosa |
| 和弦进行、逐小节和弦谱 | ✅ | Chord-CNN-LSTM |
| 段落结构、反复进行 | ✅ | chroma+MFCC+能量聚类，标签是推断 |
| 响度 LUFS、频谱、调音偏差 | ✅ | BS.1770 近似 + librosa |
| 变调夹与移调谱 | ✅ | 吉他/尤克里里友好 |
| 混合音轨音符 + 钢琴卷帘试听 | ✅ | Basic Pitch，**未分轨**，鼓点可能带伪音符 |
| 四轨分离（人声/鼓/贝斯/其他） | ❌ 只给入口 | 识音云端 |
| 分轨后的逐轨音符 | ❌ 只给入口 | 更干净，需云端分离 |
| MIDI 导出 | ❌ 只给入口 | 专业版 |
| 乐谱 / MusicXML | ❌ 只给入口 | 识音云端 |
| 变速跟练、节拍器 | ❌ 只给入口 | 网页端 |

**本地分析不上传音频、不消耗识音额度、不限次数。** 付费能力只保留入口，不实现、不绕过。

### 用户要付费能力时

1. 说明这是什么、在哪用（一句话），别只丢链接。
2. 主动提出打开对应页面：
   ```powershell
   & "...\bin\shiyin.cmd" open separate   # 四轨分离
   & "...\bin\shiyin.cmd" open midi       # MIDI（专业版）
   & "...\bin\shiyin.cmd" open sheet      # 音频转乐谱
   & "...\bin\shiyin.cmd" open pricing    # 套餐与定价
   ```
   打开浏览器前先问一句"要我现在打开吗？"；用户已明确要求就直接开。
3. 不要用爬虫、破解、共享账号等方式"免费拿到"付费结果。
4. 不要把用户音频上传到任何第三方网站。

## 六、查看历史与已有结果

```powershell
& "...\bin\shiyin.cmd" list                 # 最近的分析
& "...\bin\shiyin.cmd" show "结果目录"       # 只看摘要
```

用户问"上次那首歌呢"，先 `list`，再 `show` 或直接读 `report.md`。

## 七、诚实与边界

- **段落标签是启发式推断**（前奏/主歌/副歌…），不是人工标注；不确定就写"推断"。
- **和弦可能出错**，爵士、转调、复杂编配尤其明显；提醒用户对照原曲试听。
- **调性可能关系大小调搞反**：看 `key.evidence.note`，有就照实说。
- **音符是混合音轨转写**：没有分轨，鼓/混响/多人声会产生伪音符；不要说"这是钢琴轨/贝斯轨"。
- `engine.chords == "chroma-template"` 表示 CNN 没跑起来，要明确说"和弦为降级结果"。
- 没有的信息（分轨、鼓点分类、乐谱）**不要编**；需要就引导到付费页面。
- 音频超过 10 分钟会很慢；超过 30 分钟建议先截一段。
- 结果只用于学习研究，不承诺商用准确性。

## 八、排障

```powershell
& "...\bin\shiyin.cmd" doctor          # 检查 Python / ffmpeg / 模型 / Basic Pitch
& "...\bin\shiyin.cmd" doctor --deep   # 再检查和弦模型能否加载（10–30 秒）
```

| 现象 | 处理 |
|---|---|
| `找不到带 librosa 的 Python` | 运行 `install.ps1`（Windows）/ `install.sh`，或 `config --set python=...` |
| `和弦模型加载失败` | 确认技能目录里有 `models/Chord-CNN-LSTM`，且已装 `torch` / `pydub`；重跑安装脚本 |
| `音符转写失败 / basic_pitch 未安装` | `pip install basic-pitch[tf]`；或 `--no-notes` 先跑其他 |
| 没有 ffmpeg | 视频抽音轨、元信息受影响 |
| 找不到歌 | 让用户给完整路径，或 `--root` 指定目录 |
| 卷帘打不开 | `view --stop` 后重开；或看 `VIEW_URL` 手动访问 |

## 九、不要做的事

- 不要自己写 Python/ffmpeg 命令替代 `analyze`。
- 不要改 `analysis.json` 的字段名或结构。
- 不要把整个 JSON/报告原文倒给用户，先消化成音乐语言。
- 不要把混合音轨的音符说成"分轨结果"。
- 不要在用户没要求时打开外部官网（本地卷帘除外，它是分析流程的一部分）。
- 不要把 `report.md` 里的"机器推断"当成确定事实复述。
