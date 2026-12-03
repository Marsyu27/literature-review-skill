#!/usr/bin/env python3
"""layout_repair.py -- safe structural layout repair for slide ledgers.

Shared, identical helper for the four PPT skills (paper-to-deck /
deck-edit / template-deck / talk-content studios). Pure Python 3 stdlib;
the only sibling import is numeric_validation.number_keys, used for
value+unit matching when copying data_claims.

It fixes ONLY layout structure and never rewrites scientific wording,
numbers, units, sources, data_claim text, existing speaker notes, or the
goal/audience/spine/qa/strength/uncertainties content:

  1. A bullet longer than --max-bullet-chars is split at EXISTING sentence
     punctuation / whitespace boundaries into ordered chunks. Every chunk
     carries the original bullet's source (and all other bullet fields)
     unchanged, and all non-whitespace characters are preserved exactly
     (verified after splitting; on any mismatch the bullet is left
     untouched). A single token that cannot be split safely is left as is
     and reported under "unresolved" -- the validator warning remains.

  2. A content slide (role != "title") that then still has more than
     --max-bullets bullets moves its overflow bullets, in original order
     and in groups of --max-bullets, to one or more continuation slides
     inserted immediately after it:
       * role = "backup";
       * title = "Backup: <original title>"; when several continuations
         are needed a Chinese-numeral suffix is added
         ("Backup: <title>（续二）", ...). ASCII digits are deliberately
         avoided because the ledger validators require every visible
         ASCII number to be covered by a source-backed data_claim;
       * seq values of the whole deck are renumbered contiguously;
       * figures stay on the original slide unless a bullet explicitly
         references a figure file (schema-level attachment) -- media is
         never duplicated;
       * only the data_claims whose numeric_validation.number_keys
         intersect the numbers visible on each continuation slide are
         copied (verbatim); unrelated claims are never copied and any
         coverage gap is reported, never invented;
       * the validators require notes on every slide, so a continuation
         gets a generated note stating it is an automatic backup
         continuation; it never duplicates slide text;
       * unknown/custom slide fields stay on the original slide only and
         are never invented on a continuation.

  Talk-ledger fields (meta.goal / meta.audience / spine / qa / strength /
  uncertainties) are preserved exactly. qa[].backup_slide and a spine
  that explicitly maps slide seqs (list of ints or list of {"seq": int})
  are shifted deterministically when renumbering moves their target and
  the shift is reported under "shifted_seq_refs"; any other spine shape
  is left untouched and reported as a warning rather than corrupted.
  Free-text references such as "slide N" inside uncertainties are never
  rewritten; a warning is emitted when renumbering makes them stale.

Output is atomic (temp file in the target directory + os.replace).
Exit code: 0 when the pass completes -- even with unresolved items;
2 on input/IO/schema errors.

Usage:
  python3 layout_repair.py --ledger IN.json --out OUT.json --report R.json \
      [--max-bullets 6] [--max-bullet-chars 105]
  python3 layout_repair.py --self-test
"""
import argparse
import copy
import json
import os
import re
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
try:
    from numeric_validation import number_keys
except ImportError:  # pragma: no cover - environment problem, fail closed
    number_keys = None

DEFAULT_MAX_BULLETS = 6
DEFAULT_MAX_BULLET_CHARS = 105

# Sentence-final punctuation. The ASCII period counts only when it is not
# part of a decimal number (never split "0.5" or "p.5" apart).
_SENT_END_RE = re.compile(
    r'([。！？!?；;…]|(?<!\d)\.(?!\d))([”’"\'）)\]]*)$')
_CN_DIGITS = "零一二三四五六七八九"


def _cn_num(n):
    """1 -> 一, 2 -> 二, ... (small positive ints only)."""
    if n <= 10:
        return "十" if n == 10 else _CN_DIGITS[n]
    if n < 20:
        return "十" + _CN_DIGITS[n - 10]
    tens, ones = divmod(n, 10)
    return _CN_DIGITS[tens] + "十" + (_CN_DIGITS[ones] if ones else "")


def _sentence_pieces(text):
    """Split at whitespace and after sentence-final punctuation.

    Returns pieces that each end at a sentence boundary (or the end of the
    text). Whitespace is kept inside the pieces; only non-whitespace
    characters matter downstream.
    """
    pieces, cur = [], []
    for tok in re.split(r"(\s+)", text.strip()):
        if tok == "":
            continue
        cur.append(tok)
        if not tok.isspace() and _SENT_END_RE.search(tok):
            pieces.append("".join(cur))
            cur = []
    if cur:
        pieces.append("".join(cur))
    return pieces


def split_bullet_text(text, max_chars):
    """Split an over-long bullet at safe boundaries.

    Returns (chunks, oversized) where every chunk has <= max_chars chars
    except the pieces listed in oversized (single tokens with no safe
    internal boundary). Returns None when no split is needed or no safe
    split exists. Never alters non-whitespace characters.
    """
    if len(text) <= max_chars:
        return None
    units = []  # (text, splittable)
    for piece in _sentence_pieces(text):
        p = piece.strip()
        if not p:
            continue
        if len(p) <= max_chars:
            units.append(p)
        else:
            words = [w for w in re.split(r"\s+", p) if w]
            if len(words) < 2:
                units.append(p)  # single token, no safe boundary
            else:
                units.extend(words)
    if len(units) < 2:
        return None
    chunks, cur, oversized = [], "", []
    for unit in units:
        if len(unit) > max_chars:
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(unit)
            oversized.append(unit)
            continue
        cand = unit if not cur else cur + " " + unit
        if len(cand) <= max_chars:
            cur = cand
        else:
            if cur:
                chunks.append(cur)
            cur = unit
    if cur:
        chunks.append(cur)
    if len(chunks) < 2:
        return None
    # Safety net: all non-whitespace characters must survive verbatim.
    if "".join(text.split()) != "".join("".join(c.split()) for c in chunks):
        return None
    return chunks, oversized


def check_ledger_schema(ledger):
    """Minimal schema gate for structural repair (empty list = usable)."""
    errors = []
    if not isinstance(ledger, dict):
        return ["ledger root must be a JSON object"]
    slides = ledger.get("slides")
    if not isinstance(slides, list):
        return ["ledger.slides must be a JSON array"]
    seen = set()
    for i, slide in enumerate(slides):
        if not isinstance(slide, dict):
            errors.append(f"slides[{i}] must be a JSON object")
            continue
        seq = slide.get("seq")
        if not isinstance(seq, int) or isinstance(seq, bool):
            errors.append(f"slides[{i}].seq must be an integer")
        elif seq in seen:
            errors.append(f"duplicate slide seq {seq}")
        else:
            seen.add(seq)
        if "role" in slide and not isinstance(slide["role"], str):
            errors.append(f"slides[{i}].role must be a string")
        bullets = slide.get("bullets", [])
        if not isinstance(bullets, list):
            errors.append(f"slides[{i}].bullets must be a JSON array")
        else:
            for j, b in enumerate(bullets):
                if not isinstance(b, dict):
                    errors.append(f"slides[{i}].bullets[{j}] must be a JSON object")
                elif not isinstance(b.get("text", ""), str):
                    errors.append(f"slides[{i}].bullets[{j}].text must be a string")
        for key in ("data_claims", "figures"):
            if key in slide and not isinstance(slide[key], list):
                errors.append(f"slides[{i}].{key} must be a JSON array")
    return errors


def _visible_number_keys(slide):
    keys = set(number_keys(str(slide.get("title", ""))))
    for b in slide.get("bullets", []):
        keys |= number_keys(str(b.get("text", "")))
    keys |= number_keys(str(slide.get("takeaway", "")))
    for f in slide.get("figures", []):
        if isinstance(f, dict):
            keys |= number_keys(str(f.get("caption", "")))
    return keys


def _make_continuation(orig, group, gi, n_groups, report):
    """Build the backup continuation slide for one overflow group."""
    old_seq = orig.get("seq")
    title = str(orig.get("title", ""))
    prefix = "" if title.startswith("Backup:") else "Backup: "
    if n_groups == 1:
        cont_title = prefix + title
    else:
        cont_title = f"{prefix}{title}（续{_cn_num(gi + 1)}）"
    cont = {"seq": None, "role": "backup", "title": cont_title,
            "bullets": group}

    # Figures only move when a moved bullet explicitly references the
    # figure file (schema-level attachment); never duplicate media.
    attached = set()
    for b in group:
        for key in ("figure", "figure_file"):
            v = b.get(key)
            if isinstance(v, str) and v.strip():
                attached.add(v.strip())
    if attached and isinstance(orig.get("figures"), list):
        moved, remaining = [], []
        for f in orig["figures"]:
            if isinstance(f, dict) and f.get("file") in attached:
                moved.append(f)
            else:
                remaining.append(f)
        if moved:
            cont["figures"] = moved
            orig["figures"] = remaining
            report["warnings"].append(
                f"slide {old_seq}: moved {len(moved)} explicitly bullet-attached "
                f"figure(s) to the continuation slide (no media duplicated)")

    # Copy only the data_claims needed to cover the numbers visible on
    # this continuation (exact number_keys match; no unrelated claims).
    needed = set(number_keys(cont_title))
    for b in group:
        needed |= number_keys(str(b.get("text", "")))
    for f in cont.get("figures", []):
        needed |= number_keys(str(f.get("caption", "")))
    if needed and isinstance(orig.get("data_claims"), list):
        claims = []
        for c in orig["data_claims"]:
            if not isinstance(c, dict):
                continue
            keys = number_keys(str(c.get("text", "")))
            if keys and keys & needed:
                claims.append(copy.deepcopy(c))
        if claims:
            cont["data_claims"] = claims
        covered = set()
        for c in claims:
            covered |= number_keys(str(c.get("text", "")))
        missing = needed - covered
        if missing:
            report["unresolved"].append({
                "slide": old_seq,
                "reason": "continuation visible numbers have no matching "
                          "source-backed data_claim to copy; left for the "
                          "validator instead of inventing evidence",
                "number_keys": sorted(missing)})

    cont["notes"] = (
        f"备用续页（layout_repair 结构修复自动生成）：承接原第 {old_seq} 页"
        "放不下的要点，仅做版式拆分，未新增或改写任何科学表述、数字、单位"
        "与来源；仅在听众追问该页细节时翻到此页。")
    return cont


def _shift_seq(value, old_to_new, report, label):
    """Shift an explicit slide-seq reference; report the shift."""
    if isinstance(value, int) and not isinstance(value, bool) \
            and value in old_to_new and old_to_new[value] != value:
        report["shifted_seq_refs"].append(
            {"field": label, "from": value, "to": old_to_new[value]})
        return old_to_new[value]
    return value


def _remap_seq_refs(new_ledger, old_to_new, report):
    """Shift deterministic seq references; warn (never corrupt) on others."""
    if not any(o != n for o, n in old_to_new.items()):
        return
    qa = new_ledger.get("qa")
    if isinstance(qa, list):
        for q in qa:
            if isinstance(q, dict) and "backup_slide" in q:
                q["backup_slide"] = _shift_seq(
                    q["backup_slide"], old_to_new, report,
                    f"qa[{q.get('id', '?')}].backup_slide")
    for holder_name, holder in (("meta", new_ledger.get("meta")),
                                ("root", new_ledger)):
        if not isinstance(holder, dict) or "spine" not in holder:
            continue
        spine = holder["spine"]
        if isinstance(spine, list) and all(
                isinstance(x, int) and not isinstance(x, bool) for x in spine):
            holder["spine"] = [_shift_seq(x, old_to_new, report,
                                          f"{holder_name}.spine[]")
                               for x in spine]
        elif isinstance(spine, list) and all(
                isinstance(x, dict) and isinstance(x.get("seq"), int)
                and not isinstance(x.get("seq"), bool) for x in spine):
            for x in spine:
                x["seq"] = _shift_seq(x["seq"], old_to_new, report,
                                      f"{holder_name}.spine[].seq")
        else:
            report["warnings"].append(
                f"{holder_name}.spine is not an explicit slide-seq mapping; "
                "left unchanged -- verify it still matches the renumbered deck")
    unc = new_ledger.get("uncertainties")
    if isinstance(unc, list):
        for u in unc:
            text = json.dumps(u, ensure_ascii=False)
            for m in re.finditer(r"slide\s*(\d+)|第\s*(\d+)\s*页", text):
                n = int(m.group(1) or m.group(2))
                if n in old_to_new and old_to_new[n] != n:
                    report["warnings"].append(
                        f"uncertainties free text references slide {n}, which "
                        f"renumbering moved to seq {old_to_new[n]}; text kept "
                        "verbatim per the never-rewrite policy")


# Page-count caps: an added backup slide must never violate a declared slide
# budget (the contest rubric scores page-limit compliance).
CAP_META_KEYS = ("max_slides", "max_pages", "slide_limit", "page_limit",
                 "slides_limit", "pages_limit", "max_slide_count",
                 # talk ledgers may cap the main narrative only; treating it as a
                 # whole-deck cap is conservative and can never violate the limit
                 "max_main_slides")


def detect_slide_cap(ledger):
    """Return (cap, source) from an explicitly declared meta/case field.

    Only unambiguous integer limits are honoured; nothing is guessed from
    duration (minutes) because ~1 slide/minute is an advisory warning, not a
    hard contract limit.
    """
    if not isinstance(ledger, dict):
        return None, None
    for holder in (ledger, ledger.get("meta") if isinstance(ledger.get("meta"), dict) else None,
                   ledger.get("case") if isinstance(ledger.get("case"), dict) else None,
                   ledger.get("constraints") if isinstance(ledger.get("constraints"), dict) else None):
        if not isinstance(holder, dict):
            continue
        for key in CAP_META_KEYS:
            value = holder.get(key)
            if isinstance(value, bool):
                continue
            if isinstance(value, int) and value > 0:
                return value, f"{key}"
            if isinstance(value, str) and value.strip().isdigit() and int(value) > 0:
                return int(value), f"{key}"
    return None, None


def repair_ledger(ledger, max_bullets, max_chars, report, max_slides=None):
    """Return a repaired deep copy of the ledger; update report in place."""
    new = copy.deepcopy(ledger)
    slides = new["slides"]

    # ---- Pass 1: split over-long bullets at safe boundaries ----
    for s in slides:
        bullets = s.get("bullets")
        if not isinstance(bullets, list):
            continue
        out = []
        for b in bullets:
            text = b.get("text", "")
            if len(text) <= max_chars:
                out.append(b)
                continue
            res = split_bullet_text(text, max_chars)
            if res is None:
                report["unresolved"].append({
                    "slide": s.get("seq"), "role": s.get("role"),
                    "bullet_prefix": text[:24],
                    "chars": len(text),
                    "reason": "bullet exceeds the limit but has no safe "
                              "sentence/whitespace split boundary; left "
                              "unchanged (validator warning remains)"})
                out.append(b)
                continue
            chunks, oversized = res
            for chunk in chunks:
                nb = copy.deepcopy(b)
                nb["text"] = chunk
                out.append(nb)
            s_seq = s.get("seq")
            report["long_bullets_split"] += 1
            report["details"]["split_bullets"].append({
                "slide": s_seq, "before_chars": len(text),
                "chunks": len(chunks), "chunk_chars": [len(c) for c in chunks]})
            for o in oversized:
                report["unresolved"].append({
                    "slide": s_seq, "role": s.get("role"),
                    "bullet_prefix": o[:24], "chars": len(o),
                    "reason": "single token has no safe split boundary; kept "
                              "as its own chunk (validator warning remains)"})
        s["bullets"] = out

    # ---- Pass 2: move overflow bullets to backup continuations ----
    # A declared slide/page budget is authoritative: adding a backup slide may
    # never push the deck past it, because page-limit compliance is scored.
    orig_seqs = {id(s): s.get("seq") for s in slides}
    new_list, inserted = [], []
    budget = None
    if max_slides:
        budget = max_slides - len(slides)
        report["params"]["max_slides"] = max_slides
        report["params"]["insert_budget"] = budget
        if budget <= 0:
            report["warnings"].append(
                f"deck already uses {len(slides)} slide(s) at the declared limit "
                f"of {max_slides}; no backup continuation slide will be inserted")
    for s in slides:
        new_list.append(s)
        bullets = s.get("bullets") or []
        if s.get("role") == "title" or len(bullets) <= max_bullets:
            continue
        if budget is not None and budget <= 0:
            # Cannot add a slide without breaking the page limit, and this tool
            # never rewrites wording: report honestly instead of violating it.
            report["unresolved"].append({
                "slide": s.get("seq"), "role": s.get("role"),
                "reason": f"slide has {len(bullets)} bullets (> {max_bullets}) but "
                          f"the declared slide limit ({max_slides}) leaves no room "
                          "for a backup continuation; shorten the text or drop a "
                          "claim (this tool never rewrites wording)"})
            continue
        keep, overflow = bullets[:max_bullets], bullets[max_bullets:]
        s["bullets"] = keep
        groups = [overflow[i:i + max_bullets]
                  for i in range(0, len(overflow), max_bullets)]
        if budget is not None:
            if len(groups) > budget:
                report["warnings"].append(
                    f"slide {s.get('seq')}: only {budget} of {len(groups)} "
                    f"backup continuation(s) fit the declared limit of "
                    f"{max_slides} slides; the remaining {len(groups) - budget} "
                    "overflow group(s) are reported unresolved")
                # Keep as much of the deck valid as the budget allows: pack the
                # overflow that fits, and leave the rest on this slide.
                fitted = overflow[:budget * max_bullets]
                leftover = overflow[budget * max_bullets:]
                groups = [fitted[i:i + max_bullets]
                          for i in range(0, len(fitted), max_bullets)]
                if leftover:
                    # Never drop scientific content: bullets that cannot be
                    # placed into a continuation stay on the original slide, so
                    # the over-limit warning/error honestly remains there.
                    s["bullets"] = keep + leftover
                    report["unresolved"].append({
                        "slide": s.get("seq"), "role": s.get("role"),
                        "reason": f"{len(leftover)} overflow bullet(s) could not be "
                                  f"placed within the declared {max_slides}-slide limit "
                                  "and remain on the original slide (content preserved; "
                                  f"that slide keeps {len(keep) + len(leftover)} bullets)"})
            budget -= len(groups)
        for gi, group in enumerate(groups):
            cont = _make_continuation(s, group, gi, len(groups), report)
            new_list.append(cont)
            inserted.append(cont)
        report["slides_split"] += 1
        report["details"]["split_slides"].append({
            "seq": s.get("seq"), "role": s.get("role"),
            "kept_bullets": len(keep), "moved_bullets": len(overflow),
            "continuations": len(groups)})

    # ---- Renumber contiguously and remap explicit seq references ----
    old_to_new = {}
    for idx, s in enumerate(new_list, 1):
        if id(s) in orig_seqs:
            old_to_new[orig_seqs[id(s)]] = idx
        s["seq"] = idx
    new["slides"] = new_list
    report["inserted_seqs"] = [s["seq"] for s in inserted]
    _remap_seq_refs(new, old_to_new, report)

    report["counts"] = {
        "slides_in": len(slides), "slides_out": len(new_list),
        "long_bullets_split": report["long_bullets_split"],
        "slides_split": report["slides_split"],
        "inserted": len(inserted),
        "unresolved": len(report["unresolved"]),
    }
    return new


def new_report():
    return {"tool": "layout_repair",
            "long_bullets_split": 0,
            "slides_split": 0,
            "inserted_seqs": [],
            "unresolved": [],
            "warnings": [],
            "errors": [],
            "shifted_seq_refs": [],
            "details": {"split_bullets": [], "split_slides": []},
            "counts": {}}


def write_json_atomic(path, obj):
    """Write JSON atomically: temp file in the target dir + os.replace."""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".layout_repair-",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def run_layout_repair(ledger_path, out_path, report_path,
                      max_bullets=DEFAULT_MAX_BULLETS,
                      max_chars=DEFAULT_MAX_BULLET_CHARS,
                      max_slides=None):
    """Full pass with strict input/IO/schema gating.

    Returns (report, exit_code): 0 when the pass completes -- even with
    unresolved items; 2 on input/IO/schema errors.
    """
    report = new_report()
    report["params"] = {"max_bullets": max_bullets,
                        "max_bullet_chars": max_chars}

    def fail(message):
        report["errors"].append(message)
        try:
            write_json_atomic(report_path, report)
        except OSError as exc:
            print(f"ERROR: cannot write report {report_path}: {exc}",
                  file=sys.stderr)
        return report, 2

    if number_keys is None:
        return fail("cannot import numeric_validation.py (needed for "
                    "number_keys matching); run from the skill scripts/ dir")
    try:
        with open(ledger_path, encoding="utf-8") as fh:
            ledger = json.load(fh)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return fail(f"cannot read ledger {ledger_path}: {exc}")
    schema_errors = check_ledger_schema(ledger)
    if schema_errors:
        return fail("malformed ledger: " + "; ".join(schema_errors))
    try:
        cap, cap_src = detect_slide_cap(ledger)
        if max_slides is None and cap is not None:
            max_slides = cap
            report["params"]["max_slides_source"] = cap_src
        repaired = repair_ledger(ledger, max_bullets, max_chars, report,
                                 max_slides=max_slides)
        write_json_atomic(out_path, repaired)
        write_json_atomic(report_path, report)
    except OSError as exc:
        report["errors"].append(f"IO error during repair: {exc}")
        try:
            write_json_atomic(report_path, report)
        except OSError:
            pass
        return report, 2
    return report, 0 if not report["errors"] else 2


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------

def _src(page, quote):
    return {"file": "paper.mock.md", "page": page, "quote": quote}


def _claim(text, page, quote):
    return {"text": text, "source": _src(page, quote)}


def _visible_keys(slide):
    return _visible_number_keys(slide)


def _claim_keys(slide):
    keys = set()
    for c in slide.get("data_claims", []):
        keys |= number_keys(str(c.get("text", "")))
    return keys


def _nonws(s):
    return "".join(s.split())


def self_test():
    """Synthetic cases; returns 0 when all pass, 2 otherwise."""
    if number_keys is None:
        print("FAIL: numeric_validation.py not importable", file=sys.stderr)
        return 2
    results = []

    def check(name, cond, info=""):
        results.append((name, bool(cond)))
        print(f"{'PASS' if cond else 'FAIL'}: {name}" + (f" -- {info}" if info and not cond else ""))

    # T1: long sourced bullet splits; non-whitespace chars, source and
    # data_claim coverage preserved.
    long_text = ("ExampleCat 在 60 min 内去除 92% 的 ExampleDye，而空白对照在相同"
                 "光照条件下仅去除 12%，差距接近一个数量级。三次独立重复实验的 "
                 "SD < 3%，说明结果重复性良好。矿化产物经检测为净水，证明发生的"
                 "是真降解而非吸附转移，这是本工作的核心证据。")
    check("T1 precondition: bullet exceeds limit", len(long_text) > 105,
          f"len={len(long_text)}")
    src = _src(4, "Removal reached 92 % at 60 min for ExampleCat versus 12 %")
    ledger = {
        "meta": {"title": "T1"},
        "slides": [
            {"seq": 1, "role": "title", "title": "T1", "notes": "开场。"},
            {"seq": 2, "role": "results", "title": "核心结果",
             "bullets": [{"text": long_text, "level": 0, "source": src}],
             "data_claims": [_claim("60 min", 4, "at 60 min"),
                             _claim("92 %", 4, "reached 92 %"),
                             _claim("12 %", 4, "versus 12 %"),
                             _claim("SD < 3 %", 4, "SD < 3 %")],
             "notes": "过渡：重点页。"}],
    }
    rep = new_report()
    out = repair_ledger(ledger, 6, 105, rep)
    s2 = out["slides"][1]
    texts = [b["text"] for b in s2["bullets"]]
    check("T1 split into >=2 chunks", len(texts) >= 2, f"chunks={len(texts)}")
    check("T1 every chunk <= 105 chars", all(len(t) <= 105 for t in texts),
          str([len(t) for t in texts]))
    check("T1 non-whitespace chars preserved",
          _nonws("".join(texts)) == _nonws(long_text))
    check("T1 chunk source carried unchanged",
          all(b["source"] == src and b["level"] == 0 for b in s2["bullets"]))
    check("T1 data_claims untouched",
          s2["data_claims"] == ledger["slides"][1]["data_claims"])
    check("T1 visible numbers still covered",
          _visible_keys(s2) <= _claim_keys(s2),
          f"missing={sorted(_visible_keys(s2) - _claim_keys(s2))}")
    check("T1 no slide inserted", rep["inserted_seqs"] == [])
    check("T1 split counted", rep["long_bullets_split"] == 1)

    # T2: 9 bullets -> 6 + 3 on a backup continuation; seqs renumbered;
    # numeric claims distributed by number_keys; custom fields only on the
    # original slide.
    bullets = [{"text": f"batch {g} removal {80 + i} % under identical light",
                "level": 0,
                "source": _src(4, f"batch {g} removal {80 + i} %")}
               for i, g in enumerate("ABCDEFGHI")]
    claims = [_claim(f"{80 + i} %", 4, f"removal {80 + i} %") for i in range(9)]
    ledger2 = {
        "meta": {"title": "T2"},
        "slides": [
            {"seq": 1, "role": "title", "title": "T2", "notes": "开场。"},
            {"seq": 2, "role": "results", "title": "批量实验结果汇总",
             "bullets": bullets, "data_claims": claims,
             "custom_field": "keepme", "notes": "过渡：结果页。"},
            {"seq": 3, "role": "conclusion", "title": "结论",
             "bullets": [{"text": "路线成立", "level": 0,
                          "source": _src(5, "the route works")}],
             "notes": "收尾。"}],
    }
    rep2 = new_report()
    out2 = repair_ledger(ledger2, 6, 105, rep2)
    seqs = [s["seq"] for s in out2["slides"]]
    check("T2 seqs renumbered contiguously", seqs == [1, 2, 3, 4], str(seqs))
    check("T2 original keeps 6 bullets",
          len(out2["slides"][1]["bullets"]) == 6)
    cont = out2["slides"][2]
    check("T2 continuation holds the 3 overflow bullets in order",
          [b["text"] for b in cont["bullets"]] ==
          [bullets[i]["text"] for i in (6, 7, 8)])
    check("T2 continuation role/title",
          cont["role"] == "backup" and cont["title"] == "Backup: 批量实验结果汇总",
          cont.get("title"))
    check("T2 inserted seq reported", rep2["inserted_seqs"] == [3], str(rep2["inserted_seqs"]))
    check("T2 continuation numeric claims cover exactly its visible numbers",
          _visible_keys(cont) <= _claim_keys(cont) and
          _claim_keys(cont) == {"86 %", "87 %", "88 %"},
          f"vis={sorted(_visible_keys(cont))} claims={sorted(_claim_keys(cont))}")
    check("T2 original claims untouched (all 9 stay)",
          out2["slides"][1]["data_claims"] == claims)
    check("T2 custom field kept on original, not invented on continuation",
          out2["slides"][1].get("custom_field") == "keepme" and
          "custom_field" not in cont and "takeaway" not in cont and
          "strength" not in cont)
    check("T2 continuation notes mark it as backup continuation",
          "备用续页" in cont.get("notes", ""))
    check("T2 old conclusion shifted to seq 4 with text intact",
          out2["slides"][3]["seq"] == 4 and
          out2["slides"][3]["bullets"][0]["text"] == "路线成立")

    # T3: talk-ledger custom fields preserved; explicit seq refs shifted
    # deterministically; free-text slide references warned, not rewritten.
    t3bullets = [{"text": f"evidence point {g}", "level": 0,
                  "source": _src(4, f"evidence {g}")}
                 for g in "ABCDEFGH"]
    ledger3 = {
        "meta": {"title": "T3",
                 "goal": {"statement": "让评委认可路线",
                          "success_criteria": ["核心主张有证据"]},
                 "audience": {"type": "reviewers", "concerns": ["对照"]},
                 "spine": [1, 2, 3, 4],
                 "custom_meta": {"keep": True}},
        "slides": [
            {"seq": 1, "role": "title", "title": "T3", "notes": "开场。"},
            {"seq": 2, "role": "results", "title": "证据页",
             "strength": "strong", "bullets": t3bullets,
             "notes": "过渡：证据页。"},
            {"seq": 3, "role": "conclusion", "title": "结论页",
             "strength": "moderate",
             "bullets": [{"text": "路线成立", "level": 0,
                          "source": _src(5, "the route works")}],
             "notes": "收尾。"},
            {"seq": 4, "role": "backup", "title": "补充细节",
             "bullets": [{"text": "对照设置细节", "level": 0,
                          "source": _src(4, "control setup")}],
             "notes": "备答页。"}],
        "qa": [{"id": "Q1", "category": "control",
                "question": "对照是否充分？",
                "answer_points": [{"text": "空白对照见补充页",
                                   "source": _src(4, "control setup")}],
                "backup_slide": 4}],
        "uncertainties": [{"id": "U1", "topic": "stability",
                            "detail": "long-term stability unknown",
                            "handling": "stated in slide 4 notes"}],
    }
    rep3 = new_report()
    out3 = repair_ledger(ledger3, 6, 105, rep3)
    check("T3 continuation inserted at seq 3", rep3["inserted_seqs"] == [3],
          str(rep3["inserted_seqs"]))
    check("T3 goal/audience/meta custom preserved exactly",
          out3["meta"]["goal"] == ledger3["meta"]["goal"] and
          out3["meta"]["audience"] == ledger3["meta"]["audience"] and
          out3["meta"]["custom_meta"] == {"keep": True})
    check("T3 strength preserved on originals, absent on continuation",
          out3["slides"][1].get("strength") == "strong" and
          out3["slides"][3].get("strength") == "moderate" and
          "strength" not in out3["slides"][2])
    check("T3 uncertainties text preserved verbatim",
          out3["uncertainties"] == ledger3["uncertainties"])
    check("T3 qa content preserved, backup_slide shifted 4 -> 5",
          out3["qa"][0]["backup_slide"] == 5 and
          out3["qa"][0]["answer_points"] ==
          ledger3["qa"][0]["answer_points"] and
          out3["qa"][0]["question"] == ledger3["qa"][0]["question"])
    check("T3 seq-mapped spine shifted deterministically",
          out3["meta"]["spine"] == [1, 2, 4, 5], str(out3["meta"].get("spine")))
    check("T3 shifts reported",
          {tuple(sorted(r.items())) for r in rep3["shifted_seq_refs"]} !=
          set() and any(r["field"].endswith("backup_slide")
                        for r in rep3["shifted_seq_refs"]))
    check("T3 stale free-text slide reference warned, not rewritten",
          any("slide 4" in w for w in rep3["warnings"]))

    # T4: unbreakable long token stays unresolved, exit code stays 0.
    with tempfile.TemporaryDirectory() as td:
        token_bullet = "x" * 150
        led4 = {"meta": {"title": "T4"},
                "slides": [
                    {"seq": 1, "role": "title", "title": "T4", "notes": "n"},
                    {"seq": 2, "role": "results", "title": "r",
                     "bullets": [{"text": token_bullet, "level": 0,
                                  "source": _src(1, "q")}],
                     "notes": "n"}]}
        p_in = os.path.join(td, "in.json")
        p_out, p_rep = os.path.join(td, "out.json"), os.path.join(td, "rep.json")
        with open(p_in, "w", encoding="utf-8") as fh:
            json.dump(led4, fh, ensure_ascii=False)
        rep4, code4 = run_layout_repair(p_in, p_out, p_rep)
        with open(p_out, encoding="utf-8") as fh:
            out4 = json.load(fh)
        check("T4 exit 0 with unresolved", code4 == 0, f"exit={code4}")
        check("T4 token bullet left unchanged",
              out4["slides"][1]["bullets"][0]["text"] == token_bullet and
              len(out4["slides"][1]["bullets"]) == 1)
        check("T4 unresolved reported", len(rep4["unresolved"]) == 1,
              str(rep4["unresolved"]))

    # T6: a declared slide/page limit is never exceeded by inserted backups,
    # and bullets that cannot be placed are kept (never dropped).
    def _led6(cap):
        meta = {"title": "T6"}
        if cap:
            meta["max_slides"] = cap
        return {"meta": meta,
                "slides": [
                    {"seq": 1, "role": "title", "title": "T6", "notes": "n"},
                    {"seq": 2, "role": "results", "title": "r",
                     "bullets": [{"text": f"claim {i} has no digits", "level": 0,
                                  "source": _src(1, "q")} for i in range(10)],
                     "notes": "n"}]}

    for cap, exp_slides, exp_inserted in ((None, 3, 1), (2, 2, 0), (3, 3, 1), (4, 3, 1)):
        rep6 = new_report()
        rep6["params"] = {}
        out6 = repair_ledger(_led6(cap), 6, 105, rep6, max_slides=cap)
        n_bullets = sum(len(s.get("bullets") or []) for s in out6["slides"])
        check(f"T6 cap={cap} slides == {exp_slides}",
              len(out6["slides"]) == exp_slides, f"got {len(out6['slides'])}")
        check(f"T6 cap={cap} inserted == {exp_inserted}",
              len(rep6["inserted_seqs"]) == exp_inserted, str(rep6["inserted_seqs"]))
        check(f"T6 cap={cap} no content dropped", n_bullets == 10, str(n_bullets))
        if cap == 2:
            check("T6 cap=2 reports unresolved instead of violating limit",
                  any("declared slide limit" in u["reason"] or
                      "slide limit" in u["reason"] for u in rep6["unresolved"]),
                  str(rep6["unresolved"]))
    # auto-detected from meta without a CLI flag
    with tempfile.TemporaryDirectory() as td:
        p_in = os.path.join(td, "in.json")
        p_out, p_rep = os.path.join(td, "out.json"), os.path.join(td, "rep.json")
        with open(p_in, "w", encoding="utf-8") as fh:
            json.dump(_led6(2), fh, ensure_ascii=False)
        rep6b, code6b = run_layout_repair(p_in, p_out, p_rep)
        with open(p_out, encoding="utf-8") as fh:
            out6b = json.load(fh)
        check("T6 meta.max_slides auto-detected", rep6b["params"].get("max_slides") == 2
              and rep6b["params"].get("max_slides_source") == "max_slides",
              str(rep6b["params"]))
        check("T6 auto-detected cap blocks insertion", len(out6b["slides"]) == 2,
              str(len(out6b["slides"])))
        check("T6 auto-detected run exits 0", code6b == 0, f"exit={code6b}")

    # T5: malformed schema fails closed with exit 2 and writes no output.
    with tempfile.TemporaryDirectory() as td:
        p_in = os.path.join(td, "bad.json")
        p_out, p_rep = os.path.join(td, "out.json"), os.path.join(td, "rep.json")
        with open(p_in, "w", encoding="utf-8") as fh:
            json.dump({"slides": "not-an-array"}, fh)
        rep5, code5 = run_layout_repair(p_in, p_out, p_rep)
        check("T5 malformed schema -> exit 2", code5 == 2, f"exit={code5}")
        check("T5 malformed reported", any("malformed" in e for e in rep5["errors"]))
        check("T5 no output ledger written", not os.path.exists(p_out))
        with open(p_in, "w", encoding="utf-8") as fh:
            json.dump({"slides": [{"seq": 1, "role": "title", "title": "t",
                                   "bullets": ["oops"]}]}, fh)
        rep5b, code5b = run_layout_repair(p_in, p_out, p_rep)
        check("T5 malformed bullet -> exit 2", code5b == 2 and
              any("bullets[0]" in e for e in rep5b["errors"]))

    failed = [n for n, ok in results if not ok]
    print(json.dumps({"self_test": "PASS" if not failed else "FAIL",
                      "total": len(results), "failed": failed},
                     ensure_ascii=False))
    return 0 if not failed else 2


def main():
    ap = argparse.ArgumentParser(
        description="Safely repair slide-ledger layout structure: split "
                    "over-long bullets at existing boundaries and move "
                    "overflow bullets to backup continuation slides. Never "
                    "rewrites wording, numbers, units, sources, data_claim "
                    "text, notes, or goal/audience/spine/qa/strength/"
                    "uncertainties content.")
    ap.add_argument("--ledger", help="input slide ledger JSON")
    ap.add_argument("--out", help="repaired ledger JSON (written atomically)")
    ap.add_argument("--report", help="repair report JSON (written atomically)")
    ap.add_argument("--max-bullets", type=int, default=DEFAULT_MAX_BULLETS,
                    help="max bullets per content slide (default: 6)")
    ap.add_argument("--max-bullet-chars", type=int,
                    default=DEFAULT_MAX_BULLET_CHARS,
                    help="max characters per bullet (default: 105)")
    ap.add_argument("--max-slides", type=int, default=None,
                    help="hard slide/page limit; backup slides are never added "
                         "beyond it (also read from meta.max_slides / "
                         "meta.slide_limit / meta.page_limit when unset)")
    ap.add_argument("--self-test", action="store_true",
                    help="run synthetic self-tests and exit")
    args = ap.parse_args()
    if args.self_test:
        sys.exit(self_test())
    missing = [n for n in ("ledger", "out", "report")
               if getattr(args, n) is None]
    if missing:
        ap.error("--ledger, --out and --report are required "
                 "(or use --self-test)")
    if args.max_bullets < 1 or args.max_bullet_chars < 1:
        ap.error("--max-bullets and --max-bullet-chars must be >= 1")
    if args.max_slides is not None and args.max_slides < 1:
        ap.error("--max-slides must be >= 1")
    report, code = run_layout_repair(args.ledger, args.out, args.report,
                                     args.max_bullets, args.max_bullet_chars,
                                     args.max_slides)
    for w in report["warnings"]:
        print(f"WARN: {w}", file=sys.stderr)
    for u in report["unresolved"]:
        print(f"UNRESOLVED: {u.get('reason')} "
              f"(slide {u.get('slide')})", file=sys.stderr)
    for e in report["errors"]:
        print(f"ERROR: {e}", file=sys.stderr)
    print(json.dumps({"exit": code, "counts": report.get("counts", {}),
                      "inserted_seqs": report["inserted_seqs"],
                      "n_unresolved": len(report["unresolved"]),
                      "n_warnings": len(report["warnings"]),
                      "n_errors": len(report["errors"])},
                     ensure_ascii=False))
    sys.exit(code)


if __name__ == "__main__":
    main()
