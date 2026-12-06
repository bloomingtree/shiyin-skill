"""识音云端（付费）能力接口占位。

免费能力已经在本地实现（调性/BPM/和弦/段落/响度/频谱），
这里只定义「将来要接云端时」的函数签名和返回契约，**不发起任何网络请求**。

设计约束：
- 不读取、不保存用户的识音账号密码；
- 不绕过配额与付费墙；
- 拿不到权限时抛 PaidFeatureUnavailable，并给出官网入口。

详细契约见 reference/付费能力与云端接口.md。
"""

SITE = "https://shiyin.notalabs.cn"

PAGES = {
    "upload": SITE + "/",
    "main": SITE + "/main",
    "stems": SITE + "/separate",
    "midi": SITE + "/pricing",
    "sheet": SITE + "/audio-to-sheet-music",
    "pricing": SITE + "/pricing",
}


class PaidFeatureUnavailable(RuntimeError):
    """付费能力未接入：本 Skill 只保留入口，不实现调用。"""

    def __init__(self, feature, page="pricing"):
        self.feature = feature
        self.url = PAGES.get(page, SITE)
        super().__init__(
            "「%s」是识音付费能力，本地 Skill 不实现。请到 %s 使用。" % (feature, self.url)
        )


def open_paid_page(feature):
    """返回能力对应的官网 URL（不打开浏览器）。"""
    return PAGES.get(feature, SITE)


def analyze_full(audio_path, token=None, mode="full"):
    """云端完整分析（分轨 + 音符 + 和弦 + 节拍）。

    契约（将来实现时）：
        POST {SITE}/api/songs            multipart 上传，启动异步分析
        GET  {SITE}/api/analysis/{id}/progress
        GET  {SITE}/api/songs/{id}       取 analysis_data

    返回：与识音 `analysis_data` 同构的 dict（tracks/beats/chords/key/sections/stems_audio）。
    云端按账号额度计费，具体以官网定价页为准。
    """
    raise PaidFeatureUnavailable("完整分析（分轨+音符）", "upload")


def separate_stems(audio_path, token=None):
    """四轨分离（vocals/drums/bass/other）。"""
    raise PaidFeatureUnavailable("四轨分离", "stems")


def export_midi(song_id, token=None):
    """导出 MIDI。识音侧要求当前套餐具备 midi_export 权限（专业版）。"""
    raise PaidFeatureUnavailable("MIDI 导出", "midi")


def generate_sheet(song_id, token=None):
    """生成乐谱 / MusicXML。"""
    raise PaidFeatureUnavailable("乐谱生成", "sheet")


def quota(token=None):
    """查询云端时长余额。未实现。"""
    raise PaidFeatureUnavailable("云端额度查询", "pricing")
