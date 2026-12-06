"""Scores for comparing recognisers on the command corpus.

Hinglish has no fixed spelling and a Hindi recogniser writes Devanagari, so both sides are
folded to a loose Roman spelling first ("paani", "pani" and "पानी" all become "pani"), and
words that are nearly the same count as a match.
"""

from difflib import SequenceMatcher
import re

from .translit import to_roman

SIMILAR = 0.7


def fold_word(w):
    w = w.lower()
    for a, b in (('aa', 'a'), ('ee', 'i'), ('ii', 'i'), ('oo', 'u'), ('uu', 'u'), ('ph', 'f'),
                 ('w', 'v'), ('z', 'j'), ('q', 'k'), ('x', 'ks'), ('ck', 'k'), ('ch', '\x01'),
                 ('c', 'k'), ('\x01', 'c')):
        w = w.replace(a, b)
    w = re.sub(r'([bkdgjptsr])h', r'\1', w)
    w = re.sub(r'(.)\1+', r'\1', w)
    return w


def words(text):
    text = to_roman(text).lower().replace('-', ' ')
    return [fold_word(w) for w in re.findall(r"[a-z0-9']+", text)]


def similar(a, b):
    return a == b or SequenceMatcher(None, a, b).ratio() >= SIMILAR


def word_errors(ref, hyp):
    """Edit distance in words, where near-identical words match. Returns (errors, ref_len)."""
    r, h = words(ref), words(hyp)
    prev = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        cur = [i] + [0] * len(h)
        for j, hw in enumerate(h, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (0 if similar(rw, hw) else 1))
        prev = cur
    return prev[-1], len(r)


def keyword_hits(keywords, hyp):
    """How many of the command's key words the recogniser got, near enough."""
    h = words(hyp)
    hits = 0
    for k in keywords:
        kw = words(k)
        if kw and all(any(similar(x, y) for y in h) for x in kw):
            hits += 1
    return hits
