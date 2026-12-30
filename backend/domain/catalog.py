"""共享集合名称与作品标识，在线查询与离线导入必须保持一致。"""
MUSIC, BOOKS, PHIL, PROFILE, OC = TABLES = (
    "persona_music", "persona_books", "persona_philosophy", "persona_profile", "fictional_characters")
BOOK = "有人自林中坠落"
TABLE = "persona_style"
INTERACTIONS = "dialogue_examples"
KNOWLEDGE = "persona_knowledge"
MEMES = "persona_memes"
FICTION = "social_fiction"
VIDEO_LABEL = "小红书视频字幕（依据上下文推定本人，未核声）"
SOCIAL = {"persona": KNOWLEDGE, "fiction": FICTION,
          "promotion": "social_promotion", "unverified": "social_unverified"}
