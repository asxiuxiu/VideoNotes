import base64
import io
import json
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image

from .config import load_config

AI_PRESETS = {
    "moonshot": {
        "label": "Kimi / Moonshot（月之暗面）",
        "base_url": "https://api.moonshot.cn/v1",
        "model_hint": "kimi-latest 或 moonshot-v1-32k-vision-preview",
    },
    "dashscope": {
        "label": "阿里云百炼 通义千问 VL",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model_hint": "qwen-vl-plus / qwen-vl-max",
    },
    "zhipu": {
        "label": "智谱 GLM-4V",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model_hint": "glm-4v-flash / glm-4.1v-thinking-flash",
    },
    "siliconflow": {
        "label": "硅基流动 SiliconFlow",
        "base_url": "https://api.siliconflow.cn/v1",
        "model_hint": "Qwen/Qwen2.5-VL-72B-Instruct",
    },
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "model_hint": "gpt-4o-mini",
    },
    "custom": {"label": "自定义（OpenAI 兼容接口）", "base_url": "", "model_hint": ""},
}


def _to_data_url(img_bytes_or_path):
    if isinstance(img_bytes_or_path, (str, Path)):
        raw = Path(img_bytes_or_path).read_bytes()
    else:
        raw = img_bytes_or_path
    try:
        img = Image.open(io.BytesIO(raw))
        if img.width > 1920:
            ratio = 1920 / img.width
            img = img.resize((1920, int(img.height * ratio)))
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=88)
        raw = buf.getvalue()
    except Exception:
        pass
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def _render_template(template, video_title, time_str, subtitle_context, question, user_profile=""):
    # Use simple string replace instead of str.format so user braces never break formatting
    s = template or ""
    mapping = {
        "{video_title}": video_title or "",
        "{time_str}": str(time_str or ""),
        "{subtitle_context}": subtitle_context or "（无字幕信息）",
        "{question}": question or "",
        "{user_profile}": (user_profile or "").strip() or "（未填写，请根据视频内容判断领域）",
    }
    for k, v in mapping.items():
        s = s.replace(k, v)
    if "{user_profile}" not in (template or "") and (user_profile or "").strip():
        s += "\n\n【学习者背景】\n" + user_profile.strip()
    if "{question}" not in (template or ""):
        s += "\n\n【问题】\n" + (question or "")
    return s


DEFAULT_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) VideoNotes/1.0"


def chat_completion(ai_cfg, messages, max_tokens=3000, temperature=0.3):
    base_url = (ai_cfg.get("base_url") or "").strip().rstrip("/")
    api_key = (ai_cfg.get("api_key") or "").strip()
    model = (ai_cfg.get("model") or "").strip()
    timeout = int(ai_cfg.get("timeout", 60) or 60)
    if not base_url or not model:
        raise RuntimeError("未配置 AI 接口：请先在设置页填写 Base URL 和模型名称（Model）。")
    if not api_key:
        raise RuntimeError("未填写 API Key，请先在设置页填写。")

    url = base_url if base_url.endswith("/chat/completions") else base_url + "/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "Authorization": f"Bearer {api_key}",
        "User-Agent": ai_cfg.get("user_agent") or DEFAULT_UA,
    }
    extra = ai_cfg.get("extra_headers")
    if isinstance(extra, dict):
        for k, v in extra.items():
            if k and v is not None:
                headers[str(k)] = str(v)

    direct_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    use_sys_proxy = bool(ai_cfg.get("use_system_proxy", False))

    def do_open(opener):
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with opener.open(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8")

    try:
        if use_sys_proxy:
            try:
                body = do_open(urllib.request)
            except urllib.error.URLError:
                body = do_open(direct_opener)
        else:
            try:
                body = do_open(direct_opener)
            except urllib.error.URLError:
                body = do_open(urllib.request)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="ignore")[:500]
        raise RuntimeError(f"AI 接口返回错误 HTTP {e.code}：{detail}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"无法连接 AI 接口：{e.reason}") from None

    obj = json.loads(body)
    if "error" in obj:
        raise RuntimeError(f"AI 接口报错：{obj['error']}")
    choices = obj.get("choices") or []
    if not choices:
        raise RuntimeError(f"AI 接口返回为空：{body[:300]}")
    msg = choices[0].get("message", {})
    content = msg.get("content") or ""
    if isinstance(content, list):
        parts = [p.get("text", "") for p in content if isinstance(p, dict)]
        content = "\n".join(parts)
    if not str(content).strip() and msg.get("reasoning_content"):
        raise RuntimeError("模型输出了思考过程但正文为空（通常是 max_tokens 太小被思考消耗完了），请调大或换非思考模型。")
    return str(content).strip(), model


def ask_about_note(ai_cfg, question, image_bytes_or_path=None, subtitle_context="", video_title="", time_str=""):
    prompt = _render_template(
        ai_cfg.get("prompt_template") or "",
        video_title, time_str, subtitle_context, question,
        user_profile=ai_cfg.get("user_profile", ""),
    )
    content = [{"type": "text", "text": prompt}]
    if image_bytes_or_path:
        content.append({
            "type": "image_url",
            "image_url": {"url": _to_data_url(image_bytes_or_path)},
        })
    messages = [{"role": "user", "content": content}]
    return chat_completion(ai_cfg, messages)


def test_connection(ai_override=None):
    cfg = dict(load_config().get("ai", {}))
    if isinstance(ai_override, dict):
        cfg.update(ai_override)
    # 128x128 solid red test image
    img = Image.new("RGB", (128, 128), (255, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    ans, model = chat_completion(
        cfg,
        [{"role": "user", "content": [
            {"type": "text", "text": "这张图片是纯色背景。请直接回答它是什么颜色（例如：红色），不要解释。"},
            {"type": "image_url", "image_url": {"url": _to_data_url(buf.getvalue())}},
        ]}],
        max_tokens=600,
        temperature=0,
    )
    return {"ok": True, "reply": ans, "model": model}


def classify_topics_batch(ai_cfg, notes, categories):
    """Classify a batch of note summaries into preset topic categories via one text-only AI call. Returns {index_str: topic}."""
    cats = [c for c in categories if c] or ["软件操作与快捷键"]
    lines = []
    for i, n in enumerate(notes):
        sample = (n.get("sample") or "").replace("\n", " ")[:400]
        lines.append(f"{i}. 标题：《{n.get('title','')}》 笔记摘要：{sample or '（无文字笔记，主要是画面截图）'}")
    prompt = (
        "请给下面每条视频笔记选择最合适的一个主题分类。只能从给定的候选分类里原样选择一个，不要编造新分类。\n"
        f"【候选分类】：{'、'.join(cats)}\n\n"
        "【笔记列表】：\n" + "\n".join(lines) + "\n\n"
        "请只输出一个 JSON 对象，键是笔记序号（字符串），值是选中的分类名（字符串），例如 {\"0\": \"分类名\", \"1\": \"分类名\"}。不要输出任何其他解释文字。"
    )
    ans, _ = chat_completion(
        ai_cfg,
        [{"role": "user", "content": prompt}],
        max_tokens=2500,
        temperature=0,
    )
    s = ans.strip()
    if s.startswith("```"):
        s = s.strip("`")
        if s.startswith("json"):
            s = s[4:].strip()
    start, end = s.find("{"), s.rfind("}")
    if start == -1 or end == -1:
        raise RuntimeError(f"AI 分类结果不是有效 JSON：{ans[:200]}")
    obj = json.loads(s[start:end + 1])
    out = {}
    for k, v in obj.items():
        v_clean = str(v).strip()
        # Match closest category (exact or contained)
        matched = next((c for c in cats if c == v_clean or c in v_clean or v_clean in c), None)
        if matched:
            out[str(k)] = matched
    return out
