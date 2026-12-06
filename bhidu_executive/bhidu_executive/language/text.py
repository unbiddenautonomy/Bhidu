"""
Text clean-up before parsing: Devanagari to Roman, lower case, tokens, spelling folding.

Hinglish has no fixed spelling: "paani", "pani" and "पानी" are one word. Every token is
folded to a key (fold) and the lexicon's phrases are folded the same way, so matching
compares keys, never raw spellings.
"""
import re
import unicodedata

# Devanagari consonants, with the vowel they carry dropped.
_CONSONANTS = {
    'क': 'k', 'ख': 'kh', 'ग': 'g', 'घ': 'gh', 'ङ': 'n',
    'च': 'ch', 'छ': 'chh', 'ज': 'j', 'झ': 'jh', 'ञ': 'n',
    'ट': 't', 'ठ': 'th', 'ड': 'd', 'ढ': 'dh', 'ण': 'n',
    'त': 't', 'थ': 'th', 'द': 'd', 'ध': 'dh', 'न': 'n',
    'प': 'p', 'फ': 'ph', 'ब': 'b', 'भ': 'bh', 'म': 'm',
    'य': 'y', 'र': 'r', 'ल': 'l', 'व': 'v', 'श': 'sh', 'ष': 'sh', 'स': 's', 'ह': 'h',
    'क़': 'q', 'ख़': 'kh', 'ग़': 'g', 'ज़': 'z', 'ड़': 'd', 'ढ़': 'dh', 'फ़': 'f', 'य़': 'y',
}
# Letters with a nukta are kept as two code points, as NFC leaves them.
_CONSONANTS = {unicodedata.normalize('NFC', k): v for k, v in _CONSONANTS.items()}
_VOWELS = {
    'अ': 'a', 'आ': 'aa', 'इ': 'i', 'ई': 'ee', 'उ': 'u', 'ऊ': 'oo', 'ऋ': 'ri',
    'ए': 'e', 'ऐ': 'ai', 'ओ': 'o', 'औ': 'au', 'ऑ': 'o', 'ऍ': 'e',
}
_SIGNS = {
    'ा': 'aa', 'ि': 'i', 'ी': 'ee', 'ु': 'u', 'ू': 'oo', 'ृ': 'ri',
    'े': 'e', 'ै': 'ai', 'ो': 'o', 'ौ': 'au', 'ॉ': 'o', 'ॅ': 'e',
}
_NASALS = {'ं': 'n', 'ँ': 'n', 'ः': 'h'}
_VIRAMA = '्'
_NUKTA = '़'
_DIGITS = {chr(0x0966 + d): str(d) for d in range(10)}


def _is_devanagari(char):
    return 'ऀ' <= char <= 'ॿ'


def transliterate(text):
    """Write Devanagari in plain Roman, dropping the vowels Hindi leaves unsaid."""
    text = unicodedata.normalize('NFC', text)
    out, word = [], []   # word: segments [kind, text], kind C, V, or A (an unwritten a)
    i = 0
    while i < len(text):
        char = text[i]
        if char + _NUKTA in _CONSONANTS and text[i + 1:i + 2] == _NUKTA:
            char, i = char + _NUKTA, i + 1
        if char in _CONSONANTS:
            word.append(['C', _CONSONANTS[char]])
            follower = text[i + 1:i + 2]
            if follower in _SIGNS:
                word.append(['V', _SIGNS[follower]])
                i += 1
            elif follower == _VIRAMA:
                i += 1
            else:
                word.append(['A', 'a'])
        elif char in _VOWELS:
            word.append(['V', _VOWELS[char]])
        elif char in _NASALS:
            word.append(['N', _NASALS[char]])
        elif _is_devanagari(char) and char not in ('।', '॥') and char not in _DIGITS:
            pass  # virama, nukta and other signs on their own
        else:
            out.append(_spoken(word))
            word = []
            out.append(_DIGITS.get(char, '.' if char in ('।', '॥') else char))
        i += 1
    out.append(_spoken(word))
    return ''.join(out)


def _spoken(word):
    """Drop the unwritten a at the end of a word and between VC and CV ("kapade" -> "kapde")."""
    if word and word[-1][0] == 'A' and len(word) > 2:
        word = word[:-1]
    kept = []
    for n, (kind, letters) in enumerate(word):
        if kind == 'A' and 0 < n < len(word) - 2:
            before_vowel = len(kept) >= 2 and kept[-1][0] == 'C' and kept[-2][0] in 'VA'
            after = word[n + 1:n + 3]
            if before_vowel and [k for k, _ in after] in (['C', 'V'], ['C', 'A']):
                continue
        kept.append([kind, letters])
    return ''.join(letters for _, letters in kept)


def has_devanagari(text):
    return any(_is_devanagari(c) for c in text)


def tokens(text):
    """Return lower-case Roman words, with punctuation and Devanagari dealt with."""
    if has_devanagari(text):
        text = transliterate(text)
    text = unicodedata.normalize('NFKC', text).lower()
    text = text.replace("'s ", ' is ').replace('’s ', ' is ')
    text = re.sub(r"['’`]", '', text)
    text = re.sub(r'\b([a-z])\.([a-z])\.?', r'\1\2', text)  # a.c. -> ac
    text = re.sub(r'[^a-z0-9\s]', ' ', text)
    return text.split()


_FOLDS = (
    ('aa', 'a'), ('ee', 'i'), ('ii', 'i'), ('oo', 'u'), ('uu', 'u'), ('ou', 'u'),
    ('w', 'v'), ('z', 'j'), ('ph', 'f'), ('q', 'k'), ('ck', 'k'), ('x', 'ks'),
    ('chh', 'ch'), ('dh', 'd'), ('th', 't'), ('bh', 'b'), ('gh', 'g'),
)


def fold(word):
    """Return a spelling key for one word: pani = paani, chabi = chaabi, laao = lao."""
    key = word.lower()
    for old, new in _FOLDS:
        key = key.replace(old, new)
    key = re.sub(r'c(?!h)', 'k', key)
    key = re.sub(r'(.)\1+', r'\1', key)          # doubled letters
    if len(key) > 3:
        key = re.sub(r'(?<=[^aeiou])h$', '', key)  # final h after a consonant
        key = re.sub(r'(?<=[a-z]{3})e$', '', key)  # remote = remot, phone = phon
    return key


def fold_phrase(phrase):
    return tuple(fold(t) for t in tokens(phrase))
