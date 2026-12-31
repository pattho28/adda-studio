# -*- coding: utf-8 -*-
"""bggen — ইউনিক ব্যাকগ্রাউন্ড। দুই পথ:
  1) procedural() — সম্পূর্ণ নিজস্ব মেশ-গ্রেডিয়েন্ট/পার্টিকেল (কপিরাইট-শূন্য, প্রতিবার আলাদা)
  2) stylize() — স্টক ছবিকে ভারী রূপান্তর (ডুওটোন+গ্রেইন+ভিনিয়েট+গ্রেডিয়েন্ট-ম্যাপ) →
     মূল স্টক ছবির মতো আর দেখায় না, তাই ইউনিক ও 'AI/স্টক' ছাপ থাকে না।
"""
from __future__ import annotations
import random, math
from PIL import Image, ImageDraw, ImageFilter, ImageChops, ImageOps

# মুড → রঙ-প্যালেট (গাঢ়→হালকা)
PALETTES = {
    "calm":    [(10, 22, 40), (24, 58, 92), (60, 120, 160)],
    "sad":     [(14, 14, 28), (40, 34, 66), (90, 70, 120)],
    "epic":    [(8, 10, 16), (60, 24, 24), (150, 90, 40)],
    "mystery": [(6, 14, 18), (16, 50, 54), (40, 110, 100)],
    "happy":   [(18, 14, 30), (90, 40, 90), (220, 120, 90)],
    "folk":    [(20, 16, 8), (80, 50, 20), (170, 120, 50)],
}

def _lerp(a, b, t): return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))

def procedural(size, mood="calm", seed=0):
    """নিজস্ব মেশ-গ্রেডিয়েন্ট ব্যাকগ্রাউন্ড — ছোট ক্যানভাসে ব্লব এঁকে ব্লার+আপস্কেল।"""
    W, H = size; rng = random.Random(seed)
    pal = PALETTES.get(mood, PALETTES["calm"])
    sw, sh = 64, int(64 * H / W) or 64
    small = Image.new("RGB", (sw, sh), pal[0]); d = ImageDraw.Draw(small)
    # ভার্টিকাল বেস-গ্রেডিয়েন্ট
    for y in range(sh):
        d.line([(0, y), (sw, y)], fill=_lerp(pal[0], pal[1], y / sh))
    # র‍্যান্ডম রঙিন ব্লব
    for _ in range(rng.randint(5, 8)):
        cx, cy = rng.randint(0, sw), rng.randint(0, sh)
        r = rng.randint(sw // 5, sw // 2)
        col = _lerp(pal[1], pal[2], rng.random())
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)
    big = small.resize((W, H), Image.BICUBIC).filter(ImageFilter.GaussianBlur(W // 18))
    return _grain(_vignette(big), 10)

def _vignette(img):
    W, H = img.size
    mask = Image.new("L", (W, H), 0); d = ImageDraw.Draw(mask)
    d.ellipse([-W // 4, -H // 4, W + W // 4, H + H // 4], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(W // 8))
    dark = Image.new("RGB", (W, H), (0, 0, 0))
    return Image.composite(img, dark, mask)

def _grain(img, amount=12):
    import os
    W, H = img.size
    noise = Image.effect_noise((W, H), amount).convert("RGB")
    return ImageChops.overlay(img, noise) if amount else img

def stylize(photo, mood="calm", seed=0):
    """স্টক ছবিকে ইউনিক করে: গ্রেস্কেল → ডুওটোন (প্যালেট) → ভিনিয়েট → গ্রেইন।"""
    pal = PALETTES.get(mood, PALETTES["calm"])
    g = ImageOps.grayscale(photo)
    g = ImageOps.autocontrast(g, cutoff=2)
    # ডুওটোন: কালো→pal[1], সাদা→pal[2]
    duo = ImageOps.colorize(g, black=pal[1], white=pal[2], mid=_lerp(pal[1], pal[2], 0.5))
    duo = Image.blend(photo.convert("RGB").filter(ImageFilter.GaussianBlur(2)), duo, 0.72)
    return _grain(_vignette(duo), 8)
