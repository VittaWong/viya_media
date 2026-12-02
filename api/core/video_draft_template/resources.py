"""剪映草稿模板可随机选择的资源池。"""

from __future__ import annotations

SPEAKERS: list[dict[str, object]] = [
    {
        "label": "01.云健 男声（默认）",
        "voice": "zh-CN-YunjianNeural",
        "gender": "male",
        "style": "energetic",
        "enabled": True,
    },
    {
        "label": "02.晓晓 女声",
        "voice": "zh-CN-XiaoxiaoNeural",
        "gender": "female",
        "style": "warm",
        "enabled": True,
    },
    {
        "label": "03.晓伊 女声",
        "voice": "zh-CN-XiaoyiNeural",
        "gender": "female",
        "style": "sweet",
        "enabled": True,
    },
    {
        "label": "04.云希 男声",
        "voice": "zh-CN-YunxiNeural",
        "gender": "male",
        "style": "sunny",
        "enabled": True,
    },
    {
        "label": "05.云扬 男声（新闻）",
        "voice": "zh-CN-YunyangNeural",
        "gender": "male",
        "style": "news",
        "enabled": True,
    },
    {
        "label": "06.云夏 男声",
        "voice": "zh-CN-YunxiaNeural",
        "gender": "male",
        "style": "youthful",
        "enabled": True,
    },
]

FONTS: list[dict[str, object]] = [
    {"name": "新青年体", "enabled": True},
    {"name": "后现代体", "enabled": True},
    {"name": "抖音体", "enabled": True},
]

INTRO_EFFECTS: list[dict[str, object]] = [
    {"name": "渐显", "enabled": True},
    {"name": "放大", "enabled": True},
    {"name": "缩小", "enabled": True},
    {"name": "向上滑动", "enabled": True},
    {"name": "向下滑动", "enabled": True},
    {"name": "旋转开幕", "enabled": True},
]

TEXT_INTRO_EFFECTS: list[dict[str, object]] = [
    {"name": "渐显", "enabled": True},
    {"name": "放大", "enabled": True},
    {"name": "弹入", "enabled": True},
    {"name": "向上滑动", "enabled": True},
    {"name": "打字机_I", "enabled": True},
    {"name": "逐字显影", "enabled": True},
    {"name": "随机飞入", "enabled": True},
]

BORDER_EFFECTS: list[dict[str, object]] = [
    {"name": "动感荧光", "enabled": True},
    {"name": "简约边框", "enabled": True},
    {"name": "白色边框", "enabled": True},
]

GOLD_EFFECTS: list[dict[str, object]] = [
    {"name": "金粉", "enabled": True},
    {"name": "金粉_II", "enabled": True},
    {"name": "金粉_III", "enabled": True},
    {"name": "金片", "enabled": True},
    {"name": "金粉聚拢", "enabled": True},
    {"name": "金粉闪闪", "enabled": True},
]

TRANSITIONS: list[dict[str, object]] = [
    {"name": "叠化", "enabled": True},
    {"name": "叠加", "enabled": True},
    {"name": "向左", "enabled": True},
    {"name": "向右", "enabled": True},
    {"name": "向上", "enabled": True},
    {"name": "向下", "enabled": True},
]
