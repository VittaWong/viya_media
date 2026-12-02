-- Viya 批量创作：data/viya_media.db 完整表结构
-- Python 启动时执行本文件（CREATE TABLE IF NOT EXISTS）。
-- 旧库改名、补列、搬数据仍由 api/services 里的迁移代码处理。

-- 短视频文案
CREATE TABLE IF NOT EXISTS content_video_text (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    voiceover TEXT NOT NULL DEFAULT '',
    comment TEXT NOT NULL DEFAULT '',
    subtitle1 TEXT NOT NULL DEFAULT '',
    subtitle2 TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- AI 视频文案（数据表独立于 content_video_text）
-- content 为 JSON 数组文本，每段形如 {"text": 文案, "image_prompt": 图片提示词, "video_prompt": 视频提示词}
CREATE TABLE IF NOT EXISTS content_video_ai (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    subtitle1 TEXT NOT NULL DEFAULT '',
    subtitle2 TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 0,
    image_generated INTEGER NOT NULL DEFAULT 0,
    video_generated INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 文章
CREATE TABLE IF NOT EXISTS content_article (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    markdown TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    image_generated INTEGER NOT NULL DEFAULT 0,
    cdn_uploaded INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 文章类目
CREATE TABLE IF NOT EXISTS content_article_type (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 文章人设
CREATE TABLE IF NOT EXISTS content_article_person (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    nickname TEXT NOT NULL DEFAULT '',
    gender TEXT NOT NULL DEFAULT '',
    birth_date TEXT NOT NULL DEFAULT '',
    age TEXT NOT NULL DEFAULT '',
    marital_status TEXT NOT NULL DEFAULT '',
    height TEXT NOT NULL DEFAULT '',
    weight TEXT NOT NULL DEFAULT '',
    residence TEXT NOT NULL DEFAULT '',
    native_place TEXT NOT NULL DEFAULT '',
    occupation TEXT NOT NULL DEFAULT '',
    hobby TEXT NOT NULL DEFAULT '',
    health_status TEXT NOT NULL DEFAULT '',
    pathology TEXT NOT NULL DEFAULT '',
    personality TEXT NOT NULL DEFAULT '',
    values_text TEXT NOT NULL DEFAULT '',
    expertise TEXT NOT NULL DEFAULT '',
    life_stage TEXT NOT NULL DEFAULT '',
    taboo TEXT NOT NULL DEFAULT '',
    income_level TEXT NOT NULL DEFAULT '',
    social_circle TEXT NOT NULL DEFAULT '',
    speech_traits TEXT NOT NULL DEFAULT '',
    daily_routine TEXT NOT NULL DEFAULT '',
    writing_style TEXT NOT NULL DEFAULT '',
    writing_example TEXT NOT NULL DEFAULT '',
    family TEXT NOT NULL DEFAULT '',
    work_experience TEXT NOT NULL DEFAULT '',
    education_experience TEXT NOT NULL DEFAULT '',
    type_id INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 文章人设经历
-- time 为自由字符串（如“5岁左右”“最近”“生孩子的时候”）
CREATE TABLE IF NOT EXISTS content_article_person_thing (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL,
    thing TEXT NOT NULL DEFAULT '',
    insight TEXT NOT NULL DEFAULT '',
    time TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 文章关键词
-- traffic_index/mobile_index/daily_search_mobile 来自词库数据；risk_level：低/中/高
CREATE TABLE IF NOT EXISTS content_keyword (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type_id INTEGER,
    keyword TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    traffic_index INTEGER,
    mobile_index INTEGER,
    long_tail_count INTEGER,
    age_group TEXT NOT NULL DEFAULT '',
    male_ratio REAL,
    female_ratio REAL,
    daily_search_mobile INTEGER,
    competition TEXT NOT NULL DEFAULT '',
    risk_level TEXT NOT NULL DEFAULT '低',
    enabled INTEGER NOT NULL DEFAULT 1,
    used INTEGER NOT NULL DEFAULT 0,
    remark TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_content_keyword_type_word ON content_keyword(type_id, keyword);

-- 仿文管理
CREATE TABLE IF NOT EXISTS content_article_refer (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    outline TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_content_article_refer_url ON content_article_refer(url);

-- 爆文列表（次幂数据）
CREATE TABLE IF NOT EXISTS content_article_hot (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    nickname TEXT NOT NULL DEFAULT '',
    content_url TEXT NOT NULL DEFAULT '',
    cover TEXT NOT NULL DEFAULT '',
    read_num INTEGER NOT NULL DEFAULT 0,
    like_num INTEGER NOT NULL DEFAULT 0,
    old_like_num INTEGER NOT NULL DEFAULT 0,
    share_num INTEGER NOT NULL DEFAULT 0,
    hotness INTEGER NOT NULL DEFAULT 0,
    is_first INTEGER NOT NULL DEFAULT 0,
    copyright_stat INTEGER NOT NULL DEFAULT 0,
    except_value INTEGER NOT NULL DEFAULT 0,
    published_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_content_article_hot_source ON content_article_hot(source_id);
CREATE INDEX IF NOT EXISTS idx_content_article_hot_category ON content_article_hot(category);

-- 歌词 / 歌曲文案
CREATE TABLE IF NOT EXISTS content_music_text (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 音乐生成提示词模板
CREATE TABLE IF NOT EXISTS template_music_prompt (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    music_text TEXT NOT NULL DEFAULT '',
    prompt TEXT NOT NULL,
    gender TEXT NOT NULL DEFAULT 'female',
    steps INTEGER NOT NULL DEFAULT 70,
    cfg REAL NOT NULL DEFAULT 4,
    bpm INTEGER NOT NULL DEFAULT 80,
    music_key TEXT NOT NULL DEFAULT 'G Major',
    paihao INTEGER NOT NULL DEFAULT 4,
    seed INTEGER NOT NULL DEFAULT -1,
    filename TEXT NOT NULL,
    duration REAL NOT NULL DEFAULT 20,
    count INTEGER NOT NULL DEFAULT 1,
    data TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 剪映草稿模板
CREATE TABLE IF NOT EXISTS template_video_draft (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    data TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 批量作图图片提示词
CREATE TABLE IF NOT EXISTS template_image_prompt (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt TEXT NOT NULL,
    generated INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- AI 绘图素材（小红书图文笔记，原 viya_ai_draw.db / ai_draw）
CREATE TABLE IF NOT EXISTS content_ai_draw (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    product_name TEXT NOT NULL DEFAULT '',
    keyword TEXT NOT NULL DEFAULT '',
    tag TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    prompt TEXT NOT NULL DEFAULT '',
    source_path TEXT NOT NULL DEFAULT '',
    disk_url TEXT NOT NULL DEFAULT '',
    xiaohongshu INTEGER NOT NULL DEFAULT 0,
    product INTEGER NOT NULL DEFAULT 0,
    generated INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);

CREATE TRIGGER IF NOT EXISTS content_ai_draw_auto_id
AFTER INSERT ON content_ai_draw
FOR EACH ROW
WHEN NEW.id IS NULL OR TRIM(NEW.id) = ''
BEGIN
    UPDATE content_ai_draw
    SET id = printf(
        '%05d',
        COALESCE(
            (
                SELECT MAX(CAST(id AS INTEGER))
                FROM content_ai_draw
                WHERE id GLOB '[0-9][0-9][0-9][0-9][0-9]'
                  AND rowid != NEW.rowid
            ),
            0
        ) + 1
    )
    WHERE rowid = NEW.rowid;
END;

-- 剪映草稿图片提示词
CREATE TABLE IF NOT EXISTS template_video_draft_image_prompt (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt TEXT NOT NULL,
    generated INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 文章排版模板
CREATE TABLE IF NOT EXISTS template_article (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    "key" TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    html TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 文案 / 视频文案提示词模板
CREATE TABLE IF NOT EXISTS template_video_text (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    name TEXT NOT NULL,
    prompt TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);

-- 应用配置（目录路径、剪映模板顺序、文章模板等）
CREATE TABLE IF NOT EXISTS config (
    key TEXT PRIMARY KEY,
    label TEXT NOT NULL DEFAULT '',
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 素材目录扫描快照
CREATE TABLE IF NOT EXISTS cache_material_snapshots (
    category TEXT NOT NULL,
    folder TEXT NOT NULL,
    with_duration INTEGER NOT NULL,
    directory_mtime_ns INTEGER NOT NULL,
    items_json TEXT NOT NULL,
    item_count INTEGER NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (category, folder, with_duration)
);

-- 媒体文件时长缓存
CREATE TABLE IF NOT EXISTS cache_media_durations (
    path TEXT PRIMARY KEY,
    file_size INTEGER NOT NULL,
    file_mtime_ns INTEGER NOT NULL,
    duration_text TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 本地图片素材
CREATE TABLE IF NOT EXISTS content_image (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    path TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 本地音乐 / 歌曲文件
CREATE TABLE IF NOT EXISTS content_music (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    path TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 剪映草稿用的视频图片（历史表：该分类现改为直接扫描素材目录，不再入库）
CREATE TABLE IF NOT EXISTS content_video_image (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    path TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 本地视频素材
CREATE TABLE IF NOT EXISTS content_video (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    path TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
