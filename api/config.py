"""应用全局配置。"""

from __future__ import annotations

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
API_DIR = BASE_DIR / "api"
WEB_DIR = BASE_DIR / "web"
FONTS_DIR = WEB_DIR / "fonts"
MODELS_DIR = BASE_DIR / "models"

APP_NAME = "Viya 批量创作"
APP_VERSION = "0.4.0"

# 调试模式：在控制台打印更详细的本地服务日志。
# 发布或日常使用时保持 False；修改后重新启动应用生效。
DEBUG_MODE = True

# 本地 HTTP 服务（启动.bat / python -m api 打开浏览器访问）
WEB_API_HOST = "127.0.0.1"
WEB_API_PORT = 8787
WEB_API_BASE = f"http://{WEB_API_HOST}:{WEB_API_PORT}/api"

# 本地数据目录与内容数据库。旧 catalog_config.json 仅用于一次性迁进 config。
DATA_DIR = BASE_DIR / "data"
CATALOG_CONFIG_FILE = API_DIR / "catalog_config.json"
VIYA_MEDIA_DB_FILE = DATA_DIR / "viya_media.db"
VIYA_AI_DRAW_DB_FILE = DATA_DIR / "viya_ai_draw.db"
SCHEMA_SQL_FILE = DATA_DIR / "viya_media.sql"

# ACE-Step 启动器、运行环境与 checkpoints 均位于 models/Ace-Step1.5。
# DiT 使用 XL-SFT（CFG、官方建议 50 步）；5Hz LM 仍用主包自带的 1.7B。
ACESTEP_API_URL = "http://127.0.0.1:8001"
ACESTEP_DIT_MODEL = "acestep-v15-xl-sft"
ACESTEP_LM_MODEL = "acestep-5Hz-lm-1.7B"
ACESTEP_START_COMMAND = (
    "uv run acestep --enable-api --init_service true --port 8001 "
    f"--server-name 127.0.0.1 --config_path {ACESTEP_DIT_MODEL} "
    f"--lm_model_path {ACESTEP_LM_MODEL} --language zh"
)
ACESTEP_RUNTIME_DIR = MODELS_DIR / "Ace-Step1.5"
ACESTEP_CHECKPOINTS_DIR = ACESTEP_RUNTIME_DIR / "checkpoints"

# 调试期间保留配音及其分段临时文件，便于排查音频生成、时长和拼接问题。
# 排查完成后可改为 False，恢复任务结束自动清理。
KEEP_TEMP_AUDIO_FILES = False

LOCAL_TTS_CONFIG: dict[str, object] = {
    "enabled": True,
    "mode": "cosyvoice2",
    "device": "auto",
    "compile": False,
    "source": "custom",
    "custom_path": MODELS_DIR / "chattts",
    "base_url": "http://127.0.0.1:9880",
    "timeout": 180,
    "model": "tts-1",
    "voice": "中文女",
    "speaker_map": {},
    "ref_audio": "",
    "prompt_text": "希望你以后能够做的比我还好呦。",
    "prompt_lang": "zh",
    "text_lang": "zh",
    "generic_path": "/tts",
    "generic_json": '{"text":"{text}","speaker":"{voice}"}',
    "api_key": "",
    "extra_headers": {},
    "cosy_api_mode": "sft",
    "cosy_instruct": "用平静、自然的语气朗读。",
    "cosy_sample_rate": 24000,
}


WORKSPACE_VIDEO = "video"
WORKSPACE_VIDEO_DRAFT = "videoDraft"
WORKSPACE_IMAGE = "image"
WORKSPACE_MUSIC = "music"
WORKSPACE_COPYWRITING = "copywriting"
WORKSPACE_SETTING = "setting"

KEY_VIDEO_TEXT_DIR = "video_text_dir"
KEY_VIDEO_DIR = "video_dir"
KEY_MUSIC_DIR = "music_dir"
KEY_IMAGE_DIR = "image_dir"
KEY_VIDEO_IMAGE_DIR = "video_image_dir"
KEY_MUSIC_TEXT_DIR = "music_text_dir"
KEY_VIDEO_EXPORT_DIR = "video_export_dir"
KEY_IMAGE_EXPORT_DIR = "image_export_dir"
KEY_MUSIC_EXPORT_DIR = "music_export_dir"
KEY_DRAFT_DIR = "draft_dir"
KEY_PUBLISH_DIR = "publish_dir"

CATALOG_DIR_LABELS: dict[str, str] = {
    KEY_VIDEO_TEXT_DIR: "文案目录",
    KEY_VIDEO_DIR: "视频目录",
    KEY_MUSIC_DIR: "音乐目录",
    KEY_IMAGE_DIR: "图片目录",
    KEY_VIDEO_IMAGE_DIR: "视频图片目录",
    KEY_MUSIC_TEXT_DIR: "歌词目录",
    KEY_VIDEO_EXPORT_DIR: "视频导出目录",
    KEY_IMAGE_EXPORT_DIR: "图片导出目录",
    KEY_MUSIC_EXPORT_DIR: "音乐导出目录",
    KEY_DRAFT_DIR: "剪映草稿目录",
    KEY_PUBLISH_DIR: "发布目录",
}

LEGACY_CATALOG_KEY_ALIASES: dict[str, str] = {
    "文案目录": KEY_VIDEO_TEXT_DIR,
    "视频目录": KEY_VIDEO_DIR,
    "音乐目录": KEY_MUSIC_DIR,
    "图片目录": KEY_IMAGE_DIR,
    "视频图片目录": KEY_VIDEO_IMAGE_DIR,
    "歌词目录": KEY_MUSIC_TEXT_DIR,
    "视频导出目录": KEY_VIDEO_EXPORT_DIR,
    "图片导出目录": KEY_IMAGE_EXPORT_DIR,
    "音乐导出目录": KEY_MUSIC_EXPORT_DIR,
    "剪映草稿目录": KEY_DRAFT_DIR,
    "发布目录": KEY_PUBLISH_DIR,
    "背景音乐目录": KEY_MUSIC_DIR,
}

# 顶部素材类型 -> 素材目录配置键
# 视频剪辑的「音乐素材」来自音乐目录；歌曲工作台的「歌曲素材」来自音乐导出目录。
CATEGORY_TO_DIR_KEY = {
    "文案素材": KEY_VIDEO_TEXT_DIR,
    "视频素材": KEY_VIDEO_DIR,
    "音乐素材": KEY_MUSIC_DIR,
    "歌曲素材": KEY_MUSIC_EXPORT_DIR,
    "图片素材": KEY_IMAGE_DIR,
    "视频图片素材": KEY_VIDEO_IMAGE_DIR,
    "歌词素材": KEY_MUSIC_TEXT_DIR,
}
VIDEO_MATERIAL_CATEGORIES = ["文案素材", "视频素材", "音乐素材"]
IMAGE_MATERIAL_CATEGORIES = ["图片素材"]
MUSIC_MATERIAL_CATEGORIES = ["歌词素材", "歌曲素材"]

# 默认素材根目录：项目下 source/
SOURCE_DIR = BASE_DIR / "source"
EXPORT_DIR = BASE_DIR / "导出"
TMP_DIR = BASE_DIR / "tmp"

# tmp 生成/导入目录：用数据库表名，不用中文分类名。
TMP_TABLE_DIRS: dict[str, Path] = {
    "content_video_text": TMP_DIR / "content_video_text",
    "content_video_ai": TMP_DIR / "content_video_ai",
    "content_video_ai_output": TMP_DIR / "content_video_ai_output",
    "content_article": TMP_DIR / "content_article",
    "content_article_person": TMP_DIR / "content_article_person",
    "content_article_person_thing": TMP_DIR / "content_article_person_thing",
    "content_article_refer": TMP_DIR / "content_article_refer",
    "content_music_text": TMP_DIR / "content_music_text",
    "template_image_prompt": TMP_DIR / "template_image_prompt",
    "template_video_draft_image_prompt": TMP_DIR / "template_image_draft_prompt",
    "content_ai_draw": TMP_DIR / "content_ai_draw",
}
_LEGACY_TMP_DIR_RENAMES = {
    "文案": "content_video_text",
    "文章": "content_article",
    "歌词": "content_music_text",
    "图片提示词": "template_image_prompt",
    "剪映图片提示词": "template_video_draft_image_prompt",
    "AI绘图": "content_ai_draw",
    "ai_draw": "content_ai_draw",
}

# 默认目录：source 下的本地文件夹
DEFAULT_CATALOG_DIRS: dict[str, Path] = {
    KEY_VIDEO_TEXT_DIR: SOURCE_DIR / "文案",
    KEY_VIDEO_DIR: SOURCE_DIR / "视频",
    KEY_MUSIC_DIR: SOURCE_DIR / "音乐",
    KEY_IMAGE_DIR: SOURCE_DIR / "图片",
    KEY_VIDEO_IMAGE_DIR: SOURCE_DIR / "video_draft_image",
    KEY_MUSIC_TEXT_DIR: SOURCE_DIR / "歌词",
    KEY_VIDEO_EXPORT_DIR: EXPORT_DIR / "视频",
    KEY_IMAGE_EXPORT_DIR: EXPORT_DIR / "图片",
    KEY_MUSIC_EXPORT_DIR: SOURCE_DIR / "歌曲",
    KEY_DRAFT_DIR: Path(r"H:\JianyingPro Drafts"),
    KEY_PUBLISH_DIR: Path(r"H:\同步盘\素材\AI绘图"),
}

def default_catalog_paths() -> dict[str, str]:
    """返回默认目录的绝对路径字符串。"""
    return {key: str(path.resolve()) for key, path in DEFAULT_CATALOG_DIRS.items()}


def normalize_catalog_key(key: str) -> str:
    """把旧中文目录 key 转成英文 key。"""
    return LEGACY_CATALOG_KEY_ALIASES.get(str(key), str(key))


# 各类型支持的扩展名
CATEGORY_EXTENSIONS: dict[str, set[str]] = {
    "文案素材": {".txt", ".md", ".srt", ".json", ".csv"},
    "视频素材": {
        ".mp4",
        ".avi",
        ".mov",
        ".mkv",
        ".wmv",
        ".flv",
        ".webm",
        ".m4v",
        ".ts",
    },
    "音乐素材": {".mp3", ".wav", ".aac", ".m4a", ".flac", ".ogg", ".wma"},
    "歌曲素材": {".mp3", ".wav", ".aac", ".m4a", ".flac", ".ogg", ".wma"},
    "图片素材": {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif", ".tif", ".tiff"},
    "视频图片素材": {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif", ".tif", ".tiff"},
    "歌词素材": {".txt", ".md", ".lrc", ".srt", ".json"},
}


def ensure_data_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def tmp_dir_for(table: str) -> Path:
    """返回 tmp 下与数据表同名的目录。"""
    path = TMP_TABLE_DIRS.get(table)
    if path is None:
        raise KeyError(f"未知 tmp 表目录: {table}")
    return path


def _migrate_legacy_tmp_dirs() -> None:
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    for old_name, table in _LEGACY_TMP_DIR_RENAMES.items():
        old_path = TMP_DIR / old_name
        new_path = tmp_dir_for(table)
        if not old_path.exists() or old_path.resolve() == new_path.resolve():
            continue
        if not new_path.exists():
            old_path.rename(new_path)
            continue
        if old_path.is_dir() and new_path.is_dir():
            for child in old_path.iterdir():
                target = new_path / child.name
                if not target.exists():
                    child.rename(target)
            try:
                old_path.rmdir()
            except OSError:
                pass


def ensure_tmp_dirs() -> None:
    """确保 tmp 下按表名区分的英文目录存在，并迁移旧中文目录。"""
    _migrate_legacy_tmp_dirs()
    for path in TMP_TABLE_DIRS.values():
        path.mkdir(parents=True, exist_ok=True)


def ensure_material_dirs() -> None:
    """确保 source 及默认素材子目录存在。"""
    ensure_data_dir()
    ensure_tmp_dirs()
    SOURCE_DIR.mkdir(parents=True, exist_ok=True)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    for path in DEFAULT_CATALOG_DIRS.values():
        path.mkdir(parents=True, exist_ok=True)
