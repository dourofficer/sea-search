"""S4: filters, in order of cost (see notes/wp1.1.md, S4).

candidates.jsonl -> verified.jsonl + rejected.jsonl (+ reports/s4.json)

Step 1 programmatic: quotes in pages, fact answers in quotes, answer not in question (except comparison),
        no hidden name in any script (name table), question language (GlotLID), no now/current words; the answer
        follows from the path (years_between: exactly the difference of the two calendar years).
Step 2 closed-book: flash x3 (dropped if >= 2/3 correct; early stop when decided). A comparison/temporal
        answer is correct only if the compared values are also right.
Step 3 grounded + leave-one-out with deepseek-v4-pro, which never sees the gold answer. A T3 answerable
        without exactly one page is demoted to T2.
Step 4 uniqueness against other-language Wikipedia pages (xref_doc_ids; S5 search is deferred), then the
        criteria checklist (in_lang.md + hop file) graded by pro; pass only if no item fails.
Pro closed-book x3 (a stored flag, not a filter) is computed for the items that pass all steps.
"""
from __future__ import annotations

import difflib
import re
from collections import Counter, defaultdict

from .. import llm
from .answers import answer_qids, compare_values_ok, match_all, value_in_text
from .common import (CB_MODEL, VERIFY_MODEL, article_refs, excerpt, legacy_prompts, load_inputs, log,
                     now_words_in, compound_question, scale_parser, squash, strip_names, write_jsonl, write_report,
                     years_between_gold)
from .io import read_jsonl
from .usage import stage_run
from .langid import detect, raw_predict
from .names import norm
from .prompts import closed_book_prompt, criteria_prompt, criteria_ids, grounded_prompt, uniqueness_prompt

COMPARE_OPS = ("comparison", "temporal")
STEP_NAMES = {0: "s2", 1: "programmatic", 2: "closed_book", 3: "grounded_loo", 4: "uniqueness_criteria"}


# ====================================================================== step 1
def _snap_quote(quote: str, text: str) -> tuple[str | None, str | None]:
    """Return (quote as found in the page, repair note) or (None, None) if the quote is not in the page."""
    if not quote:
        return None, None
    sq, st = squash(quote), squash(text)
    if sq in st:
        return sq, None
    q2 = sq.strip(" .\"'…")
    if len(q2) >= 15 and q2 in st:
        return q2, "trimmed"
    # pieces joined by an ellipsis
    pieces = [p.strip() for p in re.split(r"\s*(?:\.\.\.|…|\[\.\.\.\])\s*", sq) if p.strip()]
    if len(pieces) > 1 and all(len(p) >= 12 and p in st for p in pieces):
        return sq, "ellipsis_pieces"
    # near-exact: longest common block covers >= 90% of the quote
    i = st.find(sq[:25]) if len(sq) > 25 else -1
    if i < 0:
        i = st.find(sq[-25:]) - max(0, len(sq) - 25) if len(sq) > 25 else -1
    lo = max(0, i - 200) if i >= 0 else 0
    hay = st[lo:lo + len(sq) + 400] if i >= 0 else None
    if hay:
        sm = difflib.SequenceMatcher(None, hay, sq, autojunk=False)
        blocks = sm.get_matching_blocks()
        covered = sum(b.size for b in blocks)
        if covered >= 0.9 * len(sq) and blocks:
            a0 = blocks[0].a
            a1 = max(b.a + b.size for b in blocks if b.size)
            return hay[a0:a1], f"snapped({covered / len(sq):.2f})"
    return None, None


# Words used only in Indonesian (never in Malaysian Malay) and vice versa; used to settle GlotLID's
# id/ms confusion on short questions.
ID_ONLY = ["bisa", "uang", "rumah sakit", "kantor", "mobil", "kapan", "gimana", "banget", "nggak", "enggak",
           "universitas", "dong", "sih", "aja", "tahun berapakah", "sepak bola", "film"]
MS_ONLY = ["boleh", "wang", "hospital", "pejabat", "kereta", "bilakah", "universiti", "filem", "negeri",
           "dilahirkan", "manakah", "iaitu", "ialah", "julai", "ogos", "disember", "mac"]
CONFUSABLE = {("ms", "id"), ("id", "ms"), ("fil", "en")}
GLOT = {"ms": ("zsm_Latn", "zlm_Latn", "msa_Latn"), "id": ("ind_Latn",), "fil": ("fil_Latn", "tgl_Latn"),
        "en": ("eng_Latn",), "th": ("tha_Thai",), "vi": ("vie_Latn",)}


def _has_any(text: str, words) -> list[str]:
    low = text.casefold()
    return [w for w in words if re.search(r"(?<![^\W_])" + re.escape(w) + r"(?![^\W_])", low)]


def question_lang_ok(q: str, lang: str, named: list[str]) -> tuple[bool, dict]:
    """GlotLID on the question with entity names removed. For the confusable pairs (ms/id, fil/en) a short
    question is accepted when the target language is GlotLID's second choice with p >= 0.2 and the question
    contains no word exclusive to the other language (and, for ms, no Indonesian-only word in any case)."""
    stripped = strip_names(q, named) or q
    lg, sc = detect(stripped)
    top = raw_predict(stripped, k=3)
    info = {"detected": lg, "score": sc, "top3": top}
    if lang == "ms":
        bad = _has_any(stripped, ID_ONLY)
        if bad:
            info["indonesian_words"] = bad
            return False, info
    if lg == lang:
        return True, info
    # GlotLID cannot separate Malay from Indonesian on a short question; accept when no word exclusive to
    # the detected language occurs (IN-1 of the criteria checks the vocabulary again).
    if (lang, lg) in (("ms", "id"), ("id", "ms")):
        other_words = _has_any(stripped, ID_ONLY if lg == "id" else MS_ONLY)
        info["other_language_words"] = other_words
        if not other_words:
            info["accepted_as"] = f"{lang} (no {lg}-only words)"
            return True, info
    if (lang, lg) in CONFUSABLE:
        p_target = sum(p for l, p in top if l in GLOT.get(lang, ()))
        other_words = _has_any(stripped, MS_ONLY if lg == "ms" else ID_ONLY if lg == "id" else [])
        info["p_target"] = round(p_target, 3)
        if p_target >= 0.2 and not other_words:
            info["accepted_as"] = f"{lang} (2nd choice)"
            return True, info
    return False, info


def answer_consistency(c: dict, names) -> list[str]:
    """The answer must follow from the path's own values (years_between difference, comparison extreme,
    final hop value). Catches a generator that computed or picked the wrong value."""
    from .answers import match as amatch
    facts, op = c["facts"], c["op"]
    if op == "years_between":
        # gold = difference of the two calendar years of the path's dates (common.years_between_gold); the
        # generated answer must state exactly that number, and answer_value (set in code by S3) must equal it
        exp = years_between_gold(facts)
        if exp is None:
            return ["years_between_dates"]
        out = []
        if amatch(str(c.get("answer") or ""), str(exp), [], "number", str(exp)) is not True:
            out.append(f"years_between_wrong(expected {exp}, answer {str(c.get('answer'))[:40]!r})")
        try:
            av_ok = abs(float(str(c.get("answer_value")).replace(",", "")) - exp) < 1e-9
        except ValueError:
            av_ok = False
        if not av_ok:
            out.append(f"years_between_wrong(expected {exp}, answer_value {c.get('answer_value')!r})")
        return out
    if op in COMPARE_OPS:
        lit = [f for f in facts if f.get("value") is not None]
        d = str(c.get("direction") or "").lower()
        if len(lit) >= 2 and d in ("earliest", "latest", "largest", "smallest"):
            def key(f):  # '1934' -> (1934,), '1934-06-27' -> (1934, 6, 27), '1804.59' -> (1804.59,)
                return tuple(float(x) for x in re.findall(r"\d+(?:\.\d+)?", str(f["value"]))) or (0.0,)
            pick = (min if d in ("earliest", "smallest") else max)(lit, key=key)
            forms = names.names(pick["subject"])
            comp = [x for x in (c.get("compared") or []) if isinstance(x, dict)]
            if len(comp) == len(lit):
                forms = forms + [comp[lit.index(pick)].get("entity") or ""]
            na = norm(c["answer"])
            if not any(norm(f) and (norm(f) == na or norm(f) in na or na in norm(f)) for f in forms):
                return [f"comparison_answer_wrong(expected {pick['subject']})"]
        return []
    last = facts[-1]
    if op != "single" and last.get("value") is not None:
        r = amatch(c["answer"], str(last["value"]), c.get("aliases", []), c.get("answer_type"), str(last["value"]))
        if r is False and amatch(str(c.get("answer_value") or ""), str(last["value"]), [], c.get("answer_type"),
                                 str(last["value"])) is False:
            return ["answer_differs_from_path_value"]
    return []


def answer_in_text(text: str, forms, answer_value=None, answer_type=None) -> bool:
    """Does any form of the answer occur in `text`? Thai/CJK by substring, Latin on word boundaries,
    numbers and years on digit boundaries (also the CE value of a year answer)."""
    from .names import contains
    nt = norm(text)
    forms = [str(f) for f in forms if f]
    if answer_value and answer_type in ("year", "number"):
        forms.append(str(answer_value))
    for f in forms:
        nf = norm(f)
        if not nf:
            continue
        if re.fullmatch(r"[\d.,\s]+", nf):
            if re.search(r"(?<!\d)" + re.escape(nf.strip()) + r"(?!\d)", nt):
                return True
        elif contains(nt, f):
            return True
    return False


def hidden_leaks(q: str, c: dict, names) -> list:
    """Names of hidden entities that occur in question `q`. Names of the entities the question does name are
    removed first ('bahasa Inggris' names the language, not England). Generator-listed hidden names count
    only for ops that have hidden entities and only if they are not names of a named entity. One-word aliases
    of 5 letters or fewer are ignored (generic words such as 'Đảng')."""
    hidden = list(c.get("hidden_qids", []))
    if not hidden:
        return []
    named = [qid for qid in c["entities"] if qid not in hidden]
    named_forms = [n for qid in named for n in names.names(qid)]
    qn = strip_names(q, named_forms)
    leaks = [(qid, n) for qid, n in names.find_in(qn, hidden)
             if not (len(norm(n).split()) == 1 and len(norm(n)) <= 5)]
    named_norm = {norm(n) for n in named_forms}
    for hn in c.get("hidden_names", []):
        nh = norm(hn)
        if len(nh) >= 3 and nh not in named_norm and not (len(nh.split()) == 1 and len(nh) <= 5) and \
                contains_name(norm(qn), hn):
            leaks.append(("gen", hn))
    return leaks


def contains_name(norm_text: str, name: str) -> bool:
    from .names import contains
    return contains(norm_text, name)


def step1(c: dict, corpus, names) -> tuple[list[str], dict]:
    fails, info = [], {"repairs": []}
    q = c["question"]
    lang = c["lang"]
    if not q or not c.get("answer"):
        return ["empty_question_or_answer"], info
    if c.get("n_facts_returned") != len(c["facts"]):
        fails.append(f"facts_count({c.get('n_facts_returned')}!={len(c['facts'])})")
    for i, f in enumerate(c["facts"], 1):
        doc = corpus.get(f["doc_id"])
        if doc is None:
            fails.append(f"doc_missing(f{i})")
            continue
        if not f.get("sub_question") or not f.get("answer"):
            fails.append(f"fact_incomplete(f{i})")
            continue
        snapped, note = _snap_quote(f.get("quote") or "", doc["text"])
        if snapped is None:
            fails.append(f"quote_not_in_page(f{i})")
            continue
        if note:
            info["repairs"].append(f"f{i} quote {note}")
            f["quote"] = snapped
        alt = []
        if f.get("object"):
            alt = names.names(f["object"])
        if not value_in_text(f["answer"], f["quote"], alt):
            fails.append(f"fact_answer_not_in_quote(f{i})")
    # answer not in question
    if c["op"] not in COMPARE_OPS:
        if answer_in_text(q, [c["answer"]] + c.get("aliases", []), c.get("answer_value"), c.get("answer_type")):
            fails.append("answer_in_question")
    else:
        # the answer must be one of the named entities; the compared values must not be in the question
        named = [n for qid in c["entities"] for n in names.names(qid)]
        if not (norm(c["answer"]) and norm(c["answer"]) in norm(q)):
            fails.append("comparison_answer_not_named_in_question")
        for f in c["facts"]:
            v = f.get("answer") or ""
            if v and len(norm(v)) >= 3 and norm(v) in norm(strip_names(q, named)):
                fails.append("compared_value_in_question")
                break
    # hidden names (name table, any script) + generator's own hidden_names
    leaks = hidden_leaks(q, c, names)
    if leaks:
        fails.append("hidden_name_in_question")
        info["leaks"] = leaks[:5]
    # language
    named_names = [n for qid in c["entities"] for n in names.names(qid)]
    ok, linfo = question_lang_ok(q, lang, named_names)
    info["langid"] = linfo
    if not ok:
        fails.append(f"question_lang({linfo['detected']})")
    # one question, no reference to 'the article' (names removed first: titles may contain question words)
    qn = strip_names(q, [n for qid in c["entities"] for n in names.names(qid)])
    qw = compound_question(qn, lang)
    if qw and c["op"] not in COMPARE_OPS:
        fails.append("compound_question")
        info["question_words"] = qw
    ar = article_refs(qn, lang)
    if ar:
        fails.append("refers_to_article")
        info["article_refs"] = ar
    # now/current words
    nw = now_words_in(q, lang)
    if nw:
        fails.append("now_word")
        info["now_words"] = nw
    # answer form
    ans = c["answer"]
    if len(ans) > 80 or (lang != "th" and len(ans.split()) > 8 and c.get("answer_type") not in ("person",
                                                                                          "organisation", "work")):
        fails.append("answer_not_short")
    if c["tier"] != "T1" and c["op"] in ("bridge", "chain", "years_between") and not c.get("hidden_qids"):
        fails.append("no_hidden_entity")
    fails += answer_consistency(c, names)
    return fails, info


# ====================================================================== step 2
def compared_targets(c: dict, names) -> tuple[list[str], list[str]]:
    """(entity names as in the question, gold values) for comparison-like ops: the facts with a literal value."""
    ents, vals = [], []
    comp = [x for x in (c.get("compared") or []) if isinstance(x, dict)]
    lit = [f for f in c["facts"] if f.get("value") is not None]
    for j, f in enumerate(lit):
        nm = comp[j].get("entity") if j < len(comp) and len(comp) == len(lit) else None
        nm = nm or names.best(f["subject"], c["lang"]) or names.best(f["subject"], "en") or f["subject"]
        ents.append(nm)
        vals.append(str(f["value"]))
    return ents, vals


def closed_book(c: dict, names, model: str, n: int = 3, early_stop: bool = True, question: str | None = None,
                answer=None, aliases=None, tag="closed_book") -> dict:
    """Ask `model` n times without documents. Returns {'correct': k, 'n': m, 'answers': [...], ...}."""
    q = question or c["question"]
    comp = c["op"] in COMPARE_OPS
    ents, vals = compared_targets(c, names) if comp else ([], [])
    prompt = closed_book_prompt(q, ents if comp else None, years_between=c["op"] == "years_between")
    answers, values, models, correct = [], [], set(), []
    gold, gl = (answer or c["answer"]), (aliases if aliases is not None else c.get("aliases", []))
    qids = answer_qids({**c, "answer": gold}, names)
    for s in range(n):
        r = llm.chat(model, [{"role": "user", "content": prompt}], max_tokens=1024, json=True, sample=s,
                     tag=tag, validate=lambda p: isinstance(p, dict) and "answer" in p)
        p = r.get("parsed")
        p = p if isinstance(p, dict) else {}
        models.add(r["model_returned"])
        answers.append(str(p.get("answer") or ""))
        vals_ = p.get("values") or []
        values.append(list(vals_.values()) if isinstance(vals_, dict) else vals_ if isinstance(vals_, list) else [vals_])
        ok, _ = match_all(q, [answers[-1]], gold, gl, c.get("answer_type"), c.get("answer_value"), tag=tag + "_judge",
                          names=names, gold_qids=qids)
        good = ok[0]
        if good and comp:
            good = compare_values_ok([str(v) for v in values[-1]], vals)
        correct.append(bool(good))
        k = sum(correct)
        if early_stop and n == 3 and len(correct) == 2 and (k == 2 or k == 0):
            break
    return {"model": model, "model_returned": sorted(models), "n": len(correct), "correct": sum(correct),
            "answers": answers, "values": values if comp else None, "per_sample": correct,
            "rate": round(sum(correct) / len(correct), 3)}


# ====================================================================== step 3
# Document excerpts sent to the verifier: page lead + a window around the evidence. Sized for cost (pro input
# dominates S4/S7 spend); a mention of the bridge entity far from the evidence can be missed (see README).
GROUNDED_WIDTH, GROUNDED_LEAD = 4000, 1200
GRADING_WIDTH, GRADING_LEAD = 2500, 800
GROUNDED_MAX_TOKENS, GROUNDED_MAX_TOKENS_REASONING = 3072, 6144


def doc_view(doc: dict, quote: str | None, width=GROUNDED_WIDTH, lead=GROUNDED_LEAD) -> dict:
    return {"title": doc.get("title"), "url": doc.get("url"), "text": excerpt(doc["text"], quote, width, lead)}


def step3_reasoning(c: dict, kind: str) -> str:
    """Reasoning mode of a step-3 call: kind "grounded" (all gold pages) or "loo" (leave-one-out), from
    config.LLM_REASONING ("s4.<kind>.<op>" overrides "s4.<kind>"; default off)."""
    return llm.reasoning_for(f"s4.{kind}.{c['op']}")


def grounded_answer(c: dict, docs: list[dict], tag: str, reasoning=None, meta: dict | None = None) -> tuple[str, str]:
    """reasoning: None = from config (step3_reasoning by the call kind of `tag`). meta, if given, receives the
    call's usage / cache / mode / working (for experiments)."""
    if reasoning is None:
        reasoning = step3_reasoning(c, tag.split(".", 1)[1] if tag.startswith("s4.") else tag)
    # with reasoning on, the thinking tokens count against max_tokens: 3072 truncated ~8% of the LOW calls of
    # outputs/sea-queries-v2/exp_reasoning; reasoning-off calls keep 3072 (and their cache keys)
    mt = GROUNDED_MAX_TOKENS_REASONING if llm.reasoning_mode(reasoning) != "off" else GROUNDED_MAX_TOKENS
    prompt = grounded_prompt(c["question"], docs, years_between=c["op"] == "years_between")
    r = llm.chat(VERIFY_MODEL, [{"role": "user", "content": prompt}],
                 max_tokens=mt, json=True, tag=tag, reasoning=reasoning,
                 validate=lambda p: isinstance(p, dict) and isinstance(p.get("answer"), (str, int, float)))
    p = r.get("parsed")
    if meta is not None:
        meta.update({k: r.get(k) for k in ("usage", "cached", "reasoning_mode", "latency_s", "resamples",
                                            "max_tokens_used", "finish_reason")})
        meta["working"] = p.get("working") if isinstance(p, dict) else None
    return str((p.get("answer") if isinstance(p, dict) else "") or ""), r["model_returned"]


def leave_one_out(c: dict, views: list[dict], reasoning=None, metas: list | None = None,
                  names=None) -> tuple[list[int], list]:
    """Leave-one-out of step 3: ask again with each page removed, in order, until the outcome is decided (a T2
    or non-chain item stops at the first page it can do without, a chain at the second). Returns (indices of
    removable pages, per-call records)."""
    answerable, recs = [], []
    qids = answer_qids(c, names)
    for k in range(len(views)):
        sub = views[:k] + views[k + 1:]
        meta = {} if metas is not None else None
        a, mr2 = grounded_answer(c, sub, "s4.loo", reasoning=reasoning, meta=meta)
        okk, _ = match_all(c["question"], [a], c["answer"], c.get("aliases", []), c.get("answer_type"),
                           c.get("answer_value"), tag="s4.loo_judge", names=names, gold_qids=qids)
        recs.append({"removed": k + 1, "answer": a, "answerable": okk[0], "model_returned": mr2})
        if metas is not None:
            metas.append(meta)
        if okk[0]:
            answerable.append(k)
            if c["tier"] == "T2" or len(answerable) >= 2 or c["op"] != "chain":
                break
    return answerable, recs


def step3(c: dict, corpus, names=None) -> tuple[list[str], dict]:
    views = [doc_view(corpus[f["doc_id"]], f.get("quote")) for f in c["facts"]]
    ans, mr = grounded_answer(c, views, "s4.grounded")
    ok, minfo = match_all(c["question"], [ans], c["answer"], c.get("aliases", []), c.get("answer_type"),
                          c.get("answer_value"), tag="s4.grounded_judge", names=names,
                          gold_qids=answer_qids(c, names))
    info = {"grounded": {"answer": ans, "correct": ok[0], "model_returned": mr}, "loo": []}
    g_mode, l_mode = step3_reasoning(c, "grounded"), step3_reasoning(c, "loo")
    if g_mode != "off" or l_mode != "off":  # recorded only when not the default, so default output is unchanged
        info["reasoning"] = {"grounded": g_mode, "loo": l_mode}
    if not ok[0]:
        return ["grounded_wrong"], info
    if c["tier"] == "T1" or len(views) < 2:
        return [], info
    answerable, info["loo"] = leave_one_out(c, views, names=names)
    if not answerable:
        return [], info
    # only a chain can be demoted: its question still reads as a 2-hop question without the dropped page.
    # A temporal/years_between question names every compared entity, so a removable page is a defect.
    if c["tier"] == "T3" and len(answerable) == 1 and c["op"] == "chain":
        info["demote_drop"] = answerable[0]
        return ["demote_T3_to_T2"], info
    return [f"page_not_necessary({','.join(str(k + 1) for k in answerable)})"], info


def demote(c: dict, k: int) -> dict:
    c = dict(c)
    c["demoted_from"] = {"tier": c["tier"], "op": c["op"], "dropped_fact": c["facts"][k]}
    c["facts"] = c["facts"][:k] + c["facts"][k + 1:]
    c["tier"] = "T2"
    c["op"] = "bridge"
    return c


# ====================================================================== step 4
def _xref_text(doc: dict, needles: list[str], lead=2500, win=1200, max_wins=2) -> str:
    t = doc["text"]
    if len(t) <= lead + win * max_wins:
        return t
    parts = [t[:lead]]
    nt = t.casefold()
    used = 0
    for n in needles:
        if not n or len(n) < 3:
            continue
        i = nt.find(n.casefold(), lead)
        if i >= 0:
            parts.append(t[max(lead, i - win // 2): i + win // 2])
            used += 1
            if used >= max_wins:
                break
    return "\n[...]\n".join(parts)


def uniqueness(c: dict, path: dict, corpus, names) -> tuple[list[str], dict]:
    xref = path.get("xref_doc_ids") or {}
    facts, labels = [], iter("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    gold_ids = {f["doc_id"] for f in c["facts"]}
    for i, f in enumerate(c["facts"], 1):
        srcs = []
        for did in xref.get(f["subject"], [])[:2]:
            d = corpus.get(did)
            if not d or did in gold_ids:
                continue
            needles = []
            if f.get("object"):
                needles += names.names(f["object"])
            if f.get("value"):
                needles.append(str(f["value"])[:4])
            needles.append(f["answer"])
            srcs.append({"label": next(labels), "lang": d.get("lang"), "title": d.get("title"),
                         "text": _xref_text(d, needles), "doc_id": did})
        if srcs:
            facts.append({"n": i, "sub_question": f["sub_question"], "answer": f["answer"], "sources": srcs})
    info = {"checked_facts": [f["n"] for f in facts],
            "sources": {s["label"]: s["doc_id"] for f in facts for s in f["sources"]}}
    if not facts:
        info["status"] = "no_xref_pages"
        return [], info
    r = llm.chat(VERIFY_MODEL, [{"role": "user", "content": uniqueness_prompt(facts)}], max_tokens=4096,
                 json=True, tag="s4.uniqueness",
                 validate=lambda p: isinstance(p, dict) and isinstance(p.get("facts"), list) and all(
                     isinstance(f, dict) and all(isinstance(s, dict) and "stated" in s and "agrees" in s
                                                 for s in f.get("sources") or [None]) for f in p["facts"]))
    info["model_returned"] = r["model_returned"]
    p = r.get("parsed")
    res = (p.get("facts") if isinstance(p, dict) else None) or []
    info["result"] = res
    conflicts = []
    for fr in res:
        if not isinstance(fr, dict):
            continue
        for s in fr.get("sources") or []:
            if isinstance(s, dict) and s.get("stated") and s.get("agrees") is False:
                conflicts.append(f"f{fr.get('fact')}:{s.get('source')}={str(s.get('value'))[:40]}")
    info["status"] = "conflict" if conflicts else "ok"
    return (["uniqueness_conflict"] if conflicts else []), {**info, "conflicts": conflicts}


def structure_note(c: dict) -> str | None:
    """S2 builds `temporal` and `years_between` in shapes that 3_hop.md does not spell out; tell the grader
    how to read them (see SCHEMA.md, 'Ops, precisely')."""
    if c["op"] == "temporal" and not c.get("hidden_qids"):
        return ("This temporal question is a three-way comparison: it NAMES all three compared entities, and "
                "facts 1-3 each give one entity's date. The answer is the name of one of the named entities by "
                "design, so naming it is not a give-away (apply H3-5 as the comparison rule of 2_hop.md H2-5: "
                "the compared dates must not appear). For H3-1/H3-3 read 'B1 and B2' as the three named entities.")
    if c["op"] == "years_between":
        note = ("This years_between question names A and C; fact 1 links A to the hidden entity B, and facts 2 "
                "and 3 give the dates of B and C. The answer is the difference in years. Read H3-1/H3-3/H3-7 "
                "with B1 = B (hidden, described through A) and B2 = C (named).")
        if not legacy_prompts():
            note += (" By the pipeline's convention the question asks for the difference between the two "
                     "calendar years (the year of B's date and the year of C's date; months and days do not "
                     "count), and the answer is exactly that difference.")
        return note
    return None


def item_for_grading(c: dict, corpus, lang_file: str = "in_lang.md", extra: dict | None = None) -> dict:
    docs = []
    for f in c["facts"]:
        d = corpus[f["doc_id"]]
        docs.append({"url": d.get("url"), "lang": d.get("lang"), "title": d.get("title"),
                     "evidence": f.get("quote"), "text": excerpt(d["text"], f.get("quote"), GRADING_WIDTH,
                                                                 GRADING_LEAD)})
    item = {"question": c["question"], "lang": c["lang"], "tier": c["tier"], "op": c["op"],
            "answer": c["answer"], "aliases": c.get("aliases", []),
            "facts": [{"sub_question": f["sub_question"], "answer": f["answer"], "url": f.get("url")}
                      for f in c["facts"]],
            "hidden_names": c.get("hidden_names", []), "docs": docs}
    note = structure_note(c)
    if note:
        item["structure_note"] = note
    if extra:
        item.update(extra)
    return item


_ID_RE = re.compile(r"^\s*((?:IN|OUT|H\d)-\d+)\b", re.I)
_VERDICT_RE = re.compile(r"^\s*(PASS|FAIL|N/?A)\b", re.I)


def _verdict_of(v) -> str | None:
    m = _VERDICT_RE.match(str(v)) if isinstance(v, str) else None
    return {"NA": "N/A"}.get(m.group(1).upper().replace("/", ""), m.group(1).upper()) if m else None


def parse_criteria(p) -> list[dict]:
    """Criteria items from the grader's JSON, robust to corrupted keys (without reasoning the model sometimes
    writes e.g. {"Include": "OUT-1", ..., "As": "PASS"}): the id is the value that looks like an item id,
    the verdict the value that is PASS/FAIL/N/A."""
    if not isinstance(p, dict):
        return []
    raw = p.get("items", p)
    out = []
    if isinstance(raw, dict):  # {"IN-1": {...} | "PASS ..."}
        raw = [dict(v, id=k) if isinstance(v, dict) else {"id": k, "verdict": v} for k, v in raw.items()
               if _ID_RE.match(str(k))]
    for it in raw if isinstance(raw, list) else []:
        if not isinstance(it, dict):
            continue
        iid = next((_ID_RE.match(v).group(1).upper() for v in [it.get("id")] + list(it.values())
                    if isinstance(v, str) and _ID_RE.match(v)), None)
        ver = _verdict_of(it.get("verdict")) or next((_verdict_of(v) for v in reversed(list(it.values()))
                                                      if _verdict_of(v)), None)
        if iid and ver:
            out.append({"id": iid, "verdict": ver, "quote": it.get("quote"), "reason": it.get("reason")})
    return out


def grade(item: dict, lang_file: str, tier: str, tag: str) -> tuple[bool, dict]:
    expected = set(criteria_ids(lang_file)) | set(criteria_ids({"T1": "1_hop.md", "T2": "2_hop.md",
                                                                "T3": "3_hop.md"}[tier]))
    r = llm.chat(VERIFY_MODEL, [{"role": "user", "content": criteria_prompt(item, lang_file, tier)}],
                 max_tokens=6000, json=True, tag=tag,
                 validate=lambda p: expected <= {x["id"] for x in parse_criteria(p)})
    p = r.get("parsed")
    p = p if isinstance(p, dict) else {}
    items = parse_criteria(p)
    fails = [it for it in items if it["verdict"] == "FAIL"]
    got = {it["id"] for it in items}
    overall = str(p.get("verdict", "")).upper()
    passed = not fails and overall != "FAIL" and expected <= got
    info = {"verdict": "PASS" if passed else "FAIL", "fails": [{"id": f.get("id"), "reason": f.get("reason"),
                                                                 "quote": f.get("quote")} for f in fails],
            "missing_items": sorted(expected - got), "model_returned": r["model_returned"], "items": items,
            "resamples": r.get("resamples", 0)}
    return passed, info


def step4(c: dict, path: dict, corpus, names) -> tuple[list[str], dict]:
    fails, uinfo = uniqueness(c, path, corpus, names)
    info = {"uniqueness": uinfo}
    if fails:
        return fails, info
    ok, ginfo = grade(item_for_grading(c, corpus), "in_lang.md", c["tier"], "s4.criteria")
    info["criteria"] = ginfo
    if not ok:
        ids = [str(f.get("id")) for f in ginfo["fails"]] or ["missing_items" if ginfo["missing_items"] else "overall"]
        return [f"criteria_fail({','.join(ids)})"], info
    return [], info


# ====================================================================== driver
def main(argv=None):
    ap = scale_parser("S4: filter candidates")
    args = ap.parse_args(argv)
    with stage_run(args.scale, "s4", args.max_usd) as run:
        return _main(args, run)


def _main(args, run):
    d, corpus, names = load_inputs(args.scale)
    cands = read_jsonl(d / "candidates.jsonl")
    if args.limit:
        cands = cands[:args.limit]
    paths = {p["path_id"]: p for p in read_jsonl(d / "paths.jsonl")}
    rejected, funnel = [], defaultdict(Counter)

    def cell(c):
        return f"{c['lang']}-{c['tier']}"

    def reject(c, step, reasons, info):
        rejected.append({**c, "rejected_at": {"step": step, "name": STEP_NAMES[step]}, "reasons": reasons,
                         "checks": {**c.get("checks", {}), f"step{step}": info}})

    # paths that S2 flagged after the fact (s2_recheck.jsonl: stricter fact check) are dropped before any
    # paid step and kept out of the funnel
    recheck = {r["path_id"]: r for r in read_jsonl(d / "s2_recheck.jsonl")} if (d / "s2_recheck.jsonl").exists() else {}
    keep = []
    for c in cands:
        c["tier_original"] = c["tier"]
        rc = recheck.get(c["path_id"])
        if rc is not None and not rc.get("ok", True):
            c.setdefault("checks", {})
            reject(c, 0, ["s2_recheck"], {"failed_hops": rc.get("failed_hops")})
            funnel[f"{c['lang']}-{c['tier']}"]["dropped_s2_recheck"] += 1
            continue
        keep.append(c)
        funnel[f"{c['lang']}-{c['tier']}"]["candidates"] += 1
    if recheck:
        log("s4", f"s2_recheck: dropped {len(cands) - len(keep)} candidates of flagged paths")
    cands_all, cands = cands, keep

    # step 1
    alive = []
    for c in cands:
        try:
            fails, info = step1(c, corpus, names)
        except Exception as e:  # a malformed candidate must not stop the stage
            fails, info = [f"step1_error: {type(e).__name__}: {str(e)[:120]}"], {"repairs": []}
        c["checks"] = {"step1": info}
        if fails:
            reject(c, 1, fails, info)
        else:
            alive.append(c)
            funnel[cell(c)]["step1"] += 1
    log("s4", f"step1 programmatic: {len(alive)}/{len(cands)} pass")

    # step 2 (flash closed-book)
    res = llm.pmap(lambda c: closed_book(c, names, CB_MODEL, tag="s4.closed_book_flash"), alive, desc="s4 closed-book")
    nxt = []
    for c, r in zip(alive, res):
        if isinstance(r, Exception):
            reject(c, 2, [f"llm_error: {r}"], {})
            continue
        c["checks"]["closed_book_flash"] = r
        if r["correct"] >= 2:
            reject(c, 2, [f"closed_book_flash({r['correct']}/{r['n']})"], r)
        else:
            nxt.append(c)
            funnel[cell(c)]["step2"] += 1
    alive = nxt
    log("s4", f"step2 closed-book: {len(alive)} pass")

    # step 3 (grounded + leave-one-out)
    res = llm.pmap(lambda c: step3(c, corpus, names), alive, desc="s4 grounded")
    nxt = []
    for c, r in zip(alive, res):
        if isinstance(r, Exception):
            reject(c, 3, [f"llm_error: {r}"], {})
            continue
        fails, info = r
        c["checks"]["step3"] = info
        if fails == ["demote_T3_to_T2"]:
            c = demote(c, info["demote_drop"])
            fails = []
        if fails:
            reject(c, 3, fails, info)
        else:
            nxt.append(c)
            funnel[f"{c['lang']}-{c['tier_original']}"]["step3"] += 1
    alive = nxt
    log("s4", f"step3 grounded/LOO: {len(alive)} pass "
              f"({sum(1 for c in alive if c.get('demoted_from'))} demoted T3->T2)")

    # step 4 (uniqueness + criteria)
    res = llm.pmap(lambda c: step4(c, paths[c["path_id"]], corpus, names), alive, desc="s4 unique+criteria")
    verified = []
    for c, r in zip(alive, res):
        if isinstance(r, Exception):
            reject(c, 4, [f"llm_error: {r}"], {})
            continue
        fails, info = r
        c["checks"]["step4"] = info
        if fails:
            reject(c, 4, fails, info)
        else:
            verified.append(c)
            funnel[f"{c['lang']}-{c['tier_original']}"]["step4"] += 1
    log("s4", f"step4 uniqueness+criteria: {len(verified)} pass")

    # pro closed-book flag (3 samples, no early stop) for verified items
    res = llm.pmap(lambda c: closed_book(c, names, VERIFY_MODEL, early_stop=False, tag="s4.closed_book_pro"), verified,
                   desc="s4 closed-book pro")
    for c, r in zip(verified, res):
        c["checks"]["closed_book_pro"] = None if isinstance(r, Exception) else r
    write_jsonl(d / "verified.jsonl", verified)
    write_jsonl(d / "rejected.jsonl", rejected)

    # report
    reasons = defaultdict(Counter)
    for r in rejected:
        for x in r["reasons"]:
            reasons[f"step{r['rejected_at']['step']}"][re.sub(r"\(.*", "", x)] += 1
    tot = Counter()
    for v in funnel.values():
        tot.update(v)
    rates = {}
    prev = "candidates"
    for s in ("step1", "step2", "step3", "step4"):
        rates[s] = round(tot[s] / tot[prev], 3) if tot[prev] else None
        prev = s
    rep = {"scale": args.scale, "funnel_total": dict(tot), "pass_rate_per_step": rates,
           "dropped_s2_recheck": len(cands_all) - len(cands),
           "funnel_per_cell": {k: dict(v) for k, v in sorted(funnel.items())},
           "reject_reasons": {k: dict(v.most_common()) for k, v in reasons.items()},
           "demoted_T3_to_T2": sum(1 for c in verified if c.get("demoted_from")),
           "pro_closed_book_rate_mean": round(sum((c["checks"].get("closed_book_pro") or {}).get("rate", 0)
                                                  for c in verified) / max(1, len(verified)), 3),
           "llm": llm.stats_summary()}
    run.items, run.survivors = len(cands_all), len(verified)
    run.item_label, run.survivor_label = "candidates", "verified items"
    write_report(d, "s4", rep)
    log("s4", f"verified={len(verified)} rejected={len(rejected)} rates={rates}")
    return rep


if __name__ == "__main__":
    from .usage import cli
    cli(main)
