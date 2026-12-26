#!/usr/bin/env python3
"""Build politics/politics.pdf from politics/rough/index.md and politics/Keep/.

Usage:
    python3 politics/build.py [--workdir DIR] [--output PATH]

Matches every piece in politics/rough/index.md with its Google Keep metadata in
politics/Keep/ (creation timestamp, original high-resolution photo attachment,
and web link annotations), orders all pieces chronologically without chapter
headings, visually separates external cited sources (warm archival frame) and
ChatGPT-generated pieces/dialogues (cool blue frame), unifies all Q&As into a
single clean bold-sans-Q / serif-A style, and lays out feature essays on fresh
pages while grouping short notes with subtle full-width hairlines.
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

TITLE = "23 September – 24 December 2026"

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

PARK_THUMBNAIL_IMAGE = "1798033074495.1590668504.png"
SUPREME_COURT_PART1_IMAGE = "1a0ccbb6cb1.9080e9533b29c6fb.jpg"
SUPREME_COURT_PART2_IMAGE = "1a0ce7b39e8.99820bc37c12853e.jpg"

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
    "조희대 탄핵은 정당하다",
}

# Explicit titles that have no separate standfirst paragraph (body starts directly at P1).
TITLES_WITHOUT_DECK = {
    "Who Chooses South Korea’s Supreme Court?",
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
    "탄핵이 지지율을 깎았나, 인사가 탄핵을 망쳤나 — 방화벽 너머의 조기 레임덕",
}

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


def norm_loose(text: str) -> str:
    return re.sub(r"[\s,.:;!?…·'’\"“”()\-—]+", "", text.replace("\u200b", "").replace("\ufeff", ""))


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
        if created >= datetime(2026, 9, 1, tzinfo=KST):
            notes.append({
                "path": path,
                "name": path.name,
                "created": created,
                "created_us": c_us,
                "edited": edited,
                "data": data,
            })
    return notes


def normalize_source_text(text: str) -> str:
    return (
        text.replace("\u200b", "")
        .replace("\ufeff", "")
        .replace("\uf9e1", "李")
        .replace("\u2027", "·")
    )


def parse_donga_article(md_path: Path, pub_date: str, created_us: int, photos: list[Path] | None = None) -> dict:
    raw = normalize_source_text(md_path.read_text(encoding="utf-8"))
    paras = [p.strip() for p in re.split(r"\n\s*\n", raw) if p.strip()]

    title = ""
    reporters = ""
    deck_lines: list[str] = []
    body_paras: list[str] = []
    skip_caption: str | None = None
    in_body = False

    for p in paras:
        if p.startswith("# ") and not title:
            title = p[2:].strip()
            continue
        if not in_body:
            if p == "---":
                in_body = True
            elif "· 동아일보" in p and not p.startswith("Source:"):
                rep_raw = p.split("· 동아일보")[0].strip()
                reporters = "·".join(r.strip() for r in rep_raw.split(",") if r.strip())
            continue

        if p.startswith("## "):
            raw_deck = p[3:].replace(r"\[", "[").replace(r"\]", "]")
            deck_lines = [ln.strip() for ln in raw_deck.splitlines() if ln.strip()]
            continue
        if (
            "@donga.com" in p
            or p.startswith("© dongA.com")
            or p.startswith("-   좋아요")
            or p.startswith("### 지금 뜨는 뉴스")
        ):
            break
        if p.startswith("!["):
            m = re.match(r"^!\[(.*?)\]\(.*\)$", p, re.DOTALL)
            skip_caption = norm(m.group(1)) if m else None
            continue
        if skip_caption and norm(p) == skip_caption:
            skip_caption = None
            continue
        skip_caption = None
        body_paras.append(p)

    blocks: list[dict] = []
    if deck_lines:
        blocks.append({"kind": "pullquote", "text": "  \n".join(deck_lines)})
    valid_photos = [ph for ph in (photos or []) if ph.exists()]
    if len(valid_photos) == 3 and len(body_paras) >= 7:
        # Place the 3 Dong-A Ilbo Blue House dinner photos alternating Right -> Left -> Right:
        # Photo 1 (Right) beside para 1; Photo 2 (Left) starting at para 3 ("김 대표는...") + para 4;
        # Photo 3 (Right) beside paras 5-6; para 7 full-width.
        blocks.append({"kind": "sidepara", "text": body_paras[0], "img": valid_photos[0], "max_w": 50.0})
        blocks.append({"kind": "para", "text": body_paras[1]})
        blocks.append({
            "kind": "sidegroup",
            "paras": [body_paras[2], body_paras[3]],
            "img": valid_photos[1],
            "max_w": 42.0,
            "align": "left",
        })
        blocks.append({
            "kind": "sidegroup",
            "paras": [body_paras[4], body_paras[5]],
            "img": valid_photos[2],
            "max_w": 54.0,
        })
        for bp in body_paras[6:]:
            blocks.append({"kind": "para", "text": bp})
    else:
        for bp_idx, bp in enumerate(body_paras):
            if bp_idx == 0 and valid_photos:
                blocks.append({"kind": "sidepara", "text": bp, "img": valid_photos[0]})
            else:
                blocks.append({"kind": "para", "text": bp})

    created = datetime.fromtimestamp(created_us / 1e6, KST)
    meta = f"동아일보 · {reporters} 기자 · {pub_date}" if reporters else f"동아일보 · {pub_date}"
    return {
        "rough_order": 900,
        "text": "\n\n".join([title] + deck_lines + body_paras),
        "created": created,
        "created_us": created_us,
        "edited": created,
        "keep_name": md_path.name,
        "image": None,
        "annotations": [],
        "preparsed": {
            "title": title,
            "deck": None,
            "meta": meta,
            "kicker": None,
            "frame": "cited",
            "badge": "인용 기사 · 동아일보",
            "side_lead_count": 0,
            "blocks": blocks,
            "bmark_label": shorten_label(title),
            "char_len": sum(len(bp) for bp in body_paras) + len(title),
            "fresh_page": True,
            "created": created,
            "date_str": format_date(created),
            "short_date": format_short_date(created),
            "image": None,
            "inline_image_section": None,
            "annotations": [],
        },
    }


def parse_park_highlight(full_md_path: Path, keep_dir: Path, created_us: int) -> dict:
    raw = normalize_source_text(full_md_path.read_text(encoding="utf-8"))
    lines = raw.splitlines()

    # Extract verified speaker turns from JTBC's clean transcript matching 박범계_하이라이트.md:
    # starts at 정영진's university student declaration prompt and ends at 박범계's
    # "그런 상황에서 지금 철회를 얘기하는 것은 큰일 날 얘기입니다."
    turns: list[tuple[str, list[str]]] = []
    cur_speaker: str | None = None
    cur_lines: list[str] = []
    for ln in lines:
        s = ln.strip()
        if s.startswith("▶"):
            if cur_speaker and cur_lines:
                turns.append((cur_speaker, cur_lines))
            cur_speaker = s[1:].strip()
            cur_lines = []
        elif cur_speaker is not None and s:
            cur_lines.append(s)
    if cur_speaker and cur_lines:
        turns.append((cur_speaker, cur_lines))

    highlight_turns: list[tuple[str, list[str]]] = []
    capturing = False
    for speaker, t_lines in turns:
        joined = " ".join(t_lines)
        if not capturing and speaker == "정영진" and "대학생들 시국 선언" in joined:
            capturing = True
            trimmed: list[str] = []
            started = False
            for tl in t_lines:
                if not started and "대학생들 시국 선언" in tl:
                    idx = tl.index("대학생들 시국 선언")
                    trimmed.append(tl[idx:])
                    started = True
                elif started:
                    trimmed.append(tl)
            highlight_turns.append((speaker, trimmed))
            continue
        if capturing:
            highlight_turns.append((speaker, t_lines))
            if speaker == "박범계" and "큰일 날 얘기입니다" in joined:
                break

    blocks: list[dict] = []
    prev_was_question = False
    for idx, (speaker, t_lines) in enumerate(highlight_turns):
        if speaker in ("정영진", "채윤경"):
            q_text = f"{speaker} · {' '.join(t_lines)}"
            if idx == 0:
                pos = "lead"
            elif prev_was_question:
                pos = "cont"
            else:
                pos = "normal"
            blocks.append({"kind": "qaq", "text": q_text, "pos": pos})
            prev_was_question = True
        else:
            prev_was_question = False
            tag = f"`{{\\sffamily\\fontsize{{9.4}}{{13.4}}\\selectfont\\bfseries {speaker}\\enspace\\textperiodcentered}}`{{=latex}}"
            # Group long multi-sentence answers cleanly while preserving verbatim text
            if len(t_lines) >= 5 and any(tl.startswith(("그러니까 제가 대학을", "그런 차원에서 더욱 중요한")) for tl in t_lines):
                split_idx = next(
                    i for i, tl in enumerate(t_lines)
                    if tl.startswith(("그러니까 제가 대학을", "그런 차원에서 더욱 중요한"))
                )
                first_part = " ".join(t_lines[:split_idx])
                second_part = " ".join(t_lines[split_idx:])
                blocks.append({"kind": "para", "text": f"{tag} {first_part}"})
                blocks.append({"kind": "para", "text": second_part})
            else:
                blocks.append({"kind": "para", "text": f"{tag} {' '.join(t_lines)}"})

    title = "박범계 “탄핵 소추안 철회? 큰일날 소리… 그러면 당 닫아야”"
    meta = "JTBC 〈장르만 여의도〉 · 방송 2026.12.23 · 진행 정영진 · 출연 박범계 더불어민주당 의원, 채윤경 기자"
    thumb = resolve_keep_image(keep_dir, PARK_THUMBNAIL_IMAGE)
    created = datetime.fromtimestamp(created_us / 1e6, KST)
    char_total = sum(len(" ".join(tl)) for _, tl in highlight_turns) + len(title)

    return {
        "rough_order": 899,
        "text": title,
        "created": created,
        "created_us": created_us,
        "edited": created,
        "keep_name": full_md_path.name,
        "image": thumb,
        "annotations": [],
        "preparsed": {
            "title": title,
            "deck": None,
            "meta": meta,
            "kicker": None,
            "frame": "cited",
            "badge": "인용 인터뷰 · JTBC 〈장르만 여의도〉",
            "side_lead_count": 1,
            "blocks": blocks,
            "bmark_label": shorten_label(title),
            "char_len": char_total,
            "fresh_page": True,
            "created": created,
            "date_str": format_date(created),
            "short_date": format_short_date(created),
            "image": thumb,
            "inline_image_section": None,
            "annotations": [],
        },
    }


def clean_gpt_prose(text: str) -> str:
    """Strip inline markdown bold/code highlights inside serif ChatGPT body paragraphs."""
    out = re.sub(r"`\"([^\"]+)\"`", r"“\1”", text)
    out = re.sub(r"`<([^>]+)>`", r"〈\1〉", out)
    out = re.sub(r"<([^>]+)>", r"〈\1〉", out)
    out = re.sub(r"`([^`]+)`", r"\1", out)
    out = re.sub(r"\*\*(.+?)\*\*", r"\1", out)
    return out


def abbreviate_quoted_passage(passage: str) -> str:
    """Condense a long copy-pasted prior-turn GPT excerpt into a clean word-boundary bookend quote."""
    clean = re.sub(r"\s+", " ", clean_gpt_prose(passage)).strip().strip("“”\"")
    words = clean.split(" ")
    if len(words) > 20:
        head = " ".join(words[:10]).rstrip(" ,·.")
        tail = " ".join(words[-10:]).lstrip(" ,·")
        if not tail.endswith((".", "!", "?", "…")):
            tail = tail + "…"
        return f"“{head} … {tail}”"
    return f"“{clean}”"


def load_epilogue_entry(epilogue_md: Path) -> dict | None:
    if not epilogue_md.exists():
        return None
    raw = normalize_source_text(epilogue_md.read_text(encoding="utf-8")).strip()
    if not raw:
        return None

    segments = [seg.strip() for seg in re.split(r"\n---\n", raw) if seg.strip()]
    # Exclude the final "소름이다. 그런 거엿다니 ㅎㄷㄷ" exchange from the PDF without altering 깨달음.md
    if len(segments) >= 4 and segments[-2].startswith("소름이다."):
        segments = segments[:-2]
    blocks: list[dict] = []
    prev_answer_norm = ""

    for seg_idx, seg in enumerate(segments):
        s_paras = [sp.strip() for sp in re.split(r"\n\s*\n", seg) if sp.strip()]
        if seg_idx % 2 == 0:
            if any(sp.startswith(">") for sp in s_paras):
                combined_parts: list[str] = []
                for sp in s_paras:
                    if sp.startswith(">"):
                        v_lines = [ln.lstrip(">").strip() for ln in sp.splitlines() if ln.strip()]
                        joined_v = "\\\\".join(v_lines)
                        combined_parts.append(f"`\\gptverse{{{joined_v}}}`{{=latex}}")
                    else:
                        txt = " ".join(ln.strip() for ln in sp.splitlines() if ln.strip())
                        txt = (
                            txt.replace("정수엿던", "정수였던")
                            .replace("깨달앗다.", "깨달았다.")
                            .replace("거엿다니", "거였다니")
                        )
                        txt = re.sub(r'"([^"]+)"', r"“\1”", txt)
                        combined_parts.append(txt)
                blocks.append({"kind": "gptq", "lines": [" ".join(combined_parts)], "sep": seg_idx > 0})
                continue

            q_lines = []
            if (
                len(s_paras) >= 2
                and len(s_paras[0]) >= 120
                and (norm_loose(s_paras[0])[:40] in prev_answer_norm or s_paras[-1].startswith("설명해라"))
            ):
                abb = abbreviate_quoted_passage(s_paras[0])
                q_lines.append(f"`\\gptquoteref{{{abb}}}`{{=latex}}")
                for sp in s_paras[1:]:
                    q_lines.append(" ".join(ln.strip() for ln in sp.splitlines() if ln.strip()))
            else:
                for sp in s_paras:
                    txt = " ".join(ln.strip() for ln in sp.splitlines() if ln.strip())
                    txt = (
                        txt.replace("정수엿던", "정수였던")
                        .replace("깨달앗다.", "깨달았다.")
                        .replace("거엿다니", "거였다니")
                    )
                    txt = re.sub(r'"([^"]+)"', r"“\1”", txt)
                    q_lines.append(txt)
            blocks.append({"kind": "gptq", "lines": q_lines, "sep": seg_idx > 0})
        else:
            prev_answer_norm = norm_loose(seg)
            for sp in s_paras:
                if sp.startswith("### "):
                    blocks.append({"kind": "h4", "text": clean_gpt_prose(sp[4:].strip())})
                else:
                    blocks.append({"kind": "para", "text": clean_gpt_prose(sp)})

    created = datetime(2026, 12, 24, 19, 0, 0, tzinfo=KST)
    first_q = segments[0].splitlines()[0].strip() if segments else "에필로그 대화"
    return {
        "rough_order": 999,
        "text": raw,
        "created": created,
        "created_us": int(created.timestamp() * 1e6),
        "edited": created,
        "keep_name": epilogue_md.name,
        "image": None,
        "annotations": [],
        "preparsed": {
            "title": None,
            "deck": None,
            "meta": None,
            "kicker": None,
            "frame": "red",
            "badge": "DIALOGUE WITH CHATGPT",
            "side_lead_count": 0,
            "blocks": blocks,
            "bmark_label": shorten_label(first_q),
            "char_len": len(raw),
            "fresh_page": True,
            "created": created,
            "date_str": format_date(created),
            "short_date": format_short_date(created),
            "image": None,
            "inline_image_section": None,
            "annotations": [],
        },
    }


def load_bio_entry(bio_md: Path) -> dict | None:
    if not bio_md.exists():
        return None
    raw = normalize_source_text(bio_md.read_text(encoding="utf-8")).strip()
    if not raw:
        return None

    segments = [seg.strip() for seg in re.split(r"\n---\n", raw) if seg.strip()]
    blocks: list[dict] = []

    for seg_idx, seg in enumerate(segments):
        s_paras = [sp.strip() for sp in re.split(r"\n\s*\n", seg) if sp.strip()]
        if seg_idx % 2 == 0:
            is_turn4 = seg_idx == 6 and seg.startswith("야 이거 엄청 징그러운 결말이네")
            if seg_idx > 0:
                blocks.append({"kind": "raw", "latex": "\\newpage\\greentight" if is_turn4 else "\\newpage"})
            q_lines: list[str] = []
            for sp in s_paras:
                for ln in sp.splitlines():
                    ln = ln.strip()
                    if not ln:
                        continue
                    ln = (
                        ln.replace("고품질이엇자나.", "고품질이었잖아.")
                        .replace("성공햇고", "성공했고")
                        .replace("어떻개", "어떻게")
                        .replace("아니엇던 거자나.", "아니었던 거잖아.")
                        .replace("쪽애서는", "쪽에서는")
                    )
                    q_lines.append(ln)
            if is_turn4 and len(q_lines) == 5:
                q_lines = [
                    f"{q_lines[0]}. {q_lines[1]} {q_lines[2]}.",
                    f"{q_lines[3]}. {q_lines[4]}.",
                ]
            blocks.append({"kind": "gptq", "lines": q_lines, "sep": False})
        else:
            list_buf: list[str] = []

            def flush_list() -> None:
                if list_buf:
                    blocks.append({"kind": "list", "text": "\n".join(list_buf)})
                    list_buf.clear()

            for sp in s_paras:
                lines = [ln.strip() for ln in sp.splitlines() if ln.strip()]
                if all(ln.startswith("* ") for ln in lines):
                    for ln in lines:
                        rest = ln[2:].strip()
                        colon_m = re.match(r"^\*\*([^*]+:)\*\*\s*(.*)$", rest)
                        if colon_m:
                            head_clean = clean_gpt_prose(colon_m.group(1))
                            body_clean = clean_gpt_prose(colon_m.group(2))
                            list_buf.append(f"* **{head_clean}** {body_clean}")
                        else:
                            list_buf.append(f"* {clean_gpt_prose(rest)}")
                    continue
                flush_list()
                if sp.startswith("### "):
                    blocks.append({"kind": "h4", "text": clean_gpt_prose(sp[4:].strip())})
                elif len(lines) == 1 and lines[0].startswith("**") and lines[0].endswith("**") and len(lines[0]) < 80:
                    blocks.append({"kind": "h4", "text": clean_gpt_prose(lines[0][2:-2].strip())})
                else:
                    blocks.append({"kind": "para", "text": clean_gpt_prose(sp)})
            flush_list()

    created = datetime(2026, 12, 24, 20, 30, 0, tzinfo=KST)
    first_q = segments[0].splitlines()[0].strip() if segments else "생물 에필로그"
    return {
        "rough_order": 1000,
        "text": raw,
        "created": created,
        "created_us": int(created.timestamp() * 1e6),
        "edited": created,
        "keep_name": bio_md.name,
        "image": None,
        "annotations": [],
        "preparsed": {
            "title": None,
            "deck": None,
            "meta": None,
            "kicker": None,
            "frame": "green",
            "badge": "DIALOGUE WITH CHATGPT",
            "side_lead_count": 0,
            "blocks": blocks,
            "bmark_label": shorten_label(first_q),
            "char_len": len(raw),
            "fresh_page": True,
            "created": created,
            "date_str": format_date(created),
            "short_date": format_short_date(created),
            "image": None,
            "inline_image_section": None,
            "annotations": [],
        },
    }


def load_newspaper_entries(newspaper_dir: Path, keep_dir: Path) -> list[dict]:
    if not newspaper_dir.exists():
        return []
    out: list[dict] = []
    park_files = sorted(newspaper_dir.glob("박범계 -탄핵 소추안 철회-*.md"))
    if park_files:
        # Matches Google Keep note 2026-12-24T12_12_52.252+09_00.json (2026-12-23 22:37:57 KST)
        out.append(parse_park_highlight(park_files[0], keep_dir, created_us=1798033077441530))

    lee_files = sorted(newspaper_dir.glob("*김민석*정청래*6시간*.md"))
    if lee_files:
        # Matches Google Keep clip timestamp on 2026-12-24 13:12 KST (placed first of the 80m/81m pair)
        lee_photos = [
            newspaper_dir / "135159490.1.jpg",
            newspaper_dir / "135159444.1.jpg",
            newspaper_dir / "135159448.1.jpg",
        ]
        out.append(parse_donga_article(lee_files[0], pub_date="2026.12.08", created_us=1798085530081643, photos=lee_photos))

    han_files = sorted(newspaper_dir.glob("*빨간색 파일*.md"))
    if han_files:
        # Matches Google Keep clip timestamp on 2026-12-24 13:12 KST (placed second of the 80m/81m pair)
        out.append(parse_donga_article(han_files[0], pub_date="2024.10.22", created_us=1798085537361667))

    return out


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
            index += 1
            continue

        np_part = norm(part)
        lp_part = norm_loose(part)
        candidates = []
        for note in notes:
            data = note["data"]
            raw_k = (data.get("title", "") + "\n" + data.get("textContent", "")).strip()
            ktxt = norm(raw_k)
            if not ktxt:
                continue
            lktxt = norm_loose(raw_k)
            if np_part == ktxt:
                candidates.append((4, len(data.get("attachments", [])), note["edited"], note))
            elif np_part in ktxt:
                candidates.append((3, len(data.get("attachments", [])), note["edited"], note))
            elif lp_part in lktxt:
                candidates.append((2, len(data.get("attachments", [])), note["edited"], note))
            elif np_part[:60] in ktxt or (len(lp_part) >= 12 and lp_part[:36] in lktxt):
                candidates.append((1, len(data.get("attachments", [])), note["edited"], note))
        if not candidates:
            raise SystemExit(f"No Keep note matched rough section #{index + 1}: {part[:80]!r}")
        candidates.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
        best = candidates[0][3]

        grouped_texts = [part]
        best_raw = (best["data"].get("title", "") + "\n" + best["data"].get("textContent", "")).strip()
        ktxt_full = norm(best_raw)
        lktxt_full = norm_loose(best_raw)
        while index + 1 < len(parts):
            nxt = parts[index + 1]
            if nxt.startswith("!["):
                break
            np_nxt = norm(nxt)
            lp_nxt = norm_loose(nxt)
            if np_nxt in ktxt_full or (lp_nxt and lp_nxt in lktxt_full):
                index += 1
                grouped_texts.append(nxt)
            elif len(grouped_texts) > 1 and not any(
                np_nxt in norm((n["data"].get("title", "") + "\n" + n["data"].get("textContent", "")).strip())
                or np_nxt[:60] in norm((n["data"].get("title", "") + "\n" + n["data"].get("textContent", "")).strip())
                or (len(lp_nxt) >= 12 and lp_nxt[:36] in norm_loose((n["data"].get("title", "") + "\n" + n["data"].get("textContent", "")).strip()))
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
        })
        index += 1

    entries.extend(load_newspaper_entries(rough_md.parent.parent / "newspaper", keep_dir))
    ordered = sort_chronologically(entries)

    # Merge the Dec 7 Yangjangpi dinner + 80-minute midnight meeting pair into a single
    # ChatGPT dialogue using the original 3-turn conversation in politics/rough/idea.md.
    idea_md = rough_md.parent / "idea.md"
    if idea_md.exists():
        merged: list[dict] = []
        i = 0
        while i < len(ordered):
            cur = ordered[i]
            if (
                cur["text"].startswith("청와대 정무수석의 서면브리핑만 보면 12월 7일 저녁은")
                and i + 1 < len(ordered)
                and ordered[i + 1]["text"].startswith("12월 7일 밤 청와대 만찬부터 12월 22일 국무회의까지")
            ):
                nxt = ordered[i + 1]
                merged.append({
                    **cur,
                    "text": idea_md.read_text(encoding="utf-8").replace("\u200b", "").replace("\ufeff", "").strip(),
                    "idea_dialogue": True,
                    "dinner_image": cur["image"],
                    "maebul_image": nxt["image"],
                    "image": None,
                })
                i += 2
                continue
            merged.append(cur)
            i += 1
        ordered = merged

    epilogue = load_epilogue_entry(rough_md.parent / "깨달음.md")
    if epilogue is not None:
        ordered.append(epilogue)

    bio = load_bio_entry(rough_md.parent / "생물.md")
    if bio is not None:
        ordered.append(bio)

    return ordered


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
    """Convert one raw entry into structured title, deck, meta, frame voice, and body blocks."""
    if "preparsed" in entry:
        return entry["preparsed"]

    raw = entry["text"].strip()
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", raw) if p.strip()]
    p0 = paragraphs[0]

    title: str | None = None
    deck: str | None = None
    meta: str | None = None
    kicker: str | None = None
    frame: str | None = None        # None | "cited" | "gpt"
    badge: str | None = None
    side_lead_count: int = 0
    image: Path | None = entry["image"]
    inline_image_section: tuple[str, Path] | None = None
    body_paras = paragraphs

    # --- Editorial voice & archival classification ---
    if p0.startswith("Spring has come, but it is not spring"):
        title = p0
        meta = paragraphs[1]  # JoongAng Ilbo, April 25th 1980
        frame = "cited"
        badge = "CITED COLUMN · JOONGANG ILBO, 25 APRIL 1980"
        side_lead_count = 2   # Matches Kim Jong-pil photo height cleanly
        body_paras = paragraphs[2:]
    elif p0.startswith("At the invitation of President Ronald W. Reagan"):
        frame = "cited"
        badge = "CITED DOCUMENT · U.S.–ROK JOINT COMMUNIQUE, 1981"
        side_lead_count = 2
    elif p0.startswith("GEOFFREY HINTON:"):
        frame = "cited"
        badge = "CITED INTERVIEW · GEOFFREY HINTON"
        side_lead_count = 2
    elif p0.startswith("[이상렬의 시시각각]"):
        lines = [ln.strip() for ln in p0.splitlines() if ln.strip()]
        title = " ".join(lines)
        meta = f"{paragraphs[1]} · {paragraphs[2]} · 입력 2026.12.11 00:17"
        frame = "cited"
        badge = "인용 칼럼 · 중앙일보"
        body_paras = paragraphs[3:]
    elif p0.startswith("[단독] 최민희 비공개 간담회"):
        title = p0
        t_line = re.sub(r"\s+", " ", paragraphs[1]).replace(" 수정 ", " · 수정 ")
        meta = f"{paragraphs[2]} · {t_line}"
        frame = "cited"
        badge = "인용 기사 · 시사저널 녹취록 전문"
        side_lead_count = 1
        body_paras = paragraphs[3:]
    elif p0.startswith("골든타임 2초"):
        title = p0
        frame = "gpt"
        badge = "CHATGPT"
        side_lead_count = 2   # Scene line + first paragraph beside sushi photo
        body_paras = paragraphs[1:]
    elif p0.startswith("11월 16일 방송의 마지막 10분은"):
        frame = "gpt"
        badge = "CHATGPT"
        side_lead_count = 1
    elif p0.startswith("이번 조희대 대법원장 탄핵을 둘러싸고"):
        custom_img = Path(__file__).resolve().parent / "rough/jh_20260816_27.png"
        if custom_img.exists():
            image = custom_img
    elif p0.startswith("HUMAN:"):
        frame = "gpt"
        badge = "DIALOGUE WITH CHATGPT"
    elif p0.startswith("민주당 강경파의 필승"):
        frame = "gpt"
        badge = "DIALOGUE WITH CHATGPT"
    elif entry.get("idea_dialogue"):
        frame = "gpt"
        badge = "DIALOGUE WITH CHATGPT"
    elif p0.startswith("청와대 정무수석의 서면브리핑만 보면 12월 7일 저녁은"):
        title = "양장피 만찬의 실제 내용과 분위기"
    elif p0.startswith("12월 7일 밤 청와대 만찬부터 12월 22일 국무회의까지"):
        title = "자정을 넘긴 80분 독대의 행간"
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
        if title == "Who Chooses South Korea’s Supreme Court?":
            keep_dir = Path(__file__).resolve().parent / "Keep"
            part1_img = keep_dir / SUPREME_COURT_PART1_IMAGE
            if part1_img.exists():
                image = part1_img

    # --- Build structured body blocks ---
    blocks: list[dict] = []

    # Case 0: Unified 3-turn ChatGPT dialogue from politics/rough/idea.md
    if entry.get("idea_dialogue"):
        segments = [seg.strip() for seg in re.split(r"\n---\n", raw) if seg.strip()]
        for seg_idx, seg in enumerate(segments):
            s_paras = [sp.strip() for sp in re.split(r"\n\s*\n", seg) if sp.strip()]
            if seg_idx % 2 == 0:
                q_lines: list[str] = []
                had_prior_gpt = False
                for q_idx, sp in enumerate(s_paras):
                    if seg_idx == 0 and q_idx == 0 and sp.startswith("12월의 이 ‘청와대의 침묵’이"):
                        # Tail end of GPT's previous turn before the user replies: upright serif + turn divider below.
                        blocks.append({"kind": "gptprior", "text": f"… {sp}"})
                        had_prior_gpt = True
                        continue
                    for ln in sp.splitlines():
                        ln = ln.strip()
                        if ln:
                            q_lines.append(ln)
                if q_lines:
                    blocks.append({"kind": "gptq", "lines": q_lines, "sep": seg_idx > 0 or had_prior_gpt})
            else:
                for sp_idx, sp in enumerate(s_paras):
                    if sp.startswith("### "):
                        blocks.append({"kind": "h4", "text": sp[4:].strip()})
                        continue
                    lines = [ln.strip() for ln in sp.splitlines() if ln.strip()]
                    if len(lines) == 1 and lines[0].startswith("**") and lines[0].endswith("**") and len(lines[0]) < 80:
                        blocks.append({"kind": "h4", "text": lines[0][2:-2].strip()})
                        continue
                    if len(lines) >= 2 and lines[0].startswith("**") and lines[0].endswith("**") and len(lines[0]) < 80:
                        blocks.append({"kind": "h4", "text": lines[0][2:-2].strip()})
                        rest_text = " ".join(lines[1:])
                        blocks.append({"kind": "para", "text": re.sub(r"\*\*(.+?)\*\*", r"\1", rest_text)})
                        continue
                    if all(ln.startswith(("* ", "1. ", "2. ", "3. ")) for ln in lines):
                        list_lines = []
                        for ln in lines:
                            m_prefix = re.match(r"^(\*\s+|\d+\.\s+)(.*)$", ln)
                            marker, rest = (m_prefix.group(1), m_prefix.group(2)) if m_prefix else ("- ", ln)
                            colon_m = re.match(r"^\*\*([^*]+:)\*\*\s*(.*)$", rest)
                            if colon_m:
                                body_clean = re.sub(r"\*\*(.+?)\*\*", r"\1", colon_m.group(2))
                                list_lines.append(f"{marker}**{colon_m.group(1)}** {body_clean}")
                            else:
                                list_lines.append(f"{marker}{re.sub(r'\*\*(.+?)\*\*', r'\1', rest)}")
                        blocks.append({"kind": "list", "text": "\n".join(list_lines)})
                        continue
                    cleaned_para = re.sub(r"\*\*(.+?)\*\*", r"\1", sp)
                    # Attach Yangjangpi dinner photo at top of Turn 2 reply,
                    # and the plenary impeachment session photo at top of Turn 3 reply!
                    plenary_img = Path(__file__).resolve().parent / "newspaper/26c74e88-4ea7-4517-aef5-eec3e72c8056.png"
                    if sp_idx == 0 and cleaned_para.startswith("청와대 정무수석의 서면브리핑만 보면") and entry.get("dinner_image"):
                        blocks.append({"kind": "sidepara", "text": cleaned_para, "img": entry["dinner_image"]})
                    elif sp_idx == 0 and cleaned_para.startswith("12월 7일 밤 청와대 만찬부터") and plenary_img.exists():
                        blocks.append({"kind": "sidepara", "text": cleaned_para, "img": plenary_img, "max_w": 52.0})
                    else:
                        blocks.append({"kind": "para", "text": cleaned_para})

    # Case 1: Entry 40 (Jeong Young-jin channel dialogue with ChatGPT) — white prompt cards + reply photo
    elif p0.startswith("HUMAN:"):
        turns = [seg.strip() for seg in re.split(r"\n---\n", raw) if seg.strip()]
        used_photo = False
        for t_idx, turn in enumerate(turns):
            t_paras = [tp.strip() for tp in re.split(r"\n\s*\n", turn) if tp.strip()]
            first_p = t_paras[0]
            if first_p.startswith("HUMAN:"):
                t_paras[0] = first_p[len("HUMAN:") :].strip()
                q_lines = [qp for qp in t_paras if qp]
                blocks.append({"kind": "gptq", "lines": q_lines, "sep": t_idx > 0})
            else:
                if first_p.startswith("ChatGPT:"):
                    t_paras[0] = first_p[len("ChatGPT:") :].strip()
                for a_idx, ap in enumerate(t_paras):
                    if not ap:
                        continue
                    if not used_photo and a_idx == 0 and image is not None:
                        blocks.append({"kind": "sidepara", "text": ap, "img": image})
                        used_photo = True
                    else:
                        blocks.append({"kind": "para", "text": ap})
        image = None

    # Case 2: Closing multi-turn dialogue with ChatGPT
    elif p0.startswith("민주당 강경파의 필승"):
        segments = [seg.strip() for seg in re.split(r"\n---\n", raw) if seg.strip()]
        used_photo = False
        for seg_idx, seg in enumerate(segments):
            s_paras = [sp.strip() for sp in re.split(r"\n\s*\n", seg) if sp.strip()]
            if seg_idx % 2 == 0:
                q_lines = [" ".join(ln.strip() for ln in sp.splitlines() if ln.strip()) for sp in s_paras]
                blocks.append({"kind": "gptq", "lines": q_lines, "sep": seg_idx > 0})
            else:
                for a_idx, sp in enumerate(s_paras):
                    if sp.startswith("### "):
                        blocks.append({"kind": "h4", "text": sp[4:].strip()})
                        continue
                    if not used_photo and a_idx == 0 and image is not None:
                        blocks.append({"kind": "sidepara", "text": sp, "img": image})
                        used_photo = True
                    else:
                        blocks.append({"kind": "para", "text": sp})
        image = None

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
            if bp == "===":
                part2_img = Path(__file__).resolve().parent / "Keep" / SUPREME_COURT_PART2_IMAGE
                if title == "Who Chooses South Korea’s Supreme Court?" and part2_img.exists():
                    blocks.append({"kind": "piecebreak_img", "img": part2_img})
                else:
                    blocks.append({"kind": "raw", "latex": "\\piecebreak"})
            elif title and title.startswith("[이상렬의 시시각각]") and bp.startswith("독재정권 때도 없던 대법원장 탄핵"):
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
    if entry.get("idea_dialogue"):
        bmark_label = "양장피 만찬과 80분 독대의 행간 (ChatGPT 대화)"
    elif title:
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
        "frame": frame,
        "badge": badge,
        "side_lead_count": side_lead_count,
        "blocks": blocks,
        "bmark_label": bmark_label,
        "char_len": len(raw),
        "created": entry["created"],
        "date_str": format_date(entry["created"]),
        "short_date": format_short_date(entry["created"]),
        "image": image,
        "inline_image_section": inline_image_section,
        "annotations": entry["annotations"],
        "fresh_page": False,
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
    if parsed["frame"]:
        head_mm += 14.0
    return head_mm


def block_lines(block: dict, col_width_mm: float) -> int:
    if "lines_override" in block:
        return block["lines_override"]
    if block["kind"] == "photopair":
        return 10
    per_line = col_width_mm / EM_MM
    lines = 0
    if "paras" in block:
        raw_lines = block["paras"]
    elif "lines" in block:
        raw_lines = block["lines"]
    else:
        raw_lines = block.get("text", "").splitlines() or [""]
    for ln in raw_lines:
        lines += max(1, math.ceil(text_units(ln) / per_line))
    return max(1, lines)


def emit_block(block: dict, idx: int, blocks: list[dict]) -> list[str]:
    kind = block["kind"]
    if kind == "raw":
        return raw_latex(block["latex"])
    if kind == "h3":
        return ["", f"### `\\sqbullet\\enspace`{{=latex}}{block['text']}", ""]
    if kind == "h4":
        return ["", f"#### {block['text']}", ""]
    if kind == "gptprior":
        return ["", "::: gptprior", block["text"], ":::", ""]
    if kind == "gptverse":
        joined_v = "\\\\\n".join(f"\\koreantext{{}}{ln}\\latintext{{}}" for ln in block["lines"])
        return raw_latex(f"\\gptverse{{{joined_v}}}")
    if kind == "gptq":
        sep = "1" if block.get("sep") else "0"
        esc_lines = [
            re.sub(r"^(\d+)\.(\s)", r"\1\\.\2", ln).replace("→", "`{\\rmfamily\\bfseries →}`{=latex}")
            for ln in block["lines"]
        ]
        return ["", f'::: {{.gptq sep="{sep}"}}', "\n\n".join(esc_lines), ":::", ""]
    if kind == "qaq":
        pos = block.get("pos", "normal")
        q_txt = re.sub(r"^(\d+)\.(\s)", r"\1\\.\2", block["text"])
        return ["", f'::: {{.qaq pos="{pos}"}}', q_txt, ":::", ""]
    if kind == "list":
        return ["", block["text"], ""]
    if kind == "pullquote":
        return ["", "::: pullquote", block["text"], ":::", ""]
    if kind == "gptquote":
        return ["", "::: gptquote", "\n\n".join(block["paras"]), ":::", ""]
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
    workdir: Path,
    image_cache: dict[Path, tuple[Path, tuple[float, float]]],
) -> list[str]:
    def get_img(src: Path, crisp: bool = False) -> tuple[Path, tuple[float, float]]:
        if src not in image_cache:
            stem = workdir / f"img-{len(image_cache) + 1:03d}"
            image_cache[src] = prepare_image(src, stem, crisp=crisp)
        return image_cache[src]

    is_framed = bool(parsed["frame"])
    img_path: Path | None = None
    img_size: tuple[float, float] | None = None
    if parsed["image"]:
        is_chart_or_clip = parsed["image"].suffix.lower() == ".png" or parsed["image"].name.startswith(
            ("1a266630068", "1a2738c14b9", "1a28bcfe600")
        )
        img_path, img_size = get_img(parsed["image"], crisp=is_chart_or_clip)
        if parsed["image"].name.startswith("1a28bcfe600"):
            img_size = (72.0, 72.0)
        elif is_framed:
            # Slightly trimmer width inside inset tcolorbox (153mm inner measure)
            w, h = img_size
            max_w = 45.0 if parsed["title"] == "Spring has come, but it is not spring" else 54.0
            if w > max_w:
                h = h * (max_w / w)
                w = max_w
            img_size = (w, h)

    head_mm = estimate_head_mm(parsed)
    blocks = parsed["blocks"]
    measure_mm = TEXT_WIDTH_MM - 11.0 if is_framed else TEXT_WIDTH_MM

    mode = "plain"
    narrow_text_mm = 0.0
    if img_size and not is_framed:
        img_w, img_h = img_size
        narrow_w = measure_mm - img_w - GAP_MM
        narrow_text_mm = sum(block_lines(b, narrow_w) * LINE_MM + PARSKIP_MM for b in blocks)
        if parsed["annotations"]:
            narrow_text_mm += 6.5 * len(parsed["annotations"])
        has_early_special = any(b["kind"] in ("pullquote",) for b in blocks[:2])
        if narrow_text_mm <= img_h + 10.0 or (len(blocks) <= 2 and narrow_text_mm <= 68.0) or has_early_special:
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
    keep_whole = (mode != "side") and (total_mm <= KEEP_WHOLE_MM)

    if mode == "side" and img_size:
        need_mm = head_mm + max(img_size[1], narrow_text_mm) + 5.0
    elif keep_whole:
        need_mm = total_mm + 4.0
    elif mode == "wrap" and img_size:
        need_mm = head_mm + img_size[1] + 11.0
    else:
        first_lines = min(5, full_lines[0] if full_lines else 3)
        need_mm = head_mm + first_lines * LINE_MM + 8.0

    # Tail protection for long unframed entries spanning pages.
    tail_marks: dict[int, str] = {}
    if not is_framed and not keep_whole and mode != "side" and blocks:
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

    # Inside framed ChatGPT dialogues, wrap a short final closing Q&A turn (<= 18 lines)
    # in an unbreakable `keepgroup` so the ending never splits mid-turn across the last 2 pages.
    keepgroup_from: int | None = None
    if parsed["frame"] == "gpt" and blocks:
        last_q_idx = next(
            (i for i in range(len(blocks) - 1, -1, -1) if blocks[i]["kind"] == "gptq"),
            None,
        )
        if last_q_idx is not None and last_q_idx > 2 and sum(full_lines[last_q_idx:]) <= 18:
            keepgroup_from = last_q_idx

    bmark = escape_bookmark(f"{parsed['short_date']} — {parsed['bmark_label']}")
    attrs = [
        f'id="{entry_id}"',
        f'date="{parsed["date_str"]}"',
        f'need="{need_mm:.0f}"',
        f'bmark="{bmark}"',
        f'breakmode="{break_mode}"',
    ]
    if is_framed:
        attrs.append(f'frame="{parsed["frame"]}"')
        attrs.append(f'badge="{parsed["badge"]}"')
    if parsed["kicker"]:
        attrs.append(f'kicker="{parsed["kicker"]}"')
    if keep_whole:
        attrs.append('keep="1"')
    if mode in ("side", "wrap"):
        attrs.append(f'mode="{mode}"')
    if img_path and img_size and not is_framed:
        attrs += [f'img="{img_path}"', f'imgw="{img_size[0]:.1f}"']

    out = ["", f'::::::: {{.entry {" ".join(attrs)}}}']
    if parsed["title"]:
        out += [f'## {parsed["title"]}', ""]
    if parsed["deck"]:
        out += ["::: deck", parsed["deck"], ":::", ""]
    if parsed["meta"]:
        out += ["::: meta", parsed["meta"], ":::", ""]

    # Inside a breakable framed box (citedbox / gptbox), place any lead photo in an atomic top
    # `sidelead` block alongside the first N intro blocks (avoiding wrapfig inside tcolorbox).
    start_idx = 0
    if is_framed and img_path and img_size and parsed["side_lead_count"] > 0:
        n_side = min(parsed["side_lead_count"], len(blocks))
        out += ["", f'::: {{.sidelead img="{img_path}" imgw="{img_size[0]:.1f}"}}']
        for s_i in range(n_side):
            out += emit_block(blocks[s_i], s_i, blocks)
        out += ["", ":::", ""]
        start_idx = n_side

    inline_sec_prefix, inline_sec_img = parsed["inline_image_section"] or (None, None)
    end_idx = keepgroup_from if keepgroup_from is not None else len(blocks)
    for idx in range(start_idx, end_idx):
        b = blocks[idx]
        if idx in tail_marks:
            out += raw_latex(tail_marks[idx])

        if b["kind"] == "piecebreak_img":
            pb_img_path, pb_img_size = get_img(b["img"])
            out += raw_latex(f"\\WFclear\\Needspace{{{pb_img_size[1] + 18:.0f}mm}}")
            out += raw_latex("\\piecebreak")
            out += raw_latex(f"\\leadimage{{{pb_img_path}}}{{{pb_img_size[0]:.1f}mm}}")
            continue

        # Inline wrapfigure inside an entry (supports right default or align="left", plus crisp charts)
        if b["kind"] == "wrappara":
            sp_img_path, sp_img_size = get_img(b["img"], crisp=b.get("crisp", False))
            w, h = sp_img_size
            if "width_mm" in b:
                h = h * (b["width_mm"] / w)
                w = b["width_mm"]
            else:
                max_w = b.get("max_w", 54.0)
                if w > max_w:
                    h = h * (max_w / w)
                    w = max_w
            img_tex = (
                f"\\includegraphics[width={w:.1f}mm]{{{sp_img_path}}}"
                if not b.get("border", True)
                else f"\\imgframe{{{sp_img_path}}}{{{w:.1f}mm}}"
            )
            if b.get("align") == "left":
                out += raw_latex(
                    f"\\WFclear\\begin{{wrapfigure}}{{l}}{{{w:.1f}mm}}"
                    f"\\vspace{{{IMAGE_SHIFT}}}\\noindent{img_tex}\\end{{wrapfigure}}"
                )
            else:
                if b.get("border", True):
                    out += raw_latex(f"\\WFclear\\leadimage{{{sp_img_path}}}{{{w:.1f}mm}}")
                else:
                    out += raw_latex(
                        f"\\WFclear\\begin{{wrapfigure}}{{r}}{{{w:.1f}mm}}"
                        f"\\vspace{{{IMAGE_SHIFT}}}\\noindent{img_tex}\\end{{wrapfigure}}"
                    )
            out += ["", b["text"], ""]
            if b.get("finish", True):
                out += raw_latex("\\entryfinish")
            continue

        if b["kind"] == "sidepara":
            sp_img_path, sp_img_size = get_img(b["img"])
            w, h = sp_img_size
            max_w = b.get("max_w", 54.0)
            if w > max_w:
                h = h * (max_w / w)
                w = max_w
            align_attr = f' align="{b["align"]}"' if b.get("align") else ""
            out += ["", f'::: {{.sidelead img="{sp_img_path}" imgw="{w:.1f}"{align_attr}}}', "", b["text"], "", ":::", ""]
            continue

        if b["kind"] == "sidegroup":
            sp_img_path, sp_img_size = get_img(b["img"])
            w, h = sp_img_size
            max_w = b.get("max_w", 54.0)
            if w > max_w:
                h = h * (max_w / w)
                w = max_w
            align_attr = f' align="{b["align"]}"' if b.get("align") else ""
            out += ["", f'::: {{.sidelead img="{sp_img_path}" imgw="{w:.1f}"{align_attr}}}']
            for p_txt in b["paras"]:
                out += ["", p_txt]
            out += ["", ":::", ""]
            continue

        if b["kind"] == "photopair":
            p1 = get_img(b["imgs"][0], crisp=True)[0]
            p2 = get_img(b["imgs"][1], crisp=True)[0]
            out += raw_latex(f"\\photopair{{{p1}}}{{{p2}}}")
            continue

        # Move the Maebul Show photo directly beneath Section 4's heading!
        if inline_sec_prefix and b["kind"] == "h4" and b["text"].startswith(inline_sec_prefix):
            sec_img_path, sec_img_size = get_img(inline_sec_img)
            out += raw_latex(f"\\Needspace{{{sec_img_size[1] + 22:.0f}mm}}")
            out += emit_block(b, idx, blocks)
            out += raw_latex(f"\\leadimage{{{sec_img_path}}}{{{sec_img_size[0]:.1f}mm}}")
            continue

        out += emit_block(b, idx, blocks)

    if keepgroup_from is not None:
        out += raw_latex("\\gptturnsep")
        out += ["", "::: keepgroup"]
        for idx in range(keepgroup_from, len(blocks)):
            b = blocks[idx]
            if idx == keepgroup_from and b["kind"] == "gptq":
                b = {**b, "sep": False}
            out += emit_block(b, idx, blocks)
        out += ["", ":::", ""]

    if parsed["annotations"]:
        out += ["", "::: links", ""]
        for ann_title, ann_url in parsed["annotations"]:
            label = ann_title or ann_url
            out.append(f"- [{label}](<{ann_url}>)")
        out += ["", ":::", ""]

    out += ["", ":::::::", ""]
    return out


def load_gemini_light_entries(gemini_dir: Path) -> list[dict]:
    """Load the closing Yonhap Gallup clip, Gemini Q&As, and final editorial for politics-light.pdf."""
    out: list[dict] = []
    if not gemini_dir.exists():
        return out

    yna_candidates = sorted(gemini_dir.glob("법원 신뢰도 41%*.md"))
    if yna_candidates:
        yna_md = yna_candidates[0]
        raw_yna = normalize_source_text(yna_md.read_text(encoding="utf-8")).replace("％", "%")
        paras_yna = [p.strip() for p in re.split(r"\n\s*\n", raw_yna) if p.strip()]
        yna_title = ""
        yna_reporter = ""
        yna_deck: list[str] = []
        yna_body: list[str] = []
        in_body = False
        skip_img_meta = 0
        for p in paras_yna:
            if p.startswith("# ") and not yna_title:
                yna_title = p[2:].replace(r"\[", "[").replace(r"\]", "]").strip()
                continue
            if not in_body:
                if p == "---":
                    in_body = True
                elif "· 연합뉴스" in p and not p.startswith("Source:"):
                    yna_reporter = p.split("· 연합뉴스")[0].strip()
                continue
            if p.startswith("## "):
                yna_deck = [ln.strip() for ln in p[3:].splitlines() if ln.strip()]
                continue
            if "@yna.co.kr" in p or "저작권자(c) 연합뉴스" in p or "제보는 카카오톡" in p:
                break
            if p.startswith("__이미지 확대__") or p.startswith("!["):
                skip_img_meta = 2
                continue
            if skip_img_meta > 0 and (
                (p.startswith("**") and p.endswith("**"))
                or p in (r"\[연합뉴스 자료사진\]", "[연합뉴스 자료사진]")
            ):
                skip_img_meta -= 1
                continue
            skip_img_meta = 0
            yna_body.append(p)

        yna_deck = [re.sub(r"'([^'\n]+)'", r"‘\1’", ln) for ln in yna_deck]
        yna_body = [
            re.sub(
                r"'([^'\n]+)'",
                r"‘\1’",
                bp.replace("), 사법부 및 사법개혁 논의',", "), ‘사법부 및 사법개혁 논의’,"),
            )
            for bp in yna_body
        ]

        yna_photos = [
            ph for ph in (gemini_dir / "yna_gallup_01.jpg", gemini_dir / "yna_gallup_02.jpg")
            if ph.exists()
        ]
        yna_blocks: list[dict] = []
        if yna_deck:
            yna_blocks.append({"kind": "pullquote", "text": "  \n".join(yna_deck)})
        if len(yna_photos) == 2 and len(yna_body) >= 13:
            yna_blocks.append({
                "kind": "sidegroup",
                "paras": yna_body[0:3],
                "img": yna_photos[0],
                "max_w": 54.0,
            })
            for bp in yna_body[3:9]:
                yna_blocks.append({"kind": "para", "text": bp})
            yna_blocks.append({
                "kind": "sidegroup",
                "paras": yna_body[9:13],
                "img": yna_photos[1],
                "max_w": 54.0,
                "align": "left",
            })
            for bp in yna_body[13:]:
                yna_blocks.append({"kind": "para", "text": bp})
        else:
            for bp_idx, bp in enumerate(yna_body):
                if bp_idx == 0 and yna_photos:
                    yna_blocks.append({"kind": "sidepara", "text": bp, "img": yna_photos[0], "max_w": 54.0})
                else:
                    yna_blocks.append({"kind": "para", "text": bp})

        created0 = datetime(2026, 12, 26, 14, 50, 0, tzinfo=KST)
        yna_meta = f"연합뉴스 · {yna_reporter} 기자 · 2026.11.06" if yna_reporter else "연합뉴스 · 2026.11.06"
        out.append({
            "rough_order": 994,
            "text": "\n\n".join([yna_title] + yna_deck + yna_body),
            "created": created0,
            "created_us": int(created0.timestamp() * 1e6),
            "edited": created0,
            "keep_name": yna_md.name,
            "image": None,
            "annotations": [],
            "preparsed": {
                "title": yna_title,
                "deck": None,
                "meta": yna_meta,
                "kicker": None,
                "frame": "cited",
                "badge": "인용 기사 · 연합뉴스",
                "side_lead_count": 0,
                "blocks": yna_blocks,
                "bmark_label": shorten_label(yna_title),
                "char_len": sum(len(bp) for bp in yna_body) + len(yna_title),
                "fresh_page": True,
                "created": created0,
                "date_str": format_date(created0),
                "short_date": format_short_date(created0),
                "image": None,
                "inline_image_section": None,
                "annotations": [],
            },
        })

    def polish_gemini_prose(text: str) -> str:
        pre = re.sub(r"`'([^']+)'`", r"‘\1’", text)
        cleaned = clean_gpt_prose(pre)
        cleaned = cleaned.replace("...", "…")
        cleaned = re.sub(r"'([^'\n]+)'", r"‘\1’", cleaned)
        cleaned = re.sub(r'"([^"\n]+)"', r"“\1”", cleaned)
        return cleaned

    qa_md = gemini_dir / "01_문답.md"
    qa_img = gemini_dir / "01.png"
    if qa_md.exists():
        raw = normalize_source_text(qa_md.read_text(encoding="utf-8")).strip()
        segments = [seg.strip() for seg in re.split(r"\n---\n", raw) if seg.strip()]
        blocks: list[dict] = [{"kind": "raw", "latex": "\\geminitight"}]
        used_photo = False

        for seg_idx, seg in enumerate(segments):
            s_paras = [sp.strip() for sp in re.split(r"\n\s*\n", seg) if sp.strip()]
            if seg_idx % 2 == 0:
                q_lines = [" ".join(ln.strip() for ln in sp.splitlines() if ln.strip()) for sp in s_paras]
                blocks.append({"kind": "gptq", "lines": q_lines, "sep": seg_idx > 0})
            else:
                for sp in s_paras:
                    raw_lines = [ln.strip() for ln in sp.splitlines() if ln.strip()]
                    if not raw_lines:
                        continue
                    if all(ln.startswith(">") for ln in raw_lines):
                        q_paras = [
                            polish_gemini_prose(ln.lstrip(">").strip())
                            for ln in raw_lines
                            if ln.lstrip(">").strip()
                        ]
                        if q_paras:
                            blocks.append({"kind": "gptquote", "paras": q_paras})
                        continue
                    if (
                        len(raw_lines) == 1
                        and raw_lines[0].startswith("**")
                        and raw_lines[0].endswith("**")
                        and len(raw_lines[0]) < 95
                    ):
                        blocks.append({"kind": "h4", "text": polish_gemini_prose(raw_lines[0][2:-2].strip())})
                        continue
                    p_txt = polish_gemini_prose(" ".join(raw_lines))
                    if not used_photo and qa_img.exists():
                        blocks.append({"kind": "sidepara", "text": p_txt, "img": qa_img, "max_w": 54.0})
                        used_photo = True
                    else:
                        blocks.append({"kind": "para", "text": p_txt})

        created1 = datetime(2026, 12, 26, 14, 54, 0, tzinfo=KST)
        first_q = segments[0].splitlines()[0].strip() if segments else "김어준 분석 대화"
        out.append({
            "rough_order": 995,
            "text": raw,
            "created": created1,
            "created_us": int(created1.timestamp() * 1e6),
            "edited": created1,
            "keep_name": qa_md.name,
            "image": None,
            "annotations": [],
            "preparsed": {
                "title": None,
                "deck": None,
                "meta": None,
                "kicker": None,
                "frame": "gpt",
                "badge": "DIALOGUE WITH GEMINI",
                "side_lead_count": 0,
                "blocks": blocks,
                "bmark_label": shorten_label(first_q),
                "char_len": len(raw),
                "fresh_page": True,
                "created": created1,
                "date_str": format_date(created1),
                "short_date": format_short_date(created1),
                "image": None,
                "inline_image_section": None,
                "annotations": [],
            },
        })

    ed_candidates = sorted(gemini_dir.glob("02_*.md"))
    ed_img = gemini_dir / "02.png"
    if ed_candidates:
        ed_md = ed_candidates[0]
        ed_raw = normalize_source_text(ed_md.read_text(encoding="utf-8")).strip()
        created2 = datetime(2026, 12, 26, 14, 59, 0, tzinfo=KST)
        entry2 = {
            "rough_order": 996,
            "text": ed_raw,
            "created": created2,
            "created_us": int(created2.timestamp() * 1e6),
            "edited": created2,
            "keep_name": ed_md.name,
            "image": ed_img if ed_img.exists() else None,
            "annotations": [],
        }
        parsed2 = parse_entry(entry2)
        parsed2["fresh_page"] = True
        entry2["preparsed"] = parsed2
        out.append(entry2)

    qa2_md = gemini_dir / "03_문답2.md"
    qa2_img = gemini_dir / "03.png"
    qa4_md = gemini_dir / "04.md"
    qa4_img = gemini_dir / "04.png"
    qa5_md = gemini_dir / "05.md"
    if qa2_md.exists():
        raw3 = normalize_source_text(qa2_md.read_text(encoding="utf-8")).strip()
        segments3 = [seg.strip() for seg in re.split(r"\n-{3,}\n", raw3) if seg.strip()]

        # Split at "무당이군. 김어준은 무당이다..." — before: slate-blue (gpt), from here on: crimson (red) + 03.png + 04.md/04.png + 05.md
        split_seg = next(
            (i for i in range(0, len(segments3), 2) if segments3[i].lstrip().startswith("무당이군")),
            len(segments3),
        )
        red_segs = list(segments3[split_seg:])
        for extra_md in (qa4_md, qa5_md):
            if extra_md.exists():
                extra_raw = normalize_source_text(extra_md.read_text(encoding="utf-8")).strip()
                red_segs.extend(seg.strip() for seg in re.split(r"\n-{3,}\n", extra_raw) if seg.strip())

        part_specs = [
            (997, segments3[:split_seg], "gpt", None, datetime(2026, 12, 26, 15, 20, 0, tzinfo=KST)),
            (998, red_segs, "red", qa2_img, datetime(2026, 12, 26, 16, 16, 0, tzinfo=KST)),
        ]

        for r_order, part_segs, p_frame, p_img, p_dt in part_specs:
            if not part_segs:
                continue
            p_blocks: list[dict] = [{"kind": "raw", "latex": "\\redtight"}] if p_frame == "red" else []
            used_p_img = False
            used_maga_img = False
            prev_prompt = ""
            for seg_idx, seg in enumerate(part_segs):
                s_paras = [sp.strip() for sp in re.split(r"\n\s*\n", seg) if sp.strip()]
                if seg_idx % 2 == 0:
                    prev_prompt = seg
                    q_lines: list[str] = []
                    for sp_i, sp in enumerate(s_paras):
                        sp_lns = [ln.strip().replace(" -> ", " → ") for ln in sp.splitlines() if ln.strip()]
                        if not sp_lns:
                            continue
                        if sp_i < len(s_paras) - 1:
                            sp_lns[-1] += "`\\vspace{2.2pt}`{=latex}"
                        q_lines.extend(sp_lns)
                    p_blocks.append({"kind": "gptq", "lines": q_lines, "sep": seg_idx > 0})
                else:
                    list_buf: list[str] = []

                    def flush_list_buf() -> None:
                        if list_buf:
                            p_blocks.append({"kind": "list", "text": "\n".join(list_buf)})
                            list_buf.clear()

                    is_maga_turn = "MAGA" in prev_prompt
                    for sp in s_paras:
                        raw_lines = [ln.strip() for ln in sp.splitlines() if ln.strip()]
                        if not raw_lines:
                            continue
                        if all(ln.startswith("* ") for ln in raw_lines):
                            for ln in raw_lines:
                                rest = ln[2:].strip()
                                colon_m = re.match(r"^\*\*([^*]+:)\*\*\s*(.*)$", rest)
                                if colon_m:
                                    head_clean = polish_gemini_prose(colon_m.group(1))
                                    body_clean = polish_gemini_prose(colon_m.group(2))
                                    list_buf.append(f"* **{head_clean}** {body_clean}")
                                else:
                                    list_buf.append(f"* {polish_gemini_prose(rest)}")
                            continue
                        flush_list_buf()
                        if all(ln.startswith(">") for ln in raw_lines):
                            q_paras = [
                                polish_gemini_prose(ln.lstrip(">").strip())
                                for ln in raw_lines
                                if ln.lstrip(">").strip()
                            ]
                            if q_paras:
                                p_blocks.append({"kind": "gptquote", "paras": q_paras})
                            continue
                        if (
                            len(raw_lines) == 1
                            and raw_lines[0].startswith("**")
                            and raw_lines[0].endswith("**")
                            and len(raw_lines[0]) < 110
                        ):
                            p_blocks.append({"kind": "h4", "text": polish_gemini_prose(raw_lines[0][2:-2].strip())})
                            continue
                        p_txt = polish_gemini_prose(" ".join(raw_lines))
                        if not used_p_img and p_img is not None and p_img.exists():
                            p_blocks.append({"kind": "sidepara", "text": p_txt, "img": p_img, "max_w": 46.0})
                            used_p_img = True
                        elif is_maga_turn and not used_maga_img and qa4_img.exists():
                            p_blocks.append({"kind": "sidepara", "text": p_txt, "img": qa4_img, "max_w": 52.0})
                            used_maga_img = True
                        else:
                            p_blocks.append({"kind": "para", "text": p_txt})
                    flush_list_buf()

            part_raw = "\n\n---\n\n".join(part_segs)
            first_q_line = part_segs[0].splitlines()[0].strip()
            out.append({
                "rough_order": r_order,
                "text": part_raw,
                "created": p_dt,
                "created_us": int(p_dt.timestamp() * 1e6),
                "edited": p_dt,
                "keep_name": f"{qa2_md.stem}_{p_frame}.md",
                "image": None,
                "annotations": [],
                "preparsed": {
                    "title": None,
                    "deck": None,
                    "meta": None,
                    "kicker": None,
                    "frame": p_frame,
                    "badge": "DIALOGUE WITH GEMINI",
                    "side_lead_count": 0,
                    "blocks": p_blocks,
                    "bmark_label": shorten_label(first_q_line),
                    "char_len": len(part_raw),
                    "fresh_page": True,
                    "created": p_dt,
                    "date_str": format_date(p_dt),
                    "short_date": format_short_date(p_dt),
                    "image": None,
                    "inline_image_section": None,
                    "annotations": [],
                },
            })

    ending_md = gemini_dir / "ending_satire.md"
    ending_img = gemini_dir / "이재명조희대.png"
    poll_img = gemini_dir / "여론조사.png"
    if ending_md.exists():
        ending_raw = normalize_source_text(ending_md.read_text(encoding="utf-8")).strip()
        created_end = datetime(2026, 12, 26, 19, 37, 0, tzinfo=KST)
        entry_end = {
            "rough_order": 999,
            "text": ending_raw,
            "created": created_end,
            "created_us": int(created_end.timestamp() * 1e6),
            "edited": created_end,
            "keep_name": ending_md.name,
            "image": ending_img if ending_img.exists() else None,
            "annotations": [],
        }
        parsed_end = parse_entry(entry_end)
        if poll_img.exists() and len(parsed_end["blocks"]) >= 3:
            p3_txt = parsed_end["blocks"][2]["text"]
            parsed_end["blocks"][2] = {
                "kind": "wrappara",
                "text": p3_txt,
                "img": poll_img,
                "width_mm": 62.0,
                "align": "left",
                "crisp": True,
                "border": False,
                "finish": False,
            }
        parsed_end["fresh_page"] = True
        entry_end["preparsed"] = parsed_end
        out.append(entry_end)

    return out


def build_report(workdir: Path | None, output_pdf: Path, light: bool = False) -> None:
    root = Path(__file__).resolve().parent
    rough_md = root / "rough/index.md"
    keep_dir = root / "Keep"
    pretendard_dir = root.parent / "14-bmw/assets/fonts/Pretendard"

    for exe in ("pandoc", "xelatex", "latexmk"):
        if not shutil.which(exe):
            raise SystemExit(f"Required executable not found: {exe}")

    raw_entries = load_rough_entries(rough_md, keep_dir)
    if light:
        raw_entries = [
            e for e in raw_entries
            if not e["text"].startswith("민주당 강경파의 필승")
            and e.get("keep_name") not in ("깨달음.md", "생물.md")
        ]
        raw_entries.extend(load_gemini_light_entries(root / "gemini-talk"))
    parsed_entries = [parse_entry(e) for e in raw_entries]
    if light:
        for p in parsed_entries:
            if p.get("badge") == "DIALOGUE WITH CHATGPT":
                p["badge"] = "DIALOGUE WITH GEMINI"
            elif p.get("badge") == "CHATGPT":
                p["badge"] = "GEMINI"
            if "(ChatGPT 대화)" in p.get("bmark_label", ""):
                p["bmark_label"] = p["bmark_label"].replace("(ChatGPT 대화)", "(Gemini 대화)")

    with tempfile.TemporaryDirectory(prefix="politics-report-") as tmp:
        wdir = workdir.resolve() if workdir else Path(tmp)
        wdir.mkdir(parents=True, exist_ok=True)

        body_lines: list[str] = []
        image_cache: dict[Path, tuple[Path, tuple[float, float]]] = {}

        for idx, parsed in enumerate(parsed_entries, start=1):
            entry_id = f"entry-{idx:02d}"
            is_feature = parsed["char_len"] >= 1650 or parsed.get("fresh_page", False)
            # Keep a lone short epigraph paired with the feature essay immediately following it
            # so no single short note gets stranded alone on a page.
            prev_is_lone_short = (
                (parsed["title"] == "Squandering the Silicon Advantage")
                or (parsed["title"] == "1980 came to me")
                or (parsed["title"] == "America must wake up to the dangers of AI")
                or (parsed["title"] and parsed["title"].startswith("밀실의 정합성"))
            )
            starts_dec_sequence = (
                idx > 1
                and parsed["blocks"]
                and parsed["blocks"][0].get("text", "").startswith("Why should the United States rely")
            )
            if idx == 1:
                break_mode = 2
            elif (is_feature and not prev_is_lone_short) or starts_dec_sequence:
                break_mode = 1
            else:
                break_mode = 0

            body_lines += render_entry_markdown(
                parsed,
                entry_id=entry_id,
                break_mode=break_mode,
                workdir=wdir,
                image_cache=image_cache,
            )

        md_path = wdir / "report.md"
        tex_path = wdir / "report.tex"
        md_path.write_text("\n".join(body_lines), encoding="utf-8")

        doc_title = "23 September – 26 December 2026" if light else TITLE
        subprocess.run(
            [
                "pandoc",
                str(md_path),
                "--from=markdown+autolink_bare_uris-raw_html",
                "--to=latex",
                "--standalone",
                f"--template={root / 'templates/report-template.tex'}",
                f"--lua-filter={root / 'templates/report-layout.lua'}",
                f"--variable=title:{doc_title}",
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

    page_info = subprocess.check_output(["pdfinfo", str(output_pdf)], text=True)
    pages_match = re.search(r"^Pages:\s+(\d+)", page_info, re.MULTILINE)
    pages = pages_match.group(1) if pages_match else "?"
    print(f"Created {output_pdf} ({pages} pages, {len(parsed_entries)} chronological entries)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workdir", type=Path, help="keep intermediate Markdown, LaTeX and images here")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "politics.pdf",
        help="output PDF path (default: politics/politics.pdf)",
    )
    parser.add_argument(
        "--light",
        action="store_true",
        help="exclude the closing meta-dialogues (pages 44+) and end after the Dong-A Ilbo pair (page 43)",
    )
    args = parser.parse_args()
    build_report(args.workdir, args.output.resolve(), light=args.light)


if __name__ == "__main__":
    main()
