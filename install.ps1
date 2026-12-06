# 识音 Skill 安装脚本（Windows PowerShell）
#
#   1. 找到/安装能跑音频分析的 Python（librosa + torch + scipy）
#   2. 可选安装 Basic Pitch（音符转写，TensorFlow 较大）
#   3. 写入 ~/.shiyin/config.json
#   4. 把本仓库链接到 ~/.agents/skills/shiyin
#
# 用法：
#   powershell -ExecutionPolicy Bypass -File install.ps1
#   powershell -ExecutionPolicy Bypass -File install.ps1 -Python "C:\Python311\python.exe" -WithNotes

param(
    [string]$Python = "",
    [string]$SkillLink = "",
    [switch]$NoLink,
    [switch]$SkipDeps,
    [switch]$WithNotes,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$repoDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$shiyinPy = Join-Path $repoDir "scripts\shiyin.py"
$requirements = Join-Path $repoDir "requirements.txt"
$requirementsNotes = Join-Path $repoDir "requirements-notes.txt"

function Write-Step($message) { Write-Host "==> $message" -ForegroundColor Cyan }
function Write-Ok($message) { Write-Host "    $message" -ForegroundColor Green }
function Write-Warn2($message) { Write-Host "    $message" -ForegroundColor Yellow }

function Invoke-PythonCheck {
    param([string]$Exe, [string]$Code)
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "SilentlyContinue"
    try {
        & $Exe -c $Code 2>$null | Out-Null
        return ($LASTEXITCODE -eq 0)
    } finally {
        $ErrorActionPreference = $previous
    }
}

Write-Step "识音 Skill 安装：$repoDir"

# ---------- 1. 选 Python ----------
$candidates = @()
if ($Python) { $candidates += $Python }
if ($env:SHIYIN_PYTHON) { $candidates += $env:SHIYIN_PYTHON }

$configPath = Join-Path $env:USERPROFILE ".shiyin\config.json"
if (Test-Path $configPath) {
    try {
        $saved = Get-Content $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($saved.python) { $candidates += $saved.python }
    } catch { }
}
$pythonTxt = Join-Path $env:USERPROFILE ".shiyin\python.txt"
if (Test-Path $pythonTxt) {
    $savedPython = (Get-Content $pythonTxt -TotalCount 1).Trim()
    if ($savedPython) { $candidates += $savedPython }
}

$candidates += @(
    (Join-Path $env:USERPROFILE "anaconda3\envs\python311\python.exe"),
    (Join-Path $env:USERPROFILE "miniconda3\envs\python311\python.exe"),
    (Join-Path $env:USERPROFILE "anaconda3\python.exe"),
    (Join-Path $env:USERPROFILE "miniconda3\python.exe"),
    "C:\ProgramData\anaconda3\envs\python311\python.exe",
    "C:\ProgramData\anaconda3\python.exe"
)

$pythonExe = $null
foreach ($candidate in $candidates) {
    if ($candidate -and (Test-Path $candidate)) {
        $pythonExe = $candidate
        break
    }
}
if (-not $pythonExe) {
    $onPath = Get-Command python -ErrorAction SilentlyContinue
    if ($onPath) { $pythonExe = $onPath.Source }
}
if (-not $pythonExe) {
    throw "没有找到 Python。请安装 Python 3.10/3.11，或用 -Python 指定解释器。"
}
Write-Ok "Python: $pythonExe"

# ---------- 2. 依赖 ----------
Write-Step "检查音频依赖"
$coreOk = Invoke-PythonCheck -Exe $pythonExe -Code "import numpy, librosa, scipy, torch, pydub"
if (-not $coreOk) {
    if ($SkipDeps) {
        throw "缺少 numpy/librosa/scipy/torch/pydub。先运行：`"$pythonExe`" -m pip install -r `"$requirements`""
    }
    Write-Step "安装 Python 依赖（torch 较大，请耐心等待）"
    & $pythonExe -m pip install -r $requirements
    if ($LASTEXITCODE -ne 0) { throw "依赖安装失败，请检查网络后重试。" }
    $coreOk = Invoke-PythonCheck -Exe $pythonExe -Code "import numpy, librosa, scipy, torch, pydub"
    if (-not $coreOk) { throw "依赖安装后仍无法导入，请手动检查。" }
}
Write-Ok "librosa / torch / scipy / pydub 就绪"

$notesOk = Invoke-PythonCheck -Exe $pythonExe -Code "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('basic_pitch') else 1)"
if ($notesOk) {
    Write-Ok "basic_pitch 已安装（音符转写可用）"
} elseif ($WithNotes) {
    Write-Step "安装 Basic Pitch（TensorFlow，约 600 MB）"
    & $pythonExe -m pip install -r $requirementsNotes
    if ($LASTEXITCODE -ne 0) { Write-Warn2 "Basic Pitch 安装失败；其余功能不受影响。" }
} else {
    Write-Warn2 "未安装 basic_pitch：音符转写会跳过。需要时加 -WithNotes，或："
    Write-Warn2 "  `"$pythonExe`" -m pip install -r `"$requirementsNotes`""
}

# ---------- 3. 配置 ----------
Write-Step "写入配置"
& $pythonExe $shiyinPy config --init --set "python=$pythonExe" | Out-Null
& $pythonExe $shiyinPy config | Out-Host

# ---------- 4. 链接 ----------
if (-not $NoLink) {
    if (-not $SkillLink) {
        $SkillLink = Join-Path $env:USERPROFILE ".agents\skills\shiyin"
    }
    Write-Step "链接到技能目录：$SkillLink"
    $parent = Split-Path -Parent $SkillLink
    if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Path $parent | Out-Null }

    if (Test-Path $SkillLink) {
        $item = Get-Item $SkillLink -Force
        $isLink = $item.Attributes -band [IO.FileAttributes]::ReparsePoint
        if ($isLink) {
            $target = (Get-Item $SkillLink -Force).Target
            if ($target -and ((Resolve-Path $target).Path -eq (Resolve-Path $repoDir).Path)) {
                Write-Ok "链接已存在且指向本目录，跳过"
            } else {
                throw "技能目录已存在（链接到 $target），为避免误删，请先手动处理：$SkillLink"
            }
        } else {
            throw "技能目录已存在且不是链接，为避免覆盖，请先手动处理：$SkillLink"
        }
    } else {
        New-Item -ItemType Junction -Path $SkillLink -Target $repoDir | Out-Null
        Write-Ok "已创建目录联接（Junction）"
    }
}

# ---------- 5. 自检 ----------
Write-Step "自检"
& $pythonExe $shiyinPy doctor
if ($LASTEXITCODE -ne 0) {
    Write-Warn2 "自检有问题，先修完再用（不影响安装）"
}

Write-Host ""
Write-Host "安装完成。用法：" -ForegroundColor Cyan
Write-Host "  & `"$repoDir\bin\shiyin.cmd`" analyze `"C:\Music\某首歌.mp3`""
Write-Host "  & `"$repoDir\bin\shiyin.cmd`" view `"结果目录`""
Write-Host "  & `"$repoDir\bin\shiyin.cmd`" open separate"
if (-not $NoLink) {
    Write-Host "AI 侧：新会话里应能看到 shiyin 这个 Skill（技能目录 $SkillLink）"
}
