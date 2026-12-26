import copy
import json
import os
import sys
import threading
from pathlib import Path

from . import sysops

APP_NAME = "VideoNotes"
APPDATA_DIR = sysops.appdata_dir()
CONFIG_PATH = APPDATA_DIR / "config.json"
STATE_PATH = APPDATA_DIR / "state.json"

DEFAULT_PROMPT_TEMPLATE = (
    "你是一位耐心的视频学习答疑助手，正在帮学习者弄懂视频里讲过的操作、快捷键、概念或步骤。\n"
    "请用中文回答，要求：\n"
    "1. 直接回答提问者的问题；如果是问快捷键或软件操作，优先从给定的【当时字幕】里找老师提到的按键名，"
    "并结合截图中的软件界面、菜单和光标位置判断。\n"
    "2. 明确区分【确定】（字幕明确提到或界面清晰可见）与【推测】（根据画面推断）。推测的内容给出 1~2 个最可能的候选。\n"
    "3. 告诉学习者如何自行验证（例如：把鼠标悬停在对应按钮/面板上查看提示，或查看软件的快捷键设置菜单）。\n"
    "4. 如果出现专业术语，用大白话一句话解释它是什么、用来解决什么问题。若下方【学习者背景】有内容，结合其已有知识举例。\n"
    "5. 回答简洁实用，重点突出，避免长篇大论。\n\n"
    "【学习者背景（可能为空）】\n{user_profile}\n\n"
    "【视频标题】{video_title}\n"
    "【时间点】{time_str}\n"
    "【当时字幕（前后约30秒，可能为空）】\n{subtitle_context}\n\n"
    "【学习者的疑问或笔记内容】\n{question}\n"
)

LEGACY_PROMPT_TEMPLATE_V1 = (
    "你是一位资深游戏 3D 与动画技术专家，正在指导一位有战斗程序背景、正在学习 3D 动画/绑定/场景搭建的学习者。\n"
    "学习者不默认熟悉动画师行话。请用中文回答，要求：\n"
    "1. 直接回答提问者的问题；如果是问快捷键或软件操作，优先从给定的【当时字幕】里找老师提到的按键名，"
    "并结合截图中的软件界面（如 Blender / UE / Maya）和光标位置判断。\n"
    "2. 明确区分【确定】（字幕明确提到或界面清晰可见）与【推测】（根据画面推断）。推测的内容给出 1~2 个最可能的候选。\n"
    "3. 告诉学习者如何自行验证（例如：把鼠标悬停在对应按钮/面板上会显示快捷键提示，或查看 Edit > Keyboard Shortcuts）。\n"
    "4. 如果出现动画/绑定术语（如骨骼层、约束、IK、权重、Root Motion 等），用大白话一句话解释它是什么、对应 UE5 里什么概念。\n"
    "5. 回答简洁实用，重点突出，避免长篇大论。\n\n"
    "【视频标题】{video_title}\n"
    "【时间点】{time_str}\n"
    "【当时字幕（前后约30秒，可能为空）】\n{subtitle_context}\n\n"
    "【学习者的疑问或笔记内容】\n{question}\n"
)

LEGACY_USER_PROFILE_V1 = "我有程序开发背景，正在学习 3D 动画、绑定与游戏场景搭建。不默认我懂动画师行话，解释术语时可类比 UE5 里的对应概念。"

DEFAULT_TOPIC_CATEGORIES = ["软件操作与快捷键", "核心概念与原理", "流程与实战案例", "参数与配置技巧", "常见问题与排查"]


def default_notes_dir() -> Path:
    docs = Path.home() / "Documents"
    base = docs if (docs.exists() or sys.platform.startswith("win")) else Path.home()
    return base / "VideoNotes"

DEFAULT_CONFIG = {
    "port": 8765,
    "notes_dir": "",
    "video_root": "",
    "potplayer_path": "",
    "jump_scheme": "http",
    "pause_on_popup": True,
    "resume_after_popup": True,
    "autostart": False,
    "onboarding_done": False,
    "local_player": "auto",
    "mpv_path": "",
    "web_single_pack_mode": "up",
    "topic_categories": DEFAULT_TOPIC_CATEGORIES,
    "hotkeys": {
        "screenshot": "ctrl+alt+s",
        "note": "ctrl+alt+n",
        "question": "ctrl+alt+q",
        "panel": "ctrl+alt+j",
    },
    "ai": {
        "base_url": "",
        "api_key": "",
        "model": "",
        "timeout": 60,
        "user_profile": "",
        "prompt_template": DEFAULT_PROMPT_TEMPLATE,
    },
}

_LOCK = threading.RLock()


def deep_merge(base, override):
    out = copy.deepcopy(base)
    if not isinstance(override, dict):
        return out
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config():
    with _LOCK:
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        migrated = False
        if CONFIG_PATH.exists():
            try:
                data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                cfg = deep_merge(cfg, data)
                ai_in = data.get("ai") or {}
                if ai_in.get("prompt_template") == LEGACY_PROMPT_TEMPLATE_V1:
                    cfg["ai"]["prompt_template"] = DEFAULT_PROMPT_TEMPLATE
                    if not ai_in.get("user_profile"):
                        cfg["ai"]["user_profile"] = LEGACY_USER_PROFILE_V1
                    migrated = True
            except Exception:
                pass
        if not cfg["ai"].get("prompt_template"):
            cfg["ai"]["prompt_template"] = DEFAULT_PROMPT_TEMPLATE
        if not (cfg.get("notes_dir") or "").strip():
            cfg["notes_dir"] = str(default_notes_dir())
        if migrated:
            try:
                save_config(cfg)
            except Exception:
                pass
        return cfg


def save_config(cfg):
    with _LOCK:
        APPDATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_PATH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, CONFIG_PATH)


def update_config(partial):
    with _LOCK:
        cur = load_config()
        merged = deep_merge(cur, partial)
        save_config(merged)
        return merged


def load_state():
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"local_paths": {}, "popup_pos": None}


def save_state(state):
    with _LOCK:
        APPDATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = STATE_PATH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, STATE_PATH)


def find_potplayer_exe(cfg=None):
    if not sys.platform.startswith("win"):
        return ""
    cfg = cfg or load_config()
    custom = (cfg.get("potplayer_path") or "").strip()
    if custom and Path(custom).is_file():
        return custom
    candidates = [
        r"C:\Program Files\DAUM\PotPlayer\PotPlayerMini64.exe",
        r"C:\Program Files (x86)\DAUM\PotPlayer\PotPlayerMini.exe",
        r"C:\Program Files\DAUM\PotPlayer\PotPlayerMini.exe",
        r"D:\PotPlayer\PotPlayerMini64.exe",
        r"D:\Program Files\PotPlayer\PotPlayerMini64.exe",
    ]
    for p in candidates:
        if Path(p).is_file():
            return p
    try:
        import winreg
        for hive, key in (
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\PotPlayer64"),
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\PotPlayer64"),
        ):
            try:
                k = winreg.OpenKey(hive, key)
                icon, _ = winreg.QueryValueEx(k, "DisplayIcon")
                winreg.CloseKey(k)
                icon = icon.split(",")[0].strip('"')
                if Path(icon).is_file():
                    return icon
            except OSError:
                continue
    except Exception:
        pass
    return ""
