#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""পাঠ্য'র আড্ডা — দুই-কণ্ঠের AI বাংলা পডকাস্ট/আড্ডা রিলস
টপিক → দুজন হোস্ট (পুরুষ+নারী) স্বাভাবিক আড্ডায় ব্যাখ্যা করে → যে বলছে তার চিপ
জ্বলে + সিংক ক্যাপশন + কপিরাইট-ফ্রি ছবি → ফেসবুক রিলস/স্কয়ার ভিডিও।
বাংলায় এই দুই-হোস্ট AI আড্ডা ফরম্যাট ইউনিক।"""
import os, io, re, json, asyncio, subprocess, tempfile, time
from pathlib import Path
import requests
import streamlit as st
from PIL import Image, ImageDraw, ImageFont

import banglapron as _BP
import surgen, bggen

TMP = Path(tempfile.gettempdir()) / "adda"; TMP.mkdir(exist_ok=True)
FONTS = Path(__file__).parent / "fonts"
F_REG = str(FONTS / "NotoSansBengali-Regular.ttf")
F_BOLD = str(FONTS / "NotoSansBengali-Bold.ttf")
DATA_REPO = os.environ.get("PROJECT_DATA_REPO", "Nazmulmondoldu/kobita-projects")
LOGO = "পাঠ্য'র আড্ডা"

# ════════════ LLM মাল্টি-ইঞ্জিন ════════════
def _oai(base, key, model, system, prompt, temp, mt):
    r = requests.post(base + "/chat/completions",
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        json={"model": model, "messages": ([{"role": "system", "content": system}] if system else [])
              + [{"role": "user", "content": prompt}], "temperature": temp, "max_tokens": mt}, timeout=180)
    if r.status_code == 200:
        return r.json()["choices"][0]["message"]["content"]
    raise RuntimeError(f"{r.status_code} {r.text[:80]}")

OR_MODELS = ["openai/gpt-oss-120b:free", "openai/gpt-oss-20b:free",
             "qwen/qwen3-next-80b-a3b-instruct:free", "meta-llama/llama-3.3-70b-instruct:free"]

def _eng_mistral(s, p, t, mt):
    k = os.environ.get("MISTRAL_API_KEY", "").strip()
    if not k: raise RuntimeError("no mistral")
    return _oai("https://api.mistral.ai/v1", k, os.environ.get("MISTRAL_MODEL", "mistral-large-latest"), s, p, t, mt), "Mistral"
def _eng_openrouter(s, p, t, mt):
    keys = [os.environ.get(k, "").strip() for k in ("OPENROUTER_API_KEY", "OPENROUTER_API_KEY1", "OPENROUTER_API_KEY2")]
    keys = [k for k in keys if k]
    if not keys: raise RuntimeError("no openrouter")
    want = os.environ.get("OPENROUTER_MODEL", "").strip() or OR_MODELS[0]
    last = "or fail"
    for m in [want] + [x for x in OR_MODELS if x != want]:
        for key in keys:
            try: return _oai("https://openrouter.ai/api/v1", key, m, s, p, t, mt), "OpenRouter·" + m.split("/")[-1]
            except Exception as e: last = str(e)[:80]
    raise RuntimeError(last)
def _eng_gemini(s, p, t, mt):
    for k in ["GEMINI_API_KEY", "GEMINI_API_KEY_1", "GEMINI_API_KEY_2", "GEMINI_API_KEY_5"]:
        key = os.environ.get(k, "").strip()
        if not key: continue
        try:
            import google.genai as genai
            cl = genai.Client(api_key=key); cfg = {"temperature": t, "max_output_tokens": mt + 3000}  # thinking-হেডরুম
            if s: cfg["system_instruction"] = s
            r = cl.models.generate_content(model=os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
                contents=p, config=genai.types.GenerateContentConfig(**cfg))
            if r.text: return r.text, "Gemini"
        except Exception as e:
            if any(x in str(e) for x in ["429", "quota", "RESOURCE", "INVALID", "SUSPEND", "PERMISSION"]): continue
            break
    raise RuntimeError("gemini fail")
def _eng_groq(s, p, t, mt):
    k = os.environ.get("GROQ_API_KEY", "").strip()
    if not k: raise RuntimeError("no groq")
    return _oai("https://api.groq.com/openai/v1", k, os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"), s, p, t, min(mt, 7000)), "Groq"

ENGINE_FN = {"⭐ Mistral": _eng_mistral, "🌐 OpenRouter": _eng_openrouter, "✨ Gemini": _eng_gemini, "⚡ Groq": _eng_groq}
ENGINES = list(ENGINE_FN.keys()) + ["🔄 অটো"]
_AUTO = [_eng_mistral, _eng_openrouter, _eng_gemini, _eng_groq]

def llm(prompt, system=None, temp=0.95, engine="⭐ Mistral", mt=1800):
    order = [ENGINE_FN[engine]] + [f for f in _AUTO if f is not ENGINE_FN.get(engine)] if engine in ENGINE_FN else _AUTO
    for fn in order:
        try:
            txt, name = fn(system, prompt, temp, mt)
            if txt and txt.strip(): return txt.strip(), name
        except Exception: continue
    return "", "—"

# ════════════ Cloudflare Whisper (অডিও → বাংলা) ════════════
def cf_transcribe(audio_bytes):
    import base64
    tok = os.environ.get("CF_API_TOKEN", "").strip(); acc = os.environ.get("CF_ACCOUNT_ID", "").strip()
    if not (tok and acc): return ""
    try:
        r = requests.post(f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/@cf/openai/whisper-large-v3-turbo",
            headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"},
            json={"audio": base64.b64encode(audio_bytes).decode()}, timeout=150)
        if r.status_code == 200: return r.json().get("result", {}).get("text", "")
    except Exception: pass
    return ""
def to_bangla(text, engine="🔄 অটো"):
    if not (text or "").strip(): return ""
    r, _ = llm("নিচের অটো-ট্রান্সক্রিপ্ট ভুল লিপি/বানানে থাকতে পারে। অর্থ ঠিক রেখে পরিষ্কার শুদ্ধ বাংলায় লেখো (শুধু লেখাটি):\n\n" + text[:4500],
               None, 0.3, engine, 1500)
    return (r or text).strip()

# ════════════ দুই-হোস্ট ডায়ালগ ════════════
_BLUE = (88, 166, 255); _PINK = (255, 138, 180); _GOLD = (240, 190, 90); _GREEN = (120, 220, 160)
# ভয়েস persona — ৪টি Edge বাংলা কণ্ঠ × rate/pitch ভিন্নতা = ভিন্ন ব্যক্তিত্ব
PERSONAS = {
    "🧔 রাহুল — গভীর পুরুষ":      {"voice": "bn-BD-PradeepNeural",  "rate": -6,  "pitch": -8,  "color": _BLUE},
    "⚡ আরিফ — তরুণ চটপটে":      {"voice": "bn-BD-PradeepNeural",  "rate": 14,  "pitch": 7,   "color": _GREEN},
    "👴 দাদু — বয়স্ক ধীর":        {"voice": "bn-BD-PradeepNeural",  "rate": -16, "pitch": -14, "color": (180, 160, 140)},
    "📻 কবির — সংবাদ পাঠক":       {"voice": "bn-BD-PradeepNeural",  "rate": 3,   "pitch": -2,  "color": (150, 180, 220)},
    "🇮🇳 অর্ণব — ভারতীয় পুরুষ":   {"voice": "bn-IN-BashkarNeural",  "rate": 0,   "pitch": 0,   "color": (120, 170, 210)},
    "👩 মীরা — প্রাণবন্ত নারী":    {"voice": "bn-BD-NabanitaNeural", "rate": 8,   "pitch": 12,  "color": _PINK},
    "🌸 নদী — কোমল নারী":         {"voice": "bn-BD-NabanitaNeural", "rate": -6,  "pitch": 3,   "color": (230, 160, 200)},
    "👧 পরী — ছোট্ট কণ্ঠ":        {"voice": "bn-BD-NabanitaNeural", "rate": 10,  "pitch": 32,  "color": (255, 200, 120)},
    "📰 তিশা — সংবাদ পাঠিকা":     {"voice": "bn-BD-NabanitaNeural", "rate": 4,   "pitch": 2,   "color": (210, 170, 220)},
    "🇮🇳 রিয়া — ভারতীয় নারী":     {"voice": "bn-IN-TanishaaNeural", "rate": 2,   "pitch": 4,   "color": (235, 150, 180)},
}
_MALE_DEF = "🧔 রাহুল — গভীর পুরুষ"; _FEM_DEF = "👩 মীরা — প্রাণবন্ত নারী"
# আঞ্চলিক ভাষা → AI-রিরাইট নির্দেশ (মুখের ভাষায় পুরো সংলাপ সাজায়)
DIALECT_PROMPT = {
    "standard-bd": "",
    "dhaka": "পুরো সংলাপটা ঢাকাইয়া কুট্টি মুখের ভাষায় লেখো (যেমন: 'করছি'→'কর্‌তাছি', 'খাইতাছি', 'কী খবর মিয়া', 'হ', 'না')।",
    "sylhet": "পুরো সংলাপটা সিলেটি আঞ্চলিক মুখের ভাষায় লেখো (যেমন: 'কিতা খবর', 'বালা আছি নি', 'খাইরাম', 'অখন', 'বাত')।",
    "chittagong": "পুরো সংলাপটা চাটগাঁইয়া মুখের ভাষায় লেখো (যেমন: 'কিল্লাই', 'অঁই', 'গরির', 'বাত', 'নঅ')।",
    "rangpur": "পুরো সংলাপটা রংপুরি/উত্তরবঙ্গের মুখের ভাষায় লেখো (যেমন: 'বাহে', 'কাই', 'করবার নাগছে', 'মোর', 'তোমরালা', 'হামার')।",
    "rajshahi": "পুরো সংলাপটা রাজশাহী অঞ্চলের আঞ্চলিক মুখের ভাষায় লেখো (নরম 'করিচ্চি' টান)।",
    "noakhali": "পুরো সংলাপটা নোয়াখালী আঞ্চলিক মুখের ভাষায় লেখো (যেমন: 'কিল্লাই', 'গরি', 'হেতে', 'বাত', 'ন')।",
}

# কথোপকথনের ধরন — প্রতিটি আলাদা মেজাজ/ভূমিকা (ডকের ফিচারগুলো ফেরত)
MODES = {
    "💬 আড্ডা (বন্ধুর গল্প)": "দুই বন্ধু চা খেতে খেতে স্বাভাবিক, প্রাণবন্ত আড্ডা দিচ্ছে। হালকা মজা, কৌতূহল।",
    "⚔️ বিতর্ক (বিপরীত মত)": f"দুজন বিপরীত পক্ষ নিয়ে যুক্তি-তর্ক করছে — একজন পক্ষে, একজন বিপক্ষে। ভদ্র কিন্তু জোরালো।",
    "📰 সংবাদ-জুটি": "দুজন সংবাদ-উপস্থাপক (পুরুষ+নারী) পেশাদার ভঙ্গিতে খবর পড়ছে ও একে অপরের কাছে হ্যান্ডওভার করছে।",
    "😂 কমেডি স্কিট": "দুজন মজার চরিত্র — হালকা রসিকতা, অতিরঞ্জন, পাঞ্চলাইন। দর্শক হাসবে।",
    "🎓 ইন্টারভিউ": f"একজন সাক্ষাৎকার নিচ্ছে, আরেকজন অভিজ্ঞ অতিথি — ফলো-আপ প্রশ্ন ও স্বাভাবিক উত্তর।",
    "👨‍👩‍👧 পারিবারিক নাটক": "পরিবারের দুজন সদস্যের আবেগি, বাস্তব কথোপকথন — সম্পর্কের টানাপোড়েন।",
    "🎙️ পডকাস্ট (হোস্ট+অতিথি)": "একজন পডকাস্ট হোস্ট, আরেকজন অতিথি-বিশেষজ্ঞ — গভীর আলোচনা, Q&A।",
    "🏛️ ঐতিহাসিক রোলপ্লে": "টপিকে উল্লিখিত দুজন ঐতিহাসিক/বিখ্যাত ব্যক্তির কাল্পনিক কথোপকথন — যার যার ভঙ্গিতে।",
}

def _dialogue_sys(na, nb, mode):
    mode_desc = MODES.get(mode, list(MODES.values())[0])
    return f"""তুমি বাংলা কথোপকথন-স্ক্রিপ্টের মাস্টার লেখক। দৃশ্য: {mode_desc}
দুজন বক্তা {na} (পুরুষ) ও {nb} (নারী)।
নিয়ম:
- প্রতিটি লাইন অবিকল এই ফরম্যাটে: "{na}: ..." বা "{nb}: ..." (নামের পর কোলন, তারপর কথা)।
- ছোট ছোট পালা (১-৩ বাক্য), স্বাভাবিক প্রতিক্রিয়া ("তাই নাকি?", "আরে!", "ঠিক বলেছ", "শোনো না", "হুম")।
- প্রথম ২ লাইনেই স্ক্রল থামানো হুক। মাঝে কৌতূহল ধরে রাখা ("কিন্তু আসল মজা এরপরে")।
- তথ্য সত্য রাখো কিন্তু গল্পের মতো; শেষে দর্শককে প্রশ্ন + "কমেন্টে বলো"।
কঠোর নিষেধ: বুলেট, **বোল্ড**, মঞ্চ-নির্দেশ বন্ধনীতে, ইমোজি, ইংরেজি লেবেল। শুধু "নাম: কথা" লাইন।"""

def write_dialogue(topic, turns_n, engine, na, nb, mode, dialect="standard-bd"):
    reg = DIALECT_PROMPT.get(dialect, "")
    regline = f"\n★ আঞ্চলিক ভাষা: {reg} সংলাপের প্রতিটি কথা ঐ অঞ্চলের স্বাভাবিক মুখের ভাষায় হবে (নাম: লেবেল প্রমিতই থাকবে)।" if reg else ""
    p = (f"টপিক: {topic}\nএই টপিকে {na} ও {nb}-এর মধ্যে প্রায় {turns_n}টি পালার কথোপকথন লেখো — "
         f"হুক দিয়ে শুরু, প্রাণবন্ত, তথ্যবহুল, শেষে দর্শকের জন্য প্রশ্ন। শুধু 'নাম: কথা' লাইন।{regline}")
    txt, name = llm(p, _dialogue_sys(na, nb, mode), 0.95, engine, mt=max(900, turns_n * 90 + 400))
    return txt.strip(), name

def parse_dialogue(text, na, nb):
    """→ list[(spk 'A'/'B', text)]। 'নাম:' প্রিফিক্স ধরে।"""
    turns = []
    cur_spk, buf = None, ""
    for raw in text.splitlines():
        ln = raw.strip()
        if not ln: continue
        ln = re.sub(r'^\*+|\*+$', '', ln).strip()
        m = re.match(rf'^({re.escape(na)}|{re.escape(nb)})\s*[:：]\s*(.*)$', ln)
        if m:
            if cur_spk and buf.strip(): turns.append((cur_spk, buf.strip()))
            cur_spk = "A" if m.group(1) == na else "B"
            buf = m.group(2)
        else:
            buf += " " + ln
    if cur_spk and buf.strip(): turns.append((cur_spk, buf.strip()))
    # পরিষ্কার
    out = []
    for spk, t in turns:
        t = re.sub(r'\*\*([^*]+)\*\*', r'\1', t).strip()
        if t and re.search(r'[ঀ-৿]', t): out.append((spk, t))
    return out

# ════════════ banglapron clean ════════════
def _apply_session_pron(text):
    for w, rep in sorted((st.session_state.get("pron_map") or {}).items(), key=lambda kv: -len(kv[0])):
        text = re.sub(r'(?<![ঀ-৿])' + re.escape(w) + r'(?![ঀ-৿])', rep, text)
    return text
def tts_clean(text, dialect="standard-bd"):
    try:
        cfg = dict(_BP.settings()); cfg["dialect"] = dialect      # আঞ্চলিক উচ্চারণ
        t = _BP.process_plain((text or "").replace("\r", ""), cfg)
        return re.sub(r'\s{2,}', ' ', _apply_session_pron(t)).strip()
    except Exception:
        return _apply_session_pron(text or "")

# ════════════ Edge ভয়েস + অডিও ════════════
def edge_say(text, voice, rate, pitch, out):
    import edge_tts
    async def _g():
        c = edge_tts.Communicate(text, voice, rate=f"{rate:+d}%", pitch=f"{pitch:+d}Hz")
        b = b""
        async for ch in c.stream():
            if ch["type"] == "audio": b += ch["data"]
        return b
    loop = asyncio.new_event_loop()
    try: data = loop.run_until_complete(_g())
    finally: loop.close()
    if not data: return False
    out.write_bytes(data); return out.stat().st_size > 400

# ✨ Gemini TTS — ৪টি কি রোটেট করে চালায় (একটা শেষ হলে পরেরটা)
GEMINI_TTS_MODEL = os.environ.get("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts")
GEMINI_TTS_VOICES = {
    "✨ Charon (গম্ভীর পুরুষ)": "Charon",
    "✨ Puck (প্রাণবন্ত পুরুষ)": "Puck",
    "✨ Kore (স্পষ্ট নারী)": "Kore",
    "✨ Aoede (কোমল নারী)": "Aoede",
    "✨ Leda (তরুণ নারী)": "Leda",
}
def _pcm_to_wav(pcm, rate=24000):
    import wave
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm)
    return b.getvalue()
def gemini_say(text, gvoice, out, style="স্বাভাবিক আড্ডার ঢঙে, বন্ধুর সাথে গল্প করার মতো"):
    if not (text or "").strip(): return False
    keys = [os.environ.get(k, "").strip() for k in
            ["GEMINI_API_KEY", "GEMINI_API_KEY_1", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3", "GEMINI_API_KEY_4", "GEMINI_API_KEY_5"]]
    keys = [k for k in keys if k]
    for key in keys:
        try:
            import google.genai as genai
            cl = genai.Client(api_key=key)
            cfg = genai.types.GenerateContentConfig(
                temperature=0.6, response_modalities=["AUDIO"],
                speech_config=genai.types.SpeechConfig(
                    voice_config=genai.types.VoiceConfig(
                        prebuilt_voice_config=genai.types.PrebuiltVoiceConfig(voice_name=gvoice))))
            r = cl.models.generate_content(
                model=GEMINI_TTS_MODEL,
                contents=f"{style}, নিচের বাংলা লেখাটি পড়ো:\n{text}", config=cfg)
            part = r.candidates[0].content.parts[0]
            data = part.inline_data.data; mime = (part.inline_data.mime_type or "")
            rate = 24000
            for seg in mime.split(";"):
                if "rate=" in seg:
                    try: rate = int(seg.split("=")[1])
                    except Exception: pass
            wav = data if "wav" in mime.lower() else _pcm_to_wav(data, rate)
            wv = TMP / "gtts.wav"; wv.write_bytes(wav)
            subprocess.run(["ffmpeg", "-y", "-i", str(wv), "-c:a", "libmp3lame", "-q:a", "4", str(out)], capture_output=True)
            if out.exists() and out.stat().st_size > 500: return True
        except Exception as e:
            if any(x in str(e) for x in ["429", "quota", "RESOURCE", "exhausted", "INVALID", "PERMISSION", "SUSPEND"]):
                continue
            continue
    return False
# 🎤 একাধিক অডিও আপলোড → ক্রমানুসারে জোড়া (অটো-সিংক: একটানা একটা ভয়েস-ট্র্যাক)
def merge_audios(byte_list, gap=0.3):
    byte_list = [b for b in (byte_list or []) if b]
    if not byte_list: return None
    if len(byte_list) == 1: return byte_list[0]
    parts = []
    for i, b in enumerate(byte_list):
        ip = TMP / f"vmrg_in{i}"; ip.write_bytes(b)
        op = TMP / f"vmrg{i}.mp3"
        subprocess.run(["ffmpeg", "-y", "-i", str(ip), "-ar", "44100", "-ac", "2",
                        "-c:a", "libmp3lame", "-q:a", "4", str(op)], capture_output=True)
        if op.exists() and op.stat().st_size > 300:
            parts.append(op)
            if i < len(byte_list) - 1 and gap > 0:
                sp = TMP / f"vmrgsil{i}.mp3"; mksil(sp, gap); parts.append(sp)
    if not parts: return None
    lst = TMP / "vmrg_list.txt"; lst.write_text("".join(f"file '{p}'\n" for p in parts), encoding="utf-8")
    out = TMP / "vmrg_out.mp3"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                    "-c:a", "libmp3lame", "-q:a", "4", str(out)], capture_output=True)
    return out.read_bytes() if (out.exists() and out.stat().st_size > 300) else None

def adur(p):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                            "-of", "default=noprint_wrappers=1:nokey=1", str(p)], capture_output=True, text=True)
        return float(r.stdout.strip())
    except Exception: return 0.0
def mksil(p, sec):
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                    "-t", f"{sec:.2f}", "-q:a", "9", str(p)], capture_output=True)
def pad_sil(seg, gap):
    """কথার শেষে gap সেকেন্ড নীরবতা যোগ — পালার মাঝে স্বাভাবিক শ্বাস/বিরতি।"""
    d = adur(seg); out = seg.with_name(seg.stem + "_p.mp3")
    subprocess.run(["ffmpeg", "-y", "-i", str(seg), "-af", f"apad=pad_dur={gap}",
                    "-t", f"{d + gap:.3f}", "-c:a", "libmp3lame", "-q:a", "4", str(out)], capture_output=True)
    return out if out.exists() and out.stat().st_size > 400 else seg

# ════════════ ছবি ════════════
def _dl(url):
    try:
        r = requests.get(url, timeout=20)
        if r.status_code == 200: return Image.open(io.BytesIO(r.content)).convert("RGB")
    except Exception: pass
    return None
def fetch_images(keyword, n, vertical=True):
    pex = os.environ.get("PEXELS_API_KEY", "").strip(); pix = os.environ.get("PIXABAY_API_KEY", "").strip()
    uns = os.environ.get("UNSPLASH_ACCESS_KEY", "").strip(); ori = "portrait" if vertical else "landscape"
    out = []
    if pex:
        try:
            r = requests.get(f"https://api.pexels.com/v1/search?query={keyword}&per_page={n}&orientation={ori}",
                             headers={"Authorization": pex}, timeout=20)
            for p in r.json().get("photos", []):
                im = _dl(p["src"]["large"]);  out.append(im) if im else None
            if out: return out[:n]
        except Exception: pass
    if pix:
        try:
            r = requests.get(f"https://pixabay.com/api/?key={pix}&q={keyword.replace(' ', '+')}&image_type=photo&per_page={max(3,n)}", timeout=20)
            for h in r.json().get("hits", [])[:n]:
                im = _dl(h.get("largeImageURL") or h.get("webformatURL")); out.append(im) if im else None
            if out: return out[:n]
        except Exception: pass
    if uns:
        try:
            r = requests.get(f"https://api.unsplash.com/search/photos?query={keyword}&per_page={n}&orientation={ori}",
                             headers={"Authorization": f"Client-ID {uns}"}, timeout=20)
            for p in r.json().get("results", []):
                im = _dl(p["urls"]["regular"]); out.append(im) if im else None
        except Exception: pass
    return out[:n]
def img_keywords(topic, engine):
    r, _ = llm(f"টপিক: {topic}\nকপিরাইট-ফ্রি স্টক ফটোর জন্য ৪টি ইংরেজি কীওয়ার্ড (কমা দিয়ে, ২-৩ শব্দ)।",
               temp=0.7, engine=engine, mt=120)
    ks = [re.sub(r'[^a-zA-Z ]', '', x).strip() for x in (r or "").replace("\n", ",").split(",")]
    return [k for k in ks if k][:4] or ["two friends talking", "cinematic mood", "abstract idea", "city night"]

# ════════════ ফ্রেম রেন্ডার (দুই-হোস্ট চিপ) ════════════
def _fnt(p, s):
    try: return ImageFont.truetype(p, s)
    except Exception: return ImageFont.load_default()
def _fit(img, W, H):
    iw, ih = img.size; s = max(W / iw, H / ih)
    img = img.resize((int(iw * s) + 1, int(ih * s) + 1)); iw, ih = img.size
    return img.crop(((iw - W) // 2, (ih - H) // 2, (iw - W) // 2 + W, (ih - H) // 2 + H))
def _wrap(d, text, f, maxw):
    words = text.split(); lines = []; cur = ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) <= maxw or not cur: cur = t
        else: lines.append(cur); cur = w
    if cur: lines.append(cur)
    return lines
_LOGO_PATH = Path(__file__).parent / "logo.png"
_LOGO_IMG = None
def _logo(canvas, W, H):
    """উপরের-ডানে ছবি-লোগো (পাঠ্য'র বারান্দা)। ছবি না থাকলে টেক্সট-পিল fallback।"""
    global _LOGO_IMG
    if _LOGO_IMG is None and _LOGO_PATH.exists():
        try: _LOGO_IMG = Image.open(_LOGO_PATH).convert("RGBA")
        except Exception: _LOGO_IMG = False
    if _LOGO_IMG:
        lw = int(W * 0.20); lh = int(lw * _LOGO_IMG.height / _LOGO_IMG.width)
        logo = _LOGO_IMG.resize((lw, lh), Image.LANCZOS)
        mx = int(W * 0.03); canvas.alpha_composite(logo, (W - lw - mx, int(H * 0.02)))
        return
    d = ImageDraw.Draw(canvas, "RGBA"); f = _fnt(F_BOLD, max(22, W // 40))
    tw = d.textlength(LOGO, font=f); pad = W // 60
    x2, y1 = W - int(W * 0.03), int(H * 0.022); x1 = x2 - int(tw) - 2 * pad; y2 = y1 + f.size + int(pad * 1.3)
    d.rounded_rectangle([x1, y1, x2, y2], radius=(y2 - y1) // 2, fill=(13, 17, 23, 200), outline=(88, 166, 255, 230), width=2)
    d.text((x1 + pad, y1 + pad * 0.55), LOGO, font=f, fill=(230, 240, 255, 255))

def host_chip(d, name, color, x, y, w, active, W):
    h = int(W * 0.085); f = _fnt(F_BOLD, max(24, W // 24))
    fill = (color[0], color[1], color[2], 235) if active else (40, 46, 56, 200)
    out = (255, 255, 255, 255) if active else (90, 100, 115, 220)
    d.rounded_rectangle([x, y, x + w, y + h], radius=h // 2, fill=fill, outline=out, width=3 if active else 1)
    label = ("🎙️ " if active else "") + name
    tw = d.textlength(label, font=f)
    d.text((x + (w - tw) // 2, y + (h - f.size) // 2 - 2), label, font=f,
           fill=(255, 255, 255, 255) if active else (150, 160, 175, 230))

def render_frame(bg, caption, size, spk=None, vmap=None, names=("রাহুল", "মীরা"),
                 single=False, big_title=None, sub=None, hi=-1):
    W, H = size
    if bg is not None:
        canvas = _fit(bg, W, H).convert("RGBA"); canvas.alpha_composite(Image.new("RGBA", (W, H), (8, 10, 18, 165)))
    else:
        canvas = Image.new("RGBA", (W, H), (10, 14, 24, 255))
    d = ImageDraw.Draw(canvas, "RGBA"); m = int(W * 0.06)
    cA = (vmap or {}).get("A", {}).get("color", _BLUE)
    cB = (vmap or {}).get("B", {}).get("color", _PINK)
    # চিপ — ডুয়েটে দুটো হোস্ট, এককে এক নাম
    if big_title is None and not single:
        cw = int((W - 3 * m) / 2); cy = int(H * 0.10)
        host_chip(d, names[0], cA, m, cy, cw, spk == "A", W)
        host_chip(d, names[1], cB, m + cw + m, cy, cw, spk == "B", W)
    elif big_title is None and single:
        cw = int(W * 0.5); cy = int(H * 0.10)
        host_chip(d, names[0], (vmap or {}).get("S", {}).get("color", _GOLD), (W - cw) // 2, cy, cw, True, W)
    if big_title:
        f = _fnt(F_BOLD, max(46, W // 13)); lines = _wrap(d, big_title, f, W - 2 * m)
        lh = int(f.size * 1.3); ty = H // 2 - len(lines) * lh // 2
        for ln in lines:
            tw = d.textlength(ln, font=f)
            d.text(((W - tw) // 2 + 2, ty + 2), ln, font=f, fill=(0, 0, 0, 180))
            d.text(((W - tw) // 2, ty), ln, font=f, fill=(255, 255, 255, 255)); ty += lh
        if sub:
            sf = _fnt(F_REG, max(28, W // 26))
            for ln in _wrap(d, sub, sf, W - 2 * m):
                tw = d.textlength(ln, font=sf)
                d.text(((W - tw) // 2, ty + 10), ln, font=sf, fill=(120, 200, 255, 255)); ty += int(sf.size * 1.3)
    elif caption:
        accent = (vmap or {}).get(spk, {}).get("color", (255, 255, 255))
        f = _fnt(F_BOLD, max(34, W // 19)); sp = f.getlength(" ")
        words = caption.split(); maxw = W - 2 * m
        rows = [[]]; rw = 0                       # শব্দ-সচেতন র‍্যাপ (হাইলাইটের জন্য)
        for wi, wd in enumerate(words):
            wl = f.getlength(wd)
            if rw + wl > maxw and rows[-1]: rows.append([]); rw = 0
            rows[-1].append((wi, wd)); rw += wl + sp
        lh = int(f.size * 1.34); block = len(rows) * lh
        by2 = int(H * 0.93); by1 = by2 - block - int(H * 0.02)
        d.rectangle([0, by1 - int(lh * 0.5), W, by2 + int(lh * 0.2)], fill=(8, 10, 18, 170))
        d.rectangle([0, by1 - int(lh * 0.5), int(W * 0.018), by2 + int(lh * 0.2)], fill=(*accent, 255))
        ty = by1
        for row in rows:
            rww = sum(f.getlength(w) for _, w in row) + sp * (len(row) - 1)
            x = (W - rww) // 2
            for wi, wd in row:
                active = (wi == hi)
                col = (255, 232, 90, 255) if active else (236, 239, 245, 255)   # সক্রিয় শব্দ = হলুদ
                d.text((x + 2, ty + 2), wd, font=f, fill=(0, 0, 0, 200))
                d.text((x, ty), wd, font=f, fill=col)
                x += f.getlength(wd) + sp
            ty += lh
    _logo(canvas, W, H)
    return canvas.convert("RGB")

def _clip(frame, dur, size, idx, motion=0):
    """জীবন্ত মোশন — ক্লিপভেদে আলাদা: জুম-ইন / প্যান-ডান / প্যান-বাম / প্যান-আপ।"""
    W, H = size; fps = 24; p = TMP / f"f{idx}.png"; frame.save(p); clip = TMP / f"c{idx}.mp4"
    if clip.exists(): clip.unlink()
    df = max(4, int(dur * fps))
    base = "scale=trunc(iw/2)*2:trunc(ih/2)*2,"
    zc = "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
    if motion < 0:           # স্থির (কারাওকে শব্দ-ক্লিপে — জিটার এড়াতে)
        vf = f"scale={W}:{H},setsar=1,format=yuv420p"
        subprocess.run(["ffmpeg", "-y", "-framerate", str(fps), "-loop", "1", "-i", str(p), "-t", f"{dur:.3f}",
                        "-vf", vf, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-r", str(fps), str(clip)],
                       capture_output=True)
        return clip if clip.exists() and clip.stat().st_size > 600 else None
    if motion % 4 == 0:      # ধীর জুম-ইন (কেন্দ্র)
        zp = f"zoompan=z='min(zoom+0.0007,1.12)':{zc}"
    elif motion % 4 == 1:    # প্যান ডানে (হালকা জুম)
        zp = f"zoompan=z=1.10:x='(iw-iw/zoom)*on/{df}':y='ih/2-(ih/zoom/2)'"
    elif motion % 4 == 2:    # প্যান বামে
        zp = f"zoompan=z=1.10:x='(iw-iw/zoom)*(1-on/{df})':y='ih/2-(ih/zoom/2)'"
    else:                    # প্যান উপরে
        zp = f"zoompan=z=1.10:x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*(1-on/{df})'"
    vf = f"{base}{zp}:d={df}:s={W}x{H}:fps={fps},format=yuv420p"
    subprocess.run(["ffmpeg", "-y", "-framerate", str(fps), "-loop", "1", "-i", str(p), "-t", f"{dur:.3f}",
                    "-vf", vf, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-r", str(fps), str(clip)],
                   capture_output=True)
    return clip if clip.exists() and clip.stat().st_size > 800 else None

def say_word(word, persona, dialect="standard-bd"):
    """একটি শব্দ/বাক্য নির্দিষ্ট persona-তে শোনাও (উচ্চারণ-প্যানেলে যাচাইয়ের জন্য)।"""
    r = TMP / "wordtest.mp3"
    if edge_say(tts_clean(word, dialect), persona["voice"], persona["rate"], persona["pitch"], r):
        return r.read_bytes()
    return None

def voice_preview(turns, vmap, names, dialect, single=False, gemini_voices=None):
    """ভিডিওর আগে কণ্ঠ + আঞ্চলিক টান শুনে নাও (ছোট নমুনা)।"""
    if turns:
        sample = turns[:3]
    elif single:
        sample = [("S", f"আমি {names[0]}, আজ একটা মজার বিষয় নিয়ে কথা বলব।")]
    else:
        sample = [("A", f"আমি {names[0]}, কেমন আছ সবাই?"), ("B", f"আর আমি {names[1]}, চলো শুরু করি!")]
    parts = []
    for j, (spk, t) in enumerate(sample):
        h = vmap.get(spk) or list(vmap.values())[0]; r = TMP / f"pv{j}.mp3"
        if gemini_voices:
            gv = gemini_voices.get(spk) or gemini_voices.get("S") or list(gemini_voices.values())[0]
            ok = gemini_say(tts_clean(t, dialect), gv, r)
        else:
            ok = edge_say(tts_clean(t, dialect), h["voice"], h["rate"], h["pitch"], r)
        if ok: parts.append(pad_sil(r, 0.3))
    if not parts: return None
    al = TMP / "pvlist.txt"; al.write_text("".join(f"file '{p}'\n" for p in parts), encoding="utf-8")
    out = TMP / "preview.mp3"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(al),
                    "-c:a", "libmp3lame", "-q:a", "4", str(out)], capture_output=True)
    return out.read_bytes() if out.exists() else None

def build_video(turns, images, size, vmap, names, music_bytes, topic, add_outro=True,
                dialect="standard-bd", bg_mode="stock", mood="calm", single=False,
                karaoke=False, voiceover=None, gemini_voices=None, progress=None):
    if not turns: return None, "কথা নেই"
    seed0 = abs(hash(topic)) % 9000
    def _say(text, h, spk, out):   # ভয়েস ইঞ্জিন রাউটার: Gemini অথবা Edge persona
        t = tts_clean(text, dialect)
        if gemini_voices:
            gv = gemini_voices.get(spk) or gemini_voices.get("S") or list(gemini_voices.values())[0]
            return gemini_say(t, gv, out)
        return edge_say(t, h["voice"], h["rate"], h["pitch"], out)

    def pick_bg(i):
        """ব্যাকগ্রাউন্ড: ইউনিক প্রসিডিউরাল / স্টাইলাইজড স্টক / সাধারণ স্টক।"""
        if bg_mode == "🌌 ইউনিক (প্রসিডিউরাল)":
            return bggen.procedural(size, mood, seed=seed0 + i * 13)
        if images:
            base = images[i % len(images)]
            if bg_mode == "🎨 স্টাইলাইজড (ছবি রূপান্তর)":
                try: return bggen.stylize(base, mood, seed=seed0 + i)
                except Exception: return base
            return base
        return bggen.procedural(size, mood, seed=seed0 + i * 13)  # ছবি না থাকলে ফ্যলব্যাক

    # 🎤 নিজের ভয়েস-ওভার থাকলে: আপলোড অডিওর উপর ক্যাপশন+ছবি+মোশন (Edge বাদ)
    if voiceover:
        vin = TMP / "vo_in"; vin.write_bytes(voiceover); vo = TMP / "vo.mp3"
        subprocess.run(["ffmpeg", "-y", "-i", str(vin), "-ar", "44100", "-ac", "2", str(vo)], capture_output=True)
        total = adur(vo)
        if total < 1: return None, "ভয়েস-ওভার পড়া গেল না (mp3/wav দাও)"
        texts = [t for _, t in turns]; lens = [max(1, len(t)) for t in texts]; tot = sum(lens); cl = []
        for i, t in enumerate(texts):
            if progress: progress(0.1 + 0.7 * i / len(texts), f"ফ্রেম {i+1}/{len(texts)}")
            sdur = max(0.8, total * lens[i] / tot); bg = pick_bg(i + 1); dw = t.split()
            if karaoke and 2 <= len(dw) <= 16 and sdur / len(dw) >= 0.2:
                wl = [max(1, len(w)) for w in dw]; wt = sum(wl)
                for wi in range(len(dw)):
                    fr = render_frame(bg, t, size, spk="S", vmap={"S": {"color": _GOLD}}, names=names, single=True, hi=wi)
                    cc = _clip(fr, max(0.18, sdur * wl[wi] / wt), size, f"vo{i}w{wi}", motion=-1)
                    if cc: cl.append(cc)
            else:
                fr = render_frame(bg, t, size, spk="S", vmap={"S": {"color": _GOLD}}, names=names, single=True)
                cc = _clip(fr, sdur, size, f"vo{i}", motion=i + 1)
                if cc: cl.append(cc)
        if not cl: return None, "ফ্রেম হয়নি"
        if progress: progress(0.85, "জোড়া হচ্ছে...")
        lst = TMP / "vlist.txt"; lst.write_text("".join(f"file '{c}'\n" for c in cl), encoding="utf-8")
        sil = TMP / "silent.mp4"
        if sil.exists(): sil.unlink()
        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(sil)], capture_output=True)
        if not sil.exists():
            subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(sil)], capture_output=True)
        fin = TMP / "final.mp4"
        if fin.exists(): fin.unlink()
        if music_bytes:
            mp = TMP / "music_in"; mp.write_bytes(music_bytes)
            subprocess.run(["ffmpeg", "-y", "-i", str(sil), "-i", str(vo), "-stream_loop", "-1", "-i", str(mp),
                            "-filter_complex", "[2:a]volume=0.15[m];[1:a]volume=1.0[v];[v][m]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-16:TP=-1.5[a]",
                            "-map", "0:v", "-map", "[a]", "-shortest", "-c:v", "copy", "-c:a", "aac", str(fin)], capture_output=True)
        else:
            subprocess.run(["ffmpeg", "-y", "-i", str(sil), "-i", str(vo), "-map", "0:v", "-map", "1:a", "-shortest", "-c:v", "copy", "-c:a", "aac", str(fin)], capture_output=True)
        if fin.exists() and fin.stat().st_size > 2000:
            if progress: progress(1.0, "শেষ!")
            return fin.read_bytes(), f"{len(texts)} বাক্য · {adur(fin):.0f} সে · 🎤 নিজের ভয়েস"
        return None, "ভিডিও হয়নি"

    sub_hook = f"{names[0]}-র বর্ণনা" if single else f"{names[0]} ও {names[1]}-র আড্ডা"
    out_voice = vmap.get("S") or vmap.get("B") or list(vmap.values())[0]
    clips, segs = [], []
    hf = render_frame(pick_bg(0), "", size, vmap=vmap, names=names, single=single, big_title=topic[:60], sub=sub_hook)
    c = _clip(hf, 2.2, size, "hook", motion=0)
    if c: clips.append(c); segs.append(("sil", 2.2))
    for i, (spk, text) in enumerate(turns):
        nm = names[0] if spk in ("A", "S") else names[1]
        if progress: progress(0.1 + 0.7 * i / len(turns), f"কণ্ঠ {i+1}/{len(turns)} ({nm})")
        h = vmap.get(spk) or list(vmap.values())[0]; raw = TMP / f"a{i}_raw.mp3"
        if not _say(text, h, spk, raw): continue
        gap = 0.5 if (i + 1) % 3 == 0 else 0.3      # প্রতি ৩য় পালায় একটু লম্বা শ্বাস-বিরতি
        seg = pad_sil(raw, gap)
        dur = max(1.0, adur(seg))
        bg = pick_bg(i + 1)
        dw = text.split()
        # 🌟 কারাওকে: যে শব্দ বলছে সেটাই জ্বলবে — শব্দ-প্রতি ক্লিপ (অডিও পুরো পালায় একবার)
        if karaoke and 2 <= len(dw) <= 16 and dur / len(dw) >= 0.2:
            lens = [max(1, len(w)) for w in dw]; tot = sum(lens); made = 0
            for wi in range(len(dw)):
                wdur = max(0.18, dur * lens[wi] / tot)
                fr = render_frame(bg, text, size, spk=spk, vmap=vmap, names=names, single=single, hi=wi)
                cc = _clip(fr, wdur, size, f"{i}w{wi}", motion=-1)
                if cc: clips.append(cc); made += 1
            if made:
                segs.append((str(seg), dur)); continue   # পুরো পালার অডিও একবার
        fr = render_frame(bg, text, size, spk=spk, vmap=vmap, names=names, single=single)
        cc = _clip(fr, dur, size, i, motion=i + 1)
        if cc: clips.append(cc); segs.append((str(seg), dur))
    if add_outro:
        of = render_frame(pick_bg(len(turns) + 1), "", size, vmap=vmap, names=names, single=single,
                          big_title="ভালো লাগলে শেয়ার করো", sub="👍 লাইক · 💬 কমেন্ট · 🔔 ফলো")
        oseg = TMP / "aout.mp3"
        if _say("ভালো লাগলে লাইক আর শেয়ার করতে ভুলো না। কমেন্টে তোমার মত জানাও।",
                out_voice, ("S" if single else "B"), oseg):
            od = max(2.5, adur(oseg)); c = _clip(of, od, size, "out", motion=2)
            if c: clips.append(c); segs.append((str(oseg), od))
    if not clips: return None, "ফ্রেম হয়নি"
    if progress: progress(0.85, "ভিডিও জোড়া হচ্ছে...")
    lst = TMP / "vlist.txt"; lst.write_text("".join(f"file '{c}'\n" for c in clips), encoding="utf-8")
    silent = TMP / "silent.mp4"
    if silent.exists(): silent.unlink()
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(silent)], capture_output=True)
    if not silent.exists():
        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(silent)], capture_output=True)
    aparts = []
    for kind, dur in segs:
        if kind == "sil":
            sp = TMP / f"sil{len(aparts)}.mp3"; mksil(sp, dur); aparts.append(sp)
        else: aparts.append(Path(kind))
    alist = TMP / "alist.txt"; alist.write_text("".join(f"file '{a}'\n" for a in aparts), encoding="utf-8")
    voicetrack = TMP / "voice.mp3"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(alist), "-c:a", "libmp3lame", "-q:a", "4", str(voicetrack)], capture_output=True)
    final = TMP / "final.mp4"
    if final.exists(): final.unlink()
    if music_bytes:
        mp = TMP / "music_in"; mp.write_bytes(music_bytes)
        subprocess.run(["ffmpeg", "-y", "-i", str(silent), "-i", str(voicetrack), "-stream_loop", "-1", "-i", str(mp),
                        "-filter_complex", "[2:a]volume=0.16[m];[1:a]volume=1.0[v];[v][m]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-16:TP=-1.5[a]",
                        "-map", "0:v", "-map", "[a]", "-shortest", "-c:v", "copy", "-c:a", "aac", str(final)], capture_output=True)
    else:
        subprocess.run(["ffmpeg", "-y", "-i", str(silent), "-i", str(voicetrack), "-map", "0:v", "-map", "1:a",
                        "-af", "loudnorm=I=-16:TP=-1.5", "-shortest", "-c:v", "copy", "-c:a", "aac", str(final)], capture_output=True)
    if final.exists() and final.stat().st_size > 2000:
        if progress: progress(1.0, "শেষ!")
        return final.read_bytes(), f"{len(turns)} পালা · {adur(final):.0f} সে"
    return None, "ভিডিও হয়নি"

# ════════════ পার্সিস্টেন্স ════════════
def _hf():
    from huggingface_hub import HfApi
    return HfApi(token=os.environ.get("HF_TOKEN"))
VID_DIR = "videos/adda"   # ডেটাসেটে ভিডিও জমার ফোল্ডার (☁️ স্থায়ী)
def save_video_cloud(video_bytes, topic):
    nm = f"{VID_DIR}/{time.strftime('%Y%m%d_%H%M%S')}_{re.sub(r'[^A-Za-z0-9ঀ-৿]','',topic)[:18] or 'video'}.mp4"
    try:
        _hf().upload_file(path_or_fileobj=video_bytes, path_in_repo=nm, repo_id=DATA_REPO, repo_type="dataset")
        return nm
    except Exception:
        return None
def list_saved_videos():
    try:
        return sorted([f for f in _hf().list_repo_files(DATA_REPO, repo_type="dataset")
                       if f.startswith(VID_DIR + "/") and f.endswith(".mp4")], reverse=True)
    except Exception:
        return []
def load_saved_video(path):
    try:
        from huggingface_hub import hf_hub_download
        return Path(hf_hub_download(DATA_REPO, path, repo_type="dataset", token=os.environ.get("HF_TOKEN"))).read_bytes()
    except Exception:
        return None
def _ds_load(path, default):
    try:
        from huggingface_hub import hf_hub_download
        p = hf_hub_download(DATA_REPO, path, repo_type="dataset", token=os.environ.get("HF_TOKEN"))
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception: return default
def _ds_save(path, data):
    try:
        b = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        _hf().upload_file(path_or_fileobj=b, path_in_repo=path, repo_id=DATA_REPO, repo_type="dataset"); return True
    except Exception: return False
PRON_PATH = "adda_pron.json"; PROJ_PATH = "adda_projects.json"

# একক বর্ণনা (single voice mode)
def write_narration(topic, words_n, engine, dialect):
    reg = DIALECT_PROMPT.get(dialect, "")
    sysm = ("তুমি বাংলা ভিডিও-বর্ণনাকারী — মানুষের মতো ক্যাজুয়াল, প্রাণবন্ত। প্রথম বাক্যে হুক, "
            "গল্পের মতো প্রবাহ, ভিউ ধরে রাখা, শেষে দর্শকের জন্য প্রশ্ন। বুলেট/বোল্ড/শিরোনাম নয়।")
    if reg: sysm += " " + reg
    p = (f"টপিক: {topic}\n{words_n} শব্দের ফেসবুক ভিডিও বর্ণনা লেখো — শুধু বর্ণনার টেক্সট।"
         + (f"\n★ {reg}" if reg else ""))
    txt, name = llm(p, sysm, 0.9, engine, mt=max(700, words_n * 4 + 300))
    txt = re.sub(r'\*\*([^*]+)\*\*', r'\1', txt); txt = re.sub(r'^\s*[-•*#]\s*', '', txt, flags=re.M)
    return txt.strip(), name

def split_narration(text):
    parts = re.split(r'(?<=[।!?\n])\s*', text)
    return [("S", s.strip()) for s in parts if s.strip() and re.search(r'[ঀ-৿]', s)]

# ════════════ UI ════════════
st.set_page_config(page_title="পাঠ্য'র আড্ডা — দুই-কণ্ঠের AI পডকাস্ট", page_icon="🎙️", layout="wide")
st.markdown("""<style>.stApp{background:#0d1117;color:#e6edf3}h1,h2,h3{color:#58a6ff}
.stButton>button{background:#21262d;border:1px solid #30363d;color:#e6edf3;border-radius:8px;font-weight:600}
.stButton>button:hover{border-color:#58a6ff}</style>""", unsafe_allow_html=True)
st.title("🎙️ পাঠ্য'র আড্ডা — দুই-কণ্ঠের AI পডকাস্ট রিলস")
st.caption("টপিক দাও → দুজন হোস্ট নিজেদের মধ্যে আড্ডায় ব্যাখ্যা করে → সিংক ক্যাপশন + ছবি → ফেসবুক রিলস। বাংলায় ইউনিক ফরম্যাট।")
st.markdown("🔗 **অন্য স্টুডিও:** [📝 কন্টেন্ট](https://nazmulmondol45-fb-content-studio.hf.space) · [🎬 রিল](https://nazmulmondol45-fb-video-studio.hf.space) · [🎙️ আড্ডা](https://nazmulmondol28-adda-studio.hf.space) · [🎨 কোট](https://nazmulmondoldu-quote-studio.hf.space) · [📖 কবিতা](https://nazmulmondoldu-kobita-studio.hf.space) · [🎵 সুর](https://nazmulmondoldu-sur-studio.hf.space)")

if "pron_map" not in st.session_state:
    st.session_state["pron_map"] = _ds_load(PRON_PATH, {}).get("map", {})
for k, v in {"dia": "", "eng": "", "video": None}.items():
    st.session_state.setdefault(k, v)

topic = st.text_area("✍️ টপিক / আইডিয়া", height=78,
                     placeholder="যেমন: ব্ল্যাকহোলের ভেতরে গেলে কী হয় · স্টাক্সনেট ভাইরাস · ঘুম কেন দরকার")
with st.expander("🎙️ অডিও থেকে স্ক্রিপ্ট (Cloudflare Whisper)", expanded=False):
    st.caption("অডিও আপলোড → বাংলা স্ক্রিপ্ট (নিচের স্ক্রিপ্ট-বক্সে বসবে; একক মোডে সরাসরি, ডুয়েটে `নাম: কথা` করে নাও)।")
    _ia = st.file_uploader("🔊 অডিও (mp3/wav/m4a)", type=["mp3", "wav", "m4a", "ogg"], key="ingest_au")
    if st.button("📝 অডিও → বাংলা স্ক্রিপ্ট"):
        if not _ia: st.warning("অডিও দাও")
        elif not os.environ.get("CF_API_TOKEN"): st.error("Cloudflare secret নেই")
        else:
            with st.spinner("🎙️ ট্রান্সক্রাইব..."): _tx = cf_transcribe(_ia.read())
            if _tx:
                with st.spinner("✍️ শুদ্ধ বাংলায়..."): st.session_state.dia = to_bangla(_tx)
                st.success("✅ স্ক্রিপ্ট তৈরি — নিচে বসেছে"); st.rerun()
            else: st.error("ট্রান্সক্রাইব হয়নি")
c1, c2, c3, c4 = st.columns(4)
engine = c1.selectbox("🧠 ইঞ্জিন", ENGINES)
voice_mode = c2.selectbox("🎚️ ভয়েস মোড", ["👥 ডুয়েট (২ কণ্ঠ)", "🎙️ একক (বর্ণনাকারী)"])
SINGLE = voice_mode.startswith("🎙️")
turns_n = c3.select_slider("💬 পালা/দৈর্ঘ্য", [6, 8, 10, 12, 16, 20, 26, 32, 40], value=10)
na = c4.text_input("নাম ১ / বর্ণনাকারী", "রাহুল")
# persona নির্বাচন
pc1, pc2, pc3 = st.columns(3)
if SINGLE:
    pa_label = pc1.selectbox("🎙️ কণ্ঠ (persona)", list(PERSONAS.keys()), index=list(PERSONAS).index(_MALE_DEF))
    pb_label = _FEM_DEF; nb = na
else:
    pa_label = pc1.selectbox("🧔 হোস্ট ১ কণ্ঠ", list(PERSONAS.keys()), index=list(PERSONAS).index(_MALE_DEF))
    pb_label = pc2.selectbox("👩 হোস্ট ২ কণ্ঠ", list(PERSONAS.keys()), index=list(PERSONAS).index(_FEM_DEF))
    nb = pc3.text_input("নাম ২", "মীরা")
VMAP = {"S": PERSONAS[pa_label]} if SINGLE else {"A": PERSONAS[pa_label], "B": PERSONAS[pb_label]}
NAMES = (na.strip() or "রাহুল", nb.strip() or "মীরা")
ve = st.selectbox("🗣️ ভয়েস ইঞ্জিন",
    ["🎙️ Edge (উপরের persona কণ্ঠ)", "✨ Gemini TTS (AI কণ্ঠ — ৪টি Gemini কি রোটেট)"],
    help="Edge = উপরের persona কণ্ঠ। ✨ Gemini = তোমার ৪টি Gemini API কি রোটেট করে চলবে (একটার কোটা শেষ হলে পরেরটা)। বাংলায় Gemini মাঝে মাঝে দুর্বল উচ্চারণ দেয়, তবে pron-engine সামলায়। 🎤 ভয়েস-ওভার আপলোড দিলে দুটোই বাদ।")
GEMINI_MAP = None
if ve.startswith("✨"):
    _gvk = list(GEMINI_TTS_VOICES.keys())
    if SINGLE:
        g1 = st.selectbox("✨ Gemini কণ্ঠ", _gvk, index=0)
        GEMINI_MAP = {"S": GEMINI_TTS_VOICES[g1]}
    else:
        _gc = st.columns(2)
        g1 = _gc[0].selectbox("✨ হোস্ট ১ Gemini কণ্ঠ", _gvk, index=0)
        g2 = _gc[1].selectbox("✨ হোস্ট ২ Gemini কণ্ঠ", _gvk, index=3)
        GEMINI_MAP = {"A": GEMINI_TTS_VOICES[g1], "B": GEMINI_TTS_VOICES[g2]}
c5, c6, c7, c8 = st.columns(4)
mode = c5.selectbox("🎭 কথোপকথনের ধরন", list(MODES.keys()))
DIALECTS = {"🇧🇩 প্রমিত": "standard-bd", "🏙️ ঢাকাইয়া": "dhaka", "⛰️ সিলেটি": "sylhet",
            "🌊 চাটগাঁইয়া": "chittagong", "🌾 রংপুরি": "rangpur", "🏞️ রাজশাহী": "rajshahi", "🛶 নোয়াখালী": "noakhali"}
dialect_label = c6.selectbox("🗣️ আঞ্চলিক ভাষা", list(DIALECTS.keys()))
MOOD_LABELS = {"🕊️ শান্ত": "calm", "🎬 এপিক": "epic", "🕵️ রহস্য": "mystery",
               "😊 প্রাণবন্ত": "happy", "💔 বিষণ্ণ": "sad", "🪕 ফোক/বাউল": "folk"}
mood_label = c7.selectbox("🎨 মুড (সুর+ব্যাকগ্রাউন্ড)", list(MOOD_LABELS.keys()))
# প্ল্যাটফর্ম → আকার (ডিফল্ট ফেসবুক রিলস)
PLATFORMS = {
    "📘 ফেসবুক রিলস (৯:১৬)": (1080, 1920), "📘 ফেসবুক ফিড (১:১)": (1080, 1080),
    "📘 ফেসবুক/ইউটিউব (১৬:৯)": (1920, 1080), "▶️ ইউটিউব শর্টস (৯:১৬)": (1080, 1920),
    "📸 ইনস্টাগ্রাম (৪:৫)": (1080, 1350), "🎵 টিকটক (৯:১৬)": (1080, 1920),
}
plat = c8.selectbox("📱 প্ল্যাটফর্ম", list(PLATFORMS.keys()))
SIZE = PLATFORMS[plat]
c9, c10, c11 = st.columns(3)
bg_mode = c9.selectbox("🖼️ ব্যাকগ্রাউন্ড", ["📷 স্টক ছবি", "🎨 স্টাইলাইজড (ছবি রূপান্তর)", "🌌 ইউনিক (প্রসিডিউরাল)"])
n_img = c10.slider("🖼️ অটো-ছবি", 0, 8, 5)
add_outro = c11.toggle("📣 আউটরো", True)
cm1, cm2 = st.columns(2)
auto_music = cm1.toggle("🎵 অটো সুর (টপিক-মুড ব্যাকগ্রাউন্ড মিউজিক)", True)
karaoke = cm2.toggle("🌟 কারাওকে ক্যাপশন (যে শব্দ বলছে সেটা জ্বলবে — রিটেনশন বাড়ায়)", True)
ups = st.file_uploader("📥 তোমার ছবি (ঐচ্ছিক)", type=["jpg", "jpeg", "png"], accept_multiple_files=True)
music = st.file_uploader("🎵 নিজের মিউজিক (ঐচ্ছিক — দিলে অটো সুর বাদ)", type=["mp3", "m4a", "wav"])
voiceover = st.file_uploader("🎤 নিজের ভয়েস-ওভার আপলোড (Google AI Studio/রেকর্ড — একাধিক দিলে ক্রমানুসারে অটো-সিংক হয়ে একটানা বসবে; দিলে Edge/Gemini বাদ)", type=["mp3", "wav", "m4a"], accept_multiple_files=True)

def _parse_turns():
    return split_narration(st.session_state.dia or "") if SINGLE else \
        parse_dialogue(st.session_state.dia or "", NAMES[0], NAMES[1])

b1, b2 = st.columns(2)
if b1.button("📝 ১. স্ক্রিপ্ট লেখাও", use_container_width=True):
    if not topic.strip(): st.warning("টপিক দাও")
    else:
        with st.spinner("✍️ স্ক্রিপ্ট সাজাচ্ছি..."):
            if SINGLE:
                d, name = write_narration(topic.strip(), turns_n * 18, engine, DIALECTS[dialect_label])
            else:
                d, name = write_dialogue(topic.strip(), turns_n, engine, NAMES[0], NAMES[1], mode, DIALECTS[dialect_label])
            st.session_state.dia = d; st.session_state.eng = name
if st.session_state.dia:
    _lbl = "📝 বর্ণনা (এডিট করতে পারো)" if SINGLE else "📝 আড্ডা (এডিট — `নাম: কথা`)"
    st.session_state.dia = st.text_area(_lbl, st.session_state.dia, height=240)
    st.caption(f"✍️ {st.session_state.eng}")
    if st.button("🎧 ভয়েস প্রিভিউ (ভিডিওর আগে শুনে নাও)", use_container_width=True):
        with st.spinner("🎙️ নমুনা বানাচ্ছি..."):
            pv = voice_preview(_parse_turns(), VMAP, NAMES, DIALECTS[dialect_label], single=SINGLE, gemini_voices=GEMINI_MAP)
        if pv: st.audio(pv, format="audio/mp3")
        else: st.error("প্রিভিউ হয়নি")

if b2.button("🎬 ২. ভিডিও বানাও", type="primary", use_container_width=True):
    turns = _parse_turns()
    if not turns: st.warning("আগে স্ক্রিপ্ট লেখাও")
    else:
        imgs = []
        if n_img > 0:
            with st.spinner("🖼️ কপিরাইট-ফ্রি ছবি আনছি..."):
                for kw in img_keywords(topic.strip() or "conversation", engine):
                    if len(imgs) >= n_img: break
                    imgs += fetch_images(kw, max(1, n_img - len(imgs)), vertical=(SIZE[1] > SIZE[0]))
        for f in (ups or []):
            try: imgs.append(Image.open(f).convert("RGB"))
            except Exception: pass
        mood = MOOD_LABELS[mood_label]
        # অটো সুর — নিজের মিউজিক না দিলে টপিক-মুড অনুযায়ী সুর-ইঞ্জিন বানাবে
        mus_bytes = music.read() if music else None
        if mus_bytes is None and auto_music:
            with st.spinner("🎵 টপিক-মুড অনুযায়ী সুর বানাচ্ছি (সুর-ইঞ্জিন)..."):
                try: mus_bytes = surgen.generate(mood, seconds=45, seed=abs(hash(topic)) % 9000)
                except Exception: mus_bytes = None
        pbar = st.progress(0.0, "শুরু...")
        with st.spinner("🎬 ভিডিও বানাচ্ছি..."):
            vid, info = build_video(turns, imgs, SIZE, VMAP, NAMES,
                                    mus_bytes, topic.strip(), add_outro,
                                    dialect=DIALECTS[dialect_label], bg_mode=bg_mode, mood=mood,
                                    single=SINGLE, karaoke=karaoke,
                                    voiceover=merge_audios([f.read() for f in voiceover]) if voiceover else None,
                                    gemini_voices=GEMINI_MAP,
                                    progress=lambda v, m: pbar.progress(min(1.0, v), m))
        if vid: st.session_state.video = vid; st.success(f"✅ {info}")
        else: st.error(f"ব্যর্থ: {info}")

if st.session_state.video:
    _vc = st.columns([1, 1.1, 1])      # ভার্টিকাল ভিডিও মাঝে ছোট করে (ফুল-স্ক্রিন বড় না হয়ে)
    with _vc[1]:
        st.video(st.session_state.video)
        st.download_button("⬇️ ভিডিও ডাউনলোড", st.session_state.video, file_name="adda_reel.mp4", mime="video/mp4", use_container_width=True)
        if st.button("💾 ☁️ ক্লাউডে সেভ করো (যাতে হারিয়ে না যায়)", use_container_width=True):
            with st.spinner("☁️ সেভ হচ্ছে..."):
                nm = save_video_cloud(st.session_state.video, (topic or "video").strip())
            st.success("✅ ☁️ সেভ হলো — নিচের '📂 সেভড ভিডিও'-তে পাবে" if nm else "সেভ হয়নি (HF_TOKEN?)")

with st.expander("📂 আমার সেভড ভিডিও (☁️ স্থায়ী — পরে নামাও)"):
    st.caption("ভিডিও Space-এর temp-এ হারিয়ে যায়; এখানে ☁️ সেভ করলে ডেটাসেটে স্থায়ী থাকে। গুরুত্বপূর্ণটা লোকালেও নামিয়ে রেখো।")
    if st.button("🔄 তালিকা রিফ্রেশ", key="vid_refresh"):
        st.session_state["saved_vids"] = list_saved_videos()
    sv = st.session_state.get("saved_vids")
    if sv is None: sv = list_saved_videos(); st.session_state["saved_vids"] = sv
    if not sv: st.info("এখনো কোনো ভিডিও ☁️ সেভ করোনি।")
    else:
        pick = st.selectbox("📹 সেভড ভিডিও বাছো", sv)
        if st.button("⬇️ এই ভিডিও আনো", use_container_width=True):
            with st.spinner("☁️ থেকে আনছি..."):
                vb = load_saved_video(pick)
            if vb:
                st.video(vb)
                st.download_button("⬇️ ডাউনলোড", vb, file_name=pick.split("/")[-1], mime="video/mp4", use_container_width=True)
            else: st.error("আনতে পারিনি")

with st.expander(f"🗣️ উচ্চারণ-সংশোধন ({len(st.session_state.get('pron_map') or {})}টি · ☁️ স্থায়ী)"):
    st.caption("Edge ভুল পড়লে `ভুল=শুদ্ধ` (প্রতি লাইনে)। যেমন দাশ=দাশ্ · বিজ্ঞান=বিগ্‌গ্যান।")
    # 🔊 শব্দ শুনে যাচাই — কোন বানানে ঠিক শোনায় পরখ করো, তারপর বসাও
    hc1, hc2 = st.columns([3, 1])
    test_w = hc1.text_input("🔊 শব্দ/বানান শুনে দেখো", placeholder="দাশ্‌শ", key="hear_w")
    if hc2.button("🔊 শুনি", use_container_width=True):
        if test_w.strip():
            with st.spinner("🎙️..."):
                wb = say_word(test_w.strip(), PERSONAS[pa_label], DIALECTS[dialect_label])
            if wb: st.audio(wb, format="audio/mp3")
            else: st.error("শোনানো গেল না")
        else: st.warning("শব্দ লেখো")
    cur = st.session_state.get("pron_map") or {}
    txt = st.text_area("ভুল=শুদ্ধ", "\n".join(f"{k}={v}" for k, v in cur.items()), height=120)
    if st.button("💾 সেভ (☁️)", use_container_width=True):
        nm = {}
        for ln in txt.splitlines():
            if "=" in ln:
                k, v = ln.split("=", 1)
                if k.strip() and v.strip(): nm[k.strip()] = v.strip()
        st.session_state["pron_map"] = nm
        st.success(f"✅ {len(nm)}টি সেভ {'(☁️)' if _ds_save(PRON_PATH, {'map': nm}) else '(সেশন)'}")

with st.expander("💾 প্রজেক্ট সেভ/লোড"):
    projs = _ds_load(PROJ_PATH, {"items": []}).get("items", [])
    p1, p2 = st.columns(2)
    nm = p1.text_input("নাম", value=(topic[:30] if topic else ""))
    if p1.button("💾 সেভ", use_container_width=True):
        projs.append({"name": nm or f"adda{len(projs)+1}", "topic": topic, "dia": st.session_state.dia, "t": time.strftime("%Y-%m-%d %H:%M")})
        st.success("✅ সেভ" if _ds_save(PROJ_PATH, {"items": projs}) else "সেভ হয়নি")
    if projs:
        pick = p2.selectbox("📂 লোড", ["—"] + [f"{p['name']} ({p.get('t','')})" for p in projs])
        if p2.button("📂 লোড", use_container_width=True) and pick != "—":
            p = projs[[f"{x['name']} ({x.get('t','')})" for x in projs].index(pick)]
            st.session_state.dia = p.get("dia", ""); st.rerun()
