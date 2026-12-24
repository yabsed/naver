#!/usr/bin/env python3
"""Build politics/politics.pdf from politics/rough/index.md and politics/Keep/.

Usage:
    python3 politics/build.py [--workdir DIR] [--output PATH]

Matches every piece in politics/rough/index.md with its Google Keep metadata in
politics/Keep/ (creation timestamp, original high-resolution photo attachment,
and web link annotations), orders the pieces chronologically across four parts,
distinguishes external cited primary sources in breakable archival boxes, unifies
all Q&A transcripts/dialogues into one crisp sans-question / serif-answer style,
and applies magazine-style pagination so feature essays open on fresh pages while
short notes share pages separated by subtle full-width hairlines.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from PIL import Image

AUTHOR = "Seol Handong"
TITLE = "Seol Handong | Political Writing, December 2026"
SUBTITLE = "Political Writing · 3–24 December 2026"
SHORT_TITLE = "Political Writing · Dec 2026"

KST = timezone(timedelta(hours=9))
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()

# Page geometry shared with templates/report-template.tex (A4: 210x297mm, margins 23/23/17/19mm).
TEXT_WIDTH_MM = 164.0
LINE_MM = 5.22          # 14.8pt leading
PARSKIP_MM = 1.76       # 5pt
EM_MM = 3.70            # 10.5pt
GAP_MM = 6.0
IMAGE_MAX_W_MM = 58.0
IMAGE_MAX_H_MM = 60.0
IMAGE_SHIFT = "-4.4pt"
KEEP_WHOLE_MM = 128.0   # entries up to this estimated height never split across a page boundary
TAIL_LINES = 6          # long entries carry at least 6 closing lines onto a spillover page

# Four chronological parts covering 3–24 December 2026 without disturbing chronological order.
PARTS = [
    {
        "id": "part-1",
        "roman": "Part I",
        "title": "Martial Law, Semiconductors and 1980",
        "dates": "3–6 December 2026",
        "until": (2026, 12, 6, 23, 59, 59),
    },
    {
        "id": "part-2",
        "roman": "Part II",
        "title": "Political Alignment and Political Imagination",
        "dates": "7–14 December 2026",
        "until": (2026, 12, 14, 23, 59, 59),
    },
    {
        "id": "part-3",
        "roman": "Part III",
        "title": "Radical Optimists in Yeouido",
        "dates": "15–22 December 2026",
        "until": (2026, 12, 22, 14, 30, 0),
    },
    {
        "id": "part-4",
        "roman": "Part IV",
        "title": "Anatomy of an Impeachment",
        "dates": "22–24 December 2026",
        "until": (2026, 12, 31, 23, 59, 59),
    },
]

# Original high-resolution Keep attachments corresponding to the 4 screenshots pasted after Entry 45.
DOSSIER_KEEP_IMAGES = [
    "1a2a63fec7e.bc2d750d694e48f4.jpg",  # Dong-A Ilbo (2026-12-08): 6h dinner + 80m meeting
    "1a2a63fd01a.b21d98b5320a4098.jpg",  # Dong-A Ilbo (2024-10-22): 81m Yoon-Han meeting
    "1a2a64094f2.a1613024b31bbc5e.jpg",  # Dong-A Ilbo body excerpt on the 80m meeting
    "1798033074495.1590668504.png",      # JTBC News thumbnail: "탄핵 철회는?" "그럼 당 닫아야죠"
]

# Explicit standfirsts (decks) for titled essays whose second paragraph is a standfirst.
TITLES_WITH_DECK = {
    "Squandering the Silicon Advantage",
    "The South Korea Problem",
    "President Yoon goes all in on AI accelerationism",
    "1980 came to me",
    "America must wake up to the dangers of AI",
    "South Korean democracy needs French-style electoral reform",
    "Machiavellian AI will solve the AI alignment problem in the short term",
    "South Korean democracy can no longer borrow its political imagination",
    "The world will somehow survive",
    "The PPP will probably impeach another chief justice after 2028",
    "Will Burnham become Starmer 2.0?",
    "Forty years ago, all South Koreans were Machiavellians",
    "여의도의 급진적 낙관주의자들",
}

# Explicit titles that have no separate standfirst paragraph (body starts directly at P1).
TITLES_WITHOUT_DECK = {
    "South Korea’s conservatives have their eyes on power in 2030",
    "Worry about South Korean politics as Geoffrey Hinton worries about AI",
    "The Napoleon Alignment Problem",
    "How should we punish an AI that does something wrong?",
    "Now here you are",
    "대한민국의 자유민주주의를 지키기 위해 국민의힘 국회의원들에게 보내는 겸손한 제안",
    "골든타임 2초: 금요일 오후 5시 50분의 인지부조화",
    "설화만 징계하고 시간표는 통과시켰다 — ‘선 가결, 후 파열’로 달리는 대법원장 탄핵",
    "행간에 숨은 세 가지 셈법 — 녹취록으로 읽는 여권의 탄핵 계산서",
    "밀실의 정합성, 광장의 외통수 — ‘솔직하고 당당하게’라는 훈수의 속뜻",
}

HANGUL_RE = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7a3]")
NUMBERED_SUBHEAD = re.compile(r"^[1-4]\.\s+.+")
BRACKET_SUBHEAD = re.compile(r"^\[[0-9.]+초[^\]]*\]$")
YANGJANGPI_SUBHEADS = {
    "대통령 호출 아니면 합석조차 안 되던 살얼음판 오프닝",
    "1부 4시간 반 — 중진들의 포위망과 정청래의 ‘반·분·신’ 청구서",
    "2부 자정 넘긴 80분 — 브리핑에 안 적힌 진짜 휴전 조건",
}
COLON_LEAD_PREFIXES = (
    "이재명 대통령의 계산 (",
    "김민석 대표의 계산 (",
    "정청래 전 대표의 계산 (",
    "탄핵 목적의 재규정:",
    "지지율 인과관계의 180도 역전:",
    "한준호 임명 강행을 고리로 한 청와대·지도부 동시 타격:",
)


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u200b", "").replace("\ufeff", "")).strip()


def format_date(dt: datetime) -> str:
    return f"{dt.day} {MONTHS[dt.month - 1]} {dt.year}"


def format_short_date(dt: datetime) -> str:
    return f"{dt.day} {MONTHS[dt.month - 1]}"


def escape_bookmark(text: str) -> str:
    out = text.replace("\\", "").replace('"', "''")
    out = re.sub(r"([&%$#_{}])", r"\\\1", out)
    out = out.replace("~", "\\textasciitilde{}").replace("^", "\\textasciicircum{}")
    return out


def load_keep_notes(keep_dir: Path) -> list[dict]:
    notes = []
    for path in sorted(keep_dir.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("isTrashed"):
            continue
        c_us = data.get("createdTimestampUsec", 0)
        e_us = data.get("userEditedTimestampUsec", 0)
        if not c_us:
            continue
        created = datetime.fromtimestamp(c_us / 1e6, KST)
        edited = datetime.fromtimestamp(e_us / 1e6, KST) if e_us else created
        if created >= datetime(2026, 11, 20, tzinfo=KST):
            notes.append({
                "path": path,
                "name": path.name,
                "created": created,
                "created_us": c_us,
                "edited": edited,
                "data": data,
            })
    return notes


def resolve_keep_image(keep_dir: Path, filename: str) -> Path:
    exact = keep_dir / filename
    if exact.exists():
        return exact
    matches = sorted(keep_dir.glob(Path(filename).stem + ".*"))
    if matches:
        return matches[0]
    raise SystemExit(f"Keep attachment not found: {filename}")


def load_rough_entries(rough_md: Path, keep_dir: Path) -> list[dict]:
    notes = load_keep_notes(keep_dir)
    raw_text = rough_md.read_text(encoding="utf-8").replace("\u200b", "").replace("\ufeff", "")
    parts = [part.strip() for part in re.split(r"\n---\n", raw_text) if part.strip()]

    entries: list[dict] = []
    index = 0
    while index < len(parts):
        part = parts[index]
        if part.startswith("![Pasted image]"):
            if not entries:
                raise SystemExit("Unexpected leading image block in rough/index.md")
            entries[-1]["dossier"] = [resolve_keep_image(keep_dir, name) for name in DOSSIER_KEEP_IMAGES]
            index += 1
            continue

        np_part = norm(part)
        candidates = []
        for note in notes:
            data = note["data"]
            ktxt = norm((data.get("title", "") + "\n" + data.get("textContent", "")).strip())
            if not ktxt:
                continue
            if np_part == ktxt:
                candidates.append((3, len(data.get("attachments", [])), note["edited"], note))
            elif np_part in ktxt:
                candidates.append((2, len(data.get("attachments", [])), note["edited"], note))
            elif np_part[:60] in ktxt:
                candidates.append((1, len(data.get("attachments", [])), note["edited"], note))
        if not candidates:
            raise SystemExit(f"No Keep note matched rough section #{index + 1}: {part[:80]!r}")
        candidates.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
        best = candidates[0][3]

        grouped_texts = [part]
        ktxt_full = norm((best["data"].get("title", "") + "\n" + best["data"].get("textContent", "")).strip())
        while index + 1 < len(parts):
            nxt = parts[index + 1]
            if nxt.startswith("!["):
                break
            np_nxt = norm(nxt)
            if np_nxt in ktxt_full:
                index += 1
                grouped_texts.append(nxt)
            elif len(grouped_texts) > 1 and not any(
                np_nxt in norm((n["data"].get("title", "") + "\n" + n["data"].get("textContent", "")).strip())
                or np_nxt[:60] in norm((n["data"].get("title", "") + "\n" + n["data"].get("textContent", "")).strip())
                for n in notes
            ):
                # Absorb newly appended turns in rough/index.md after the Keep export snapshot.
                index += 1
                grouped_texts.append(nxt)
            else:
                break

        attachments = [
            resolve_keep_image(keep_dir, att["filePath"])
            for att in best["data"].get("attachments", [])
        ]
        annotations = [
            (ann.get("title", "").strip(), ann.get("url", "").strip())
            for ann in best["data"].get("annotations", [])
            if ann.get("url")
        ]
        entries.append({
            "rough_order": len(entries),
            "text": "\n\n---\n\n".join(grouped_texts),
            "created": best["created"],
            "created_us": best["created_us"],
            "edited": best["edited"],
            "keep_name": best["name"],
            "image": attachments[0] if attachments else None,
            "annotations": annotations,
            "dossier": [],
        })
        index += 1

    return sort_chronologically(entries)


def sort_chronologically(entries: list[dict]) -> list[dict]:
    """Order entries chronologically while keeping same-day reference texts before responses."""
    def sort_key(entry: dict):
        dt = entry["created"]
        first = entry["text"].splitlines()[0].strip()
        if first == "The South Korea Problem":
            return (datetime(2026, 12, 3, 19, 30, 0, tzinfo=KST), 0)
        if first.startswith("GEOFFREY HINTON:"):
            return (datetime(2026, 12, 7, 2, 10, 0, tzinfo=KST), 0)
        if first.startswith("[이상렬의 시시각각]"):
            return (datetime(2026, 12, 12, 6, 0, 0, tzinfo=KST), 0)
        if first.startswith("but bro UN is dead"):
            return (datetime(2026, 12, 12, 6, 5, 0, tzinfo=KST), 0)
        return (dt, entry["created_us"])

    return sorted(entries, key=sort_key)


def shorten_label(text: str, limit_units: float = 36.5) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    units = 0.0
    for idx, ch in enumerate(clean):
        units += 0.95 if ("\u1100" <= ch <= "\ud7a3" or "\u3000" <= ch <= "\u9fff") else 0.46
        if units > limit_units:
            cut = clean[:idx].rstrip(" ,;:-—·")
            if idx < len(clean) and clean[idx].isascii() and clean[idx].isalpha() and " " in cut:
                last_space = cut.rfind(" ")
                if last_space >= len(cut) - 14:
                    cut = cut[:last_space].rstrip(" ,;:-—·")
            return cut + "…"
    return clean


def raw_latex(code: str) -> list[str]:
    return ["", "```{=latex}", code, "```", ""]


def style_colon_lead(paragraph: str) -> str:
    for prefix in COLON_LEAD_PREFIXES:
        if paragraph.startswith(prefix):
            colon_idx = paragraph.find(":")
            if colon_idx != -1:
                head = paragraph[: colon_idx + 1]
                rest = paragraph[colon_idx + 1 :]
                return f"**{head}**{rest}"
    return paragraph


def parse_entry(entry: dict) -> dict:
    """Convert one raw entry into structured title, deck, meta, cited-source flags, and body blocks."""
    raw = entry["text"].strip()
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", raw) if p.strip()]
    p0 = paragraphs[0]

    title: str | None = None
    deck: str | None = None
    meta: str | None = None
    kicker: str | None = None
    cited_badge: str | None = None
    cited_side_count: int = 0
    image: Path | None = entry["image"]
    inline_image_section: tuple[str, Path] | None = None
    body_paras = paragraphs

    # --- Editorial & archival classification ---
    if p0.startswith("Spring has come, but it is not spring"):
        title = p0
        meta = paragraphs[1]  # JoongAng Ilbo, April 25th 1980
        cited_badge = "CITED COLUMN · JOONGANG ILBO, 25 APRIL 1980"
        image = None  # Explicitly omit Kim Jong-pil photo from this classical 1980 column
        body_paras = paragraphs[2:]
    elif p0.startswith("At the invitation of President Ronald W. Reagan"):
        cited_badge = "CITED DOCUMENT · U.S.–ROK JOINT COMMUNIQUE, 1981"
        cited_side_count = 2
    elif p0.startswith("GEOFFREY HINTON:"):
        cited_badge = "CITED INTERVIEW · GEOFFREY HINTON"
        cited_side_count = 2
    elif p0.startswith("[이상렬의 시시각각]"):
        lines = [ln.strip() for ln in p0.splitlines() if ln.strip()]
        title = " ".join(lines)
        meta = f"{paragraphs[1]} · {paragraphs[2]}"
        cited_badge = "인용 칼럼 · 중앙일보"
        body_paras = paragraphs[3:]
    elif p0.startswith("[단독] 최민희 비공개 간담회"):
        title = p0
        t_line = re.sub(r"\s+", " ", paragraphs[1]).replace(" 수정 ", " · 수정 ")
        meta = f"{paragraphs[2]} · {t_line}"
        cited_badge = "인용 기사 · 시사저널 녹취록 전문"
        cited_side_count = 1
        body_paras = paragraphs[3:]
    elif p0.startswith("청와대 정무수석의 서면브리핑만 보면 12월 7일 저녁은"):
        # Clear editorial title for Essay 44 so its start is unmistakable.
        title = "겨자 소스 식탁의 6시간 — 12월 7일 양장피 만찬과 자정 넘긴 80분"
    elif p0.startswith("12월 7일 밤 청와대 만찬부터 12월 22일 국무회의까지"):
        # Clear editorial title for Essay 45, and move the Maebul Show photo to Section 4!
        title = "자정 너머 80분의 행간 — 보름간의 보도 기록으로 본 삼각 계산과 순차적 배신"
        if image is not None:
            inline_image_section = ("4. 12월 16일 『매불쇼』의 삼중 포석", image)
            image = None
    elif p0 in TITLES_WITH_DECK:
        title = p0
        deck = paragraphs[1]
        body_paras = paragraphs[2:]
    elif p0 in TITLES_WITHOUT_DECK:
        title = p0
        body_paras = paragraphs[1:]

    # --- Build structured body blocks ---
    blocks: list[dict] = []

    # Case 1: Entry 40 (Jeong Young-jin channel Q&A with ChatGPT) — unified Choi Min-hee Q&A style!
    if p0.startswith("HUMAN:"):
        kicker = f"{format_date(entry['created'])} · Dialogue with ChatGPT"
        turns = [seg.strip() for seg in re.split(r"\n---\n", raw) if seg.strip()]
        for t_idx, turn in enumerate(turns):
            t_paras = [tp.strip() for tp in re.split(r"\n\s*\n", turn) if tp.strip()]
            first_p = t_paras[0]
            if first_p.startswith("HUMAN:"):
                t_paras[0] = first_p[len("HUMAN:") :].strip()
                for q_idx, qp in enumerate(t_paras):
                    if not qp:
                        continue
                    pos = "lead" if (t_idx == 0 and q_idx == 0) else ("cont" if q_idx > 0 else "normal")
                    blocks.append({"kind": "qaq", "text": qp, "pos": pos})
            else:
                if first_p.startswith("ChatGPT:"):
                    t_paras[0] = first_p[len("ChatGPT:") :].strip()
                for ap in t_paras:
                    if ap:
                        blocks.append({"kind": "para", "text": ap})

    # Case 2: Entry 46 (Closing 7-turn Q&A with ChatGPT) — unified Choi Min-hee Q&A style!
    elif p0.startswith("민주당 강경파의 필승전략이 너무 귀여워"):
        kicker = f"{format_date(entry['created'])} · Dialogue with ChatGPT"
        segments = [seg.strip() for seg in re.split(r"\n---\n", raw) if seg.strip()]
        for seg_idx, seg in enumerate(segments):
            s_paras = [sp.strip() for sp in re.split(r"\n\s*\n", seg) if sp.strip()]
            if seg_idx % 2 == 0:
                for q_idx, sp in enumerate(s_paras):
                    lines = [ln.strip() for ln in sp.splitlines() if ln.strip()]
                    q_text = " ".join(lines)
                    pos = "lead" if (seg_idx == 0 and q_idx == 0) else ("cont" if q_idx > 0 else "normal")
                    blocks.append({"kind": "qaq", "text": q_text, "pos": pos})
            else:
                for sp in s_paras:
                    blocks.append({"kind": "para", "text": sp})

    # Case 3: Sisa Journal Q&A transcript (Entry 37)
    elif title and title.startswith("[단독] 최민희 비공개 간담회"):
        in_qa_section = False
        just_saw_h3 = False
        for bp in body_paras:
            if bp.startswith("■"):
                heading_txt = bp.lstrip("■").strip()
                if "모두발언" not in heading_txt:
                    in_qa_section = True
                blocks.append({"kind": "h3", "text": heading_txt})
                just_saw_h3 = True
            elif in_qa_section and not bp.startswith(("“", "\"")) and len(bp) < 110 and bp.endswith(("가.", "나.")):
                blocks.append({"kind": "qaq", "text": bp, "pos": "first" if just_saw_h3 else "normal"})
                just_saw_h3 = False
            else:
                blocks.append({"kind": "para", "text": bp})
                just_saw_h3 = False

    # Case 4: Standard essays, primary texts, and short notes
    else:
        for bp_idx, bp in enumerate(body_paras):
            if title and title.startswith("[이상렬의 시시각각]") and bp.startswith("독재정권 때도 없던 대법원장 탄핵"):
                lines = [ln.strip() for ln in bp.splitlines() if ln.strip()]
                blocks.append({"kind": "pullquote", "text": "  \n".join(lines)})
            elif bp.startswith("— Excerpt from Joint Communique"):
                blocks.append({"kind": "attrib", "text": bp})
            elif bp_idx == 0 and bp.startswith("GEOFFREY HINTON:"):
                rest = bp[len("GEOFFREY HINTON:") :].strip()
                blocks.append({"kind": "para", "text": f"**GEOFFREY HINTON:** {rest}"})
            elif bp_idx == 0 and bp.startswith("but bro UN is dead"):
                lines = [ln.strip() for ln in bp.splitlines() if ln.strip()]
                blocks.append({"kind": "para", "text": "  \n".join(lines), "lines_override": len(lines)})
            elif title and title.startswith("골든타임 2초") and bp_idx == 0:
                lines = [ln.strip() for ln in bp.splitlines() if ln.strip()]
                blocks.append({"kind": "deck_inline", "text": " ".join(lines)})
            elif NUMBERED_SUBHEAD.match(bp) and len(bp) < 90:
                blocks.append({"kind": "h4", "text": bp})
            elif BRACKET_SUBHEAD.match(bp):
                blocks.append({"kind": "h4", "text": bp})
            elif bp in YANGJANGPI_SUBHEADS:
                blocks.append({"kind": "h4", "text": bp})
            else:
                blocks.append({"kind": "para", "text": style_colon_lead(bp)})

    # Bookmark label
    if title:
        bmark_label = title
    else:
        flat_p0 = re.sub(r"\s+", " ", p0.strip())
        first_sentence = re.split(r"(?<!\b[A-Z]\.)(?<=[.!?])\s+", flat_p0)[0]
        if first_sentence.startswith("HUMAN:"):
            first_sentence = "대화 — " + first_sentence[len("HUMAN:") :].strip()
        elif first_sentence.startswith("GEOFFREY HINTON:"):
            first_sentence = "Geoffrey Hinton — " + first_sentence[len("GEOFFREY HINTON:") :].strip()
        bmark_label = shorten_label(first_sentence)

    return {
        "title": title,
        "deck": deck,
        "meta": meta,
        "kicker": kicker,
        "cited_badge": cited_badge,
        "cited_side_count": cited_side_count,
        "blocks": blocks,
        "bmark_label": bmark_label,
        "char_len": len(raw),
        "created": entry["created"],
        "date_str": format_date(entry["created"]),
        "short_date": format_short_date(entry["created"]),
        "image": image,
        "inline_image_section": inline_image_section,
        "annotations": entry["annotations"],
        "dossier": entry["dossier"],
    }


def text_units(line: str) -> float:
    wide = sum(1 for ch in line if "\u1100" <= ch <= "\ud7a3" or "\u3000" <= ch <= "\u9fff")
    return wide * 0.95 + (len(line) - wide) * 0.46


def set_lines(text: str, size_pt: float, width_mm: float) -> int:
    return max(1, math.ceil(text_units(text) * size_pt * 0.3528 * 1.08 / width_mm))


def prepare_image(source: Path, target_stem: Path, crisp: bool = False) -> tuple[Path, tuple[float, float]]:
    with Image.open(source) as im:
        ratio = im.width / im.height
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            canvas = Image.new("RGB", im.size, "white")
            canvas.paste(im, mask=im.split()[-1])
            im = canvas
        else:
            im = im.convert("RGB")
        max_px = 1600 if crisp else 1100
        im.thumbnail((max_px, max_px), Image.LANCZOS)
        target = target_stem.with_suffix(".jpg")
        im.save(target, "JPEG", quality=92 if crisp else 88)

    width_mm = min(IMAGE_MAX_W_MM, IMAGE_MAX_H_MM * ratio)
    return target, (width_mm, width_mm / ratio)


def estimate_head_mm(parsed: dict) -> float:
    head_mm = 6.0
    if parsed["title"]:
        head_mm = set_lines(parsed["title"], 13.8, TEXT_WIDTH_MM - 31.0) * 6.0 + 3.0
    if parsed["deck"]:
        head_mm += set_lines(parsed["deck"], 10.4, TEXT_WIDTH_MM) * 5.0 + 3.0
    if parsed["meta"]:
        head_mm += set_lines(parsed["meta"], 8.8, TEXT_WIDTH_MM) * 4.4 + 3.0
    if parsed["cited_badge"]:
        head_mm += 14.0
    return head_mm


def block_lines(block: dict, col_width_mm: float) -> int:
    if "lines_override" in block:
        return block["lines_override"]
    per_line = col_width_mm / EM_MM
    lines = 0
    for ln in block.get("text", "").splitlines() or [""]:
        lines += max(1, math.ceil(text_units(ln) / per_line))
    return max(1, lines)


def emit_block(block: dict, idx: int, blocks: list[dict]) -> list[str]:
    kind = block["kind"]
    if kind == "h3":
        return ["", f"### `\\sqbullet\\enspace`{{=latex}}{block['text']}", ""]
    if kind == "h4":
        return ["", f"#### {block['text']}", ""]
    if kind == "qaq":
        pos = block.get("pos", "normal")
        return ["", f'::: {{.qaq pos="{pos}"}}', block["text"], ":::", ""]
    if kind == "pullquote":
        return ["", "::: pullquote", block["text"], ":::", ""]
    if kind == "attrib":
        return ["", "::: attrib", block["text"], ":::", ""]
    if kind == "deck_inline":
        return ["", f"*{block['text']}*", ""] + raw_latex("\\nobreak")

    text = block["text"]
    out = ["", text, ""]
    stripped = text.strip()
    if idx + 1 < len(blocks) and (
        stripped.endswith(":")
        or (len(stripped) < 48 and stripped.endswith(("answer.", "next.", "Hua.", "speak.")))
    ):
        out += raw_latex("\\nobreak")
    if idx == len(blocks) - 2 and len(blocks[-1].get("text", "")) <= 45 and blocks[-1]["kind"] == "para":
        out += raw_latex("\\nobreak")
    return out


def render_entry_markdown(
    parsed: dict,
    entry_id: str,
    break_mode: int,
    end_mark: str | None,
    workdir: Path,
    image_cache: dict[Path, tuple[Path, tuple[float, float]]],
) -> list[str]:
    def get_img(src: Path, crisp: bool = False) -> tuple[Path, tuple[float, float]]:
        if src not in image_cache:
            stem = workdir / f"img-{len(image_cache) + 1:03d}"
            image_cache[src] = prepare_image(src, stem, crisp=crisp)
        return image_cache[src]

    is_cited = bool(parsed["cited_badge"])
    img_path: Path | None = None
    img_size: tuple[float, float] | None = None
    if parsed["image"]:
        is_chart_or_clip = parsed["image"].suffix.lower() == ".png" or parsed["image"].name.startswith(
            ("1a266630068", "1a2738c14b9", "1a28bcfe600")
        )
        img_path, img_size = get_img(parsed["image"], crisp=is_chart_or_clip)
        if parsed["image"].name.startswith("1a28bcfe600"):
            img_size = (72.0, 72.0)
        elif is_cited:
            # Slightly trimmer width inside inset citedbox (153mm inner measure)
            w, h = img_size
            if w > 54.0:
                h = h * (54.0 / w)
                w = 54.0
            img_size = (w, h)

    head_mm = estimate_head_mm(parsed)
    blocks = parsed["blocks"]
    measure_mm = TEXT_WIDTH_MM - 11.0 if is_cited else TEXT_WIDTH_MM

    mode = "plain"
    narrow_text_mm = 0.0
    if img_size and not is_cited:
        img_w, img_h = img_size
        narrow_w = measure_mm - img_w - GAP_MM
        narrow_text_mm = sum(block_lines(b, narrow_w) * LINE_MM + PARSKIP_MM for b in blocks)
        if parsed["annotations"]:
            narrow_text_mm += 6.5 * len(parsed["annotations"])
        has_early_special = any(b["kind"] in ("pullquote",) for b in blocks[:2])
        if (narrow_text_mm <= img_h + 10.0 or (len(blocks) <= 2 and narrow_text_mm <= 68.0) or has_early_special) and not parsed["dossier"]:
            mode = "side"
        else:
            mode = "wrap"

    full_lines = [block_lines(b, measure_mm) for b in blocks]
    full_text_mm = sum(n * LINE_MM + PARSKIP_MM for n in full_lines)
    if img_size and mode == "wrap":
        img_w, img_h = img_size
        narrowing = measure_mm / (measure_mm - img_w - GAP_MM)
        beside = img_h / narrowing
        total_body_mm = max(img_h, full_text_mm * narrowing) if full_text_mm <= beside else img_h + full_text_mm - beside
    elif img_size and mode == "side":
        total_body_mm = max(img_size[1], narrow_text_mm)
    else:
        total_body_mm = full_text_mm
    if parsed["annotations"]:
        total_body_mm += 6.0 * len(parsed["annotations"])

    total_mm = head_mm + total_body_mm
    keep_whole = (mode != "side") and (total_mm <= KEEP_WHOLE_MM) and not parsed["dossier"]

    if mode == "side" and img_size:
        need_mm = head_mm + max(img_size[1], narrow_text_mm) + 5.0
    elif keep_whole:
        need_mm = total_mm + 4.0
    elif mode == "wrap" and img_size:
        need_mm = head_mm + img_size[1] + 11.0
    else:
        first_lines = min(5, full_lines[0] if full_lines else 3)
        need_mm = head_mm + first_lines * LINE_MM + 8.0

    # Tail protection for long non-cited entries spanning pages:
    # keep the final conversational Q&A turn whole if <= 18 lines, otherwise >= TAIL_LINES.
    tail_marks: dict[int, str] = {}
    if not is_cited and not keep_whole and mode != "side" and blocks:
        last_q_idx = next(
            (i for i in range(len(blocks) - 1, -1, -1) if blocks[i]["kind"] == "qaq" and blocks[i].get("pos") != "cont"),
            None,
        )
        if last_q_idx is not None and last_q_idx > 0 and sum(full_lines[last_q_idx:]) <= 18:
            tail_marks[last_q_idx] = "\\keepon"
        else:
            rest = 0
            for pos in range(len(blocks) - 1, -1, -1):
                b = blocks[pos]
                b_ln = full_lines[pos]
                if rest + b_ln < TAIL_LINES and pos > 0:
                    rest += b_ln
                    continue
                wanted = max(3, TAIL_LINES - rest)
                if b["kind"] == "para" and b_ln > wanted + 1:
                    penalties = " ".join(["10000"] * (wanted - 1) + ["0"])
                    tail_marks[pos] = f"\\widowpenalties={wanted} {penalties}\\relax"
                    if pos + 1 < len(blocks):
                        tail_marks[pos + 1] = "\\nobreak\\keepon"
                elif pos > 0:
                    tail_marks[pos] = "\\keepon"
                break

    bmark = escape_bookmark(f"{parsed['short_date']} — {parsed['bmark_label']}")
    attrs = [
        f'id="{entry_id}"',
        f'date="{parsed["date_str"]}"',
        f'need="{need_mm:.0f}"',
        f'bmark="{bmark}"',
        f'breakmode="{break_mode}"',
    ]
    if is_cited:
        attrs.append('cited="1"')
        attrs.append(f'citebadge="{parsed["cited_badge"]}"')
    if parsed["kicker"]:
        attrs.append(f'kicker="{parsed["kicker"]}"')
    if keep_whole:
        attrs.append('keep="1"')
    if mode in ("side", "wrap"):
        attrs.append(f'mode="{mode}"')
    if img_path and img_size and not is_cited:
        attrs += [f'img="{img_path}"', f'imgw="{img_size[0]:.1f}"']
    if end_mark:
        attrs.append(f'endmark="{end_mark}"')

    out = ["", f'::::::: {{.entry {" ".join(attrs)}}}']
    if parsed["title"]:
        out += [f'## {parsed["title"]}', ""]
    if parsed["deck"]:
        out += ["::: deck", parsed["deck"], ":::", ""]
    if parsed["meta"]:
        out += ["::: meta", parsed["meta"], ":::", ""]

    # Inside a breakable citedbox, place any lead photo in an atomic top `sidelead` block
    # alongside the first N intro paragraphs (avoiding wrapfig inside tcolorbox).
    start_idx = 0
    if is_cited and img_path and img_size and parsed["cited_side_count"] > 0:
        n_side = min(parsed["cited_side_count"], len(blocks))
        out += ["", f'::: {{.sidelead img="{img_path}" imgw="{img_size[0]:.1f}"}}']
        for s_i in range(n_side):
            out += emit_block(blocks[s_i], s_i, blocks)
        out += ["", ":::", ""]
        start_idx = n_side

    inline_sec_prefix, inline_sec_img = parsed["inline_image_section"] or (None, None)
    for idx in range(start_idx, len(blocks)):
        b = blocks[idx]
        if idx in tail_marks:
            out += raw_latex(tail_marks[idx])

        # Move the Maebul Show photo directly beneath Section 4's heading!
        if inline_sec_prefix and b["kind"] == "h4" and b["text"].startswith(inline_sec_prefix):
            sec_img_path, sec_img_size = get_img(inline_sec_img)
            out += raw_latex(f"\\Needspace{{{sec_img_size[1] + 22:.0f}mm}}")
            out += emit_block(b, idx, blocks)
            out += raw_latex(f"\\leadimage{{{sec_img_path}}}{{{sec_img_size[0]:.1f}mm}}")
            continue

        out += emit_block(b, idx, blocks)

    if parsed["annotations"]:
        out += ["", "::: links", ""]
        for ann_title, ann_url in parsed["annotations"]:
            label = ann_title or ann_url
            out.append(f"- [{label}](<{ann_url}>)")
        out += ["", ":::", ""]

    if parsed["dossier"]:
        d_paths = [get_img(src, crisp=True)[0] for src in parsed["dossier"]]
        out += raw_latex(
            f"\\entryfinish\\dossiergrid{{{d_paths[0]}}}{{{d_paths[1]}}}{{{d_paths[2]}}}{{{d_paths[3]}}}"
        )

    out += ["", ":::::::", ""]
    return out


def assign_part(dt: datetime) -> dict:
    for part in PARTS:
        y, m, d, hh, mm, ss = part["until"]
        if dt <= datetime(y, m, d, hh, mm, ss, tzinfo=KST):
            return part
    return PARTS[-1]


def build_report(workdir: Path | None, output_pdf: Path) -> None:
    root = Path(__file__).resolve().parent
    rough_md = root / "rough/index.md"
    keep_dir = root / "Keep"
    pretendard_dir = root.parent / "14-bmw/assets/fonts/Pretendard"

    for exe in ("pandoc", "xelatex", "latexmk"):
        if not shutil.which(exe):
            raise SystemExit(f"Required executable not found: {exe}")

    raw_entries = load_rough_entries(rough_md, keep_dir)
    parsed_entries = [parse_entry(e) for e in raw_entries]

    grouped_parts: list[tuple[dict, list[tuple[str, dict]]]] = []
    part_map: dict[str, list[tuple[str, dict]]] = {p["id"]: [] for p in PARTS}
    for idx, parsed in enumerate(parsed_entries, start=1):
        entry_id = f"entry-{idx:02d}"
        part = assign_part(parsed["created"])
        part_map[part["id"]].append((entry_id, parsed))
    for part in PARTS:
        if part_map[part["id"]]:
            grouped_parts.append((part, part_map[part["id"]]))

    with tempfile.TemporaryDirectory(prefix="politics-report-") as tmp:
        wdir = workdir.resolve() if workdir else Path(tmp)
        wdir.mkdir(parents=True, exist_ok=True)

        body_lines: list[str] = []
        image_cache: dict[Path, tuple[Path, tuple[float, float]]] = {}

        for p_idx, (part, items) in enumerate(grouped_parts):
            start_id = part["id"]
            end_id = f"{part['id']}-end"
            part_heading = f"{part['roman']} · {part['title']}"
            kicker = f"{part['roman']} · {part['dates']}"

            fresh_part = "1" if p_idx > 0 else "0"
            body_lines += [
                "",
                f'::: {{.parthead id="{start_id}" kicker="{kicker}" title="{part["title"]}" bmark="{escape_bookmark(part_heading)}" fresh="{fresh_part}"}}',
                ":::",
                "",
            ]

            for i_idx, (entry_id, parsed) in enumerate(items):
                is_last_in_part = i_idx == len(items) - 1
                is_feature = parsed["char_len"] >= 1650
                prev_is_lone_short = (
                    (p_idx == 0 and i_idx == 1)
                    or (parsed["title"] == "1980 came to me")
                    or (parsed["title"] and parsed["title"].startswith("밀실의 정합성"))
                )
                if i_idx == 0:
                    break_mode = 2
                elif is_feature and not prev_is_lone_short:
                    break_mode = 1
                else:
                    break_mode = 0

                body_lines += render_entry_markdown(
                    parsed,
                    entry_id=entry_id,
                    break_mode=break_mode,
                    end_mark=end_id if is_last_in_part else None,
                    workdir=wdir,
                    image_cache=image_cache,
                )

        md_path = wdir / "report.md"
        tex_path = wdir / "report.tex"
        md_path.write_text("\n".join(body_lines), encoding="utf-8")

        subprocess.run(
            [
                "pandoc",
                str(md_path),
                "--from=markdown+autolink_bare_uris-raw_html",
                "--to=latex",
                "--standalone",
                f"--template={root / 'templates/report-template.tex'}",
                f"--lua-filter={root / 'templates/report-layout.lua'}",
                f"--variable=title:{TITLE}",
                f"--variable=author:{AUTHOR}",
                f"--variable=subtitle:{SUBTITLE}",
                f"--variable=shorttitle:{SHORT_TITLE}",
                f"--variable=pretendard:{pretendard_dir}",
                f"--variable=imgshift:{IMAGE_SHIFT}",
                "--output",
                str(tex_path),
            ],
            check=True,
            cwd=wdir,
        )

        result = subprocess.run(
            ["latexmk", "-xelatex", "-interaction=nonstopmode", "-halt-on-error", "report.tex"],
            cwd=wdir,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise SystemExit(result.stdout[-4000:] + "\n" + result.stderr[-2000:] + f"\nLaTeX failed; see {wdir / 'report.log'}")

        log_text = (wdir / "report.log").read_text(encoding="utf-8", errors="replace")
        missing_chars = sorted(set(re.findall(r"Missing character: .*", log_text)))
        overfull_boxes = re.findall(r"Overfull \\[hv]box .*", log_text)
        for warning in missing_chars:
            print(f"Warning: {warning}")
        for box in overfull_boxes:
            print(f"Warning: {box}")

        output_pdf.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(wdir / "report.pdf", output_pdf)

    total_entries = sum(len(items) for _, items in grouped_parts)
    page_info = subprocess.check_output(["pdfinfo", str(output_pdf)], text=True)
    pages_match = re.search(r"^Pages:\s+(\d+)", page_info, re.MULTILINE)
    pages = pages_match.group(1) if pages_match else "?"
    print(f"Created {output_pdf} ({pages} pages, {total_entries} chronological entries across {len(grouped_parts)} parts)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workdir", type=Path, help="keep intermediate Markdown, LaTeX and images here")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "politics.pdf",
        help="output PDF path (default: politics/politics.pdf)",
    )
    args = parser.parse_args()
    build_report(args.workdir, args.output.resolve())


if __name__ == "__main__":
    main()
