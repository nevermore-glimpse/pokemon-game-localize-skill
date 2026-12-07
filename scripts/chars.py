# -*- coding: utf-8 -*-
"""剧情文本角色卡：扫说话人 → 生成角色卡骨架 → 校验。"""
import os
import re

import common as CM

_NAME = r"[A-ZÄÖÜ][\wÄÖÜäöüß'’\-]*(?:\s+(?:von|van|de|der|die|das)?\s*[A-ZÄÖÜ][\wÄÖÜäöüß'’\-]*){0,2}"
_SPEAK_RE = re.compile(r"^\s*(?:\\c\[\d+\])?\s*(?:\\xn\[([^\]]+)\])?\s*(" + _NAME + r")\s*[:：]\s*(.+)$")
_TAG_RE = re.compile(r"^\s*\\(?:xn|tg)\[([^\]]+)\]\s*(.+)$")
_BRACKET_RE = re.compile(r"^\s*【([^】]{1,24})】\s*(.+)$")

_BAD_NAMES = {
    "hallo", "hi", "hey", "ja", "nein", "aber", "also", "dann", "doch",
    "bitte", "danke", "nun", "gut", "ok", "okay", "was", "wie", "wer",
    "wo", "wann", "warum", "ach", "oh", "ohh", "hmm", "hm", "na",
    "hello", "yes", "no", "but", "well", "wait", "what", "why",
}


def event_file(game):
    for d in CM.text_dirs(game):
        p = os.path.join(d, "EVENT_TEXTS.txt")
        if os.path.isfile(p):
            return p
    return ""


def _speaker(line):
    s = line.strip()
    m = _SPEAK_RE.match(s)
    if m:
        tag, name, rest = m.group(1), m.group(2), m.group(3)
        name = (tag or name).strip()
        if name and name.lower() not in _BAD_NAMES and len(rest.strip()) >= 2:
            # 冒号前不能像一整句（避免把 "Ich sagte: ..." 当人名）
            if len(name.split()) <= 3:
                return name, rest.strip()
    m = _TAG_RE.match(s)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    m = _BRACKET_RE.match(s)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return "", s


def scan(game, limit_samples=12):
    path = event_file(game)
    if not path:
        CM.die("没找到 EVENT_TEXTS.txt，请先跑 `pkmn.py extract`")
    _lines, entries, _special, _nl = CM.text_entries(path)
    data = {}
    for _ln, src in entries:
        name, body = _speaker(src)
        if not name:
            continue
        rec = data.setdefault(name, {"count": 0, "samples": []})
        rec["count"] += 1
        if len(rec["samples"]) < limit_samples and len(body) >= 4:
            rec["samples"].append(body[:220])
    out = {"event_file": path, "speakers": data,
           "total_lines": len(entries), "named_lines": sum(
               v["count"] for v in data.values())}
    p = os.path.join(CM.state_dir(game), "chars", "speakers.json")
    CM.json_write(p, out)
    return out, p


def _importance(count, top):
    if top or count >= 100:
        return "major"
    if count >= 20:
        return "supporting"
    return "minor"


def init_cards(game, force=False):
    sp_path = os.path.join(CM.state_dir(game), "chars", "speakers.json")
    data = CM.json_read(sp_path, {})
    if not data:
        data, _ = scan(game)
    speakers = data.get("speakers") or {}
    order = sorted(speakers.items(), key=lambda kv: -kv[1]["count"])
    top = {n for n, _ in order[:12]}
    cards_path = os.path.join(CM.state_dir(game), "chars", "characters.json")
    old = CM.json_read(cards_path, [])
    old_by = {str(c.get("name") or ""): c for c in old} if isinstance(old, list) else {}

    cards = []
    for name, rec in order:
        if name in old_by and not force:
            cards.append(old_by[name])
            continue
        samples = rec.get("samples") or []
        cards.append({
            "schema_version": "vn-localize-card-v1",
            "name": name,
            "aliases": [],
            "importance": _importance(rec["count"], name in top),
            "oneLiner": "",
            "persona": {
                "personality": [],
                "speech_style": "",
                "background": "",
                "evidence": samples[:8],
            },
            "voice": {"timbre": "", "pace": "", "accent": ""},
            "translation_rules": {
                "name_policy": "",
                "honorific": {},
                "tone": "",
                "forbidden": [],
                "consistency_notes": "",
            },
            "description": "",
            "personality": "",
            "scenario": "",
            "first_mes": "",
            "mes_example": "",
            "character_book": {
                "name": "",
                "entries": [],
            },
        })
    CM.json_write(cards_path, cards)
    return cards_path, len(cards)


def validate(game):
    p = os.path.join(CM.state_dir(game), "chars", "characters.json")
    cards = CM.json_read(p, [])
    problems = []
    if not isinstance(cards, list) or not cards:
        return {"ok": False, "problems": [{"name": "", "issue": "没有角色卡"}]}
    seen = {}
    for c in cards:
        name = str(c.get("name") or "").strip()
        if not name:
            problems.append({"name": "", "issue": "缺少 name"})
            continue
        low = name.lower()
        if low in seen:
            problems.append({"name": name, "issue": "重名"})
        seen[low] = 1
        persona = c.get("persona") or {}
        rules = c.get("translation_rules") or {}
        if not str(c.get("oneLiner") or "").strip():
            problems.append({"name": name, "issue": "oneLiner 为空"})
        if not persona.get("personality"):
            problems.append({"name": name, "issue": "persona.personality 为空"})
        if not str(persona.get("speech_style") or "").strip():
            problems.append({"name": name, "issue": "speech_style 为空"})
        if not str(rules.get("name_policy") or "").strip():
            problems.append({"name": name, "issue": "name_policy 为空"})
        ev = persona.get("evidence") or []
        if not ev:
            problems.append({"name": name, "issue": "没有原文证据（evidence）"})
        for s in ev:
            if re.search(r"[\u4e00-\u9fff]", str(s or "")):
                problems.append({"name": name,
                                 "issue": "evidence 必须是原文，不能放中文"})
                break
    return {"ok": not problems, "problems": problems}
