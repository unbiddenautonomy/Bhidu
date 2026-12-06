"""Devanagari to a plain Roman spelling, close to how Hinglish is typed ("paani laao").

Only for scoring recognisers and for logs: the command parser owns the real normaliser.
"""

import re

_CONS = {
    'क': 'k', 'ख': 'kh', 'ग': 'g', 'घ': 'gh', 'ङ': 'n', 'च': 'ch', 'छ': 'chh', 'ज': 'j',
    'झ': 'jh', 'ञ': 'n', 'ट': 't', 'ठ': 'th', 'ड': 'd', 'ढ': 'dh', 'ण': 'n', 'त': 't',
    'थ': 'th', 'द': 'd', 'ध': 'dh', 'न': 'n', 'प': 'p', 'फ': 'ph', 'ब': 'b', 'भ': 'bh',
    'म': 'm', 'य': 'y', 'र': 'r', 'ल': 'l', 'व': 'v', 'श': 'sh', 'ष': 'sh', 'स': 's',
    'ह': 'h', 'ळ': 'l',
    'क़': 'q', 'ख़': 'kh', 'ग़': 'g', 'ज़': 'z', 'ड़': 'd',
    'ढ़': 'dh', 'फ़': 'f', 'य़': 'y',
}
_NUKTA = {'क': 'q', 'ख': 'kh', 'ग': 'g', 'ज': 'z', 'ड': 'd', 'ढ': 'dh', 'फ': 'f', 'य': 'y'}
_VOWELS = {
    'अ': 'a', 'आ': 'aa', 'इ': 'i', 'ई': 'ee', 'उ': 'u', 'ऊ': 'oo', 'ऋ': 'ri', 'ए': 'e',
    'ऐ': 'ai', 'ओ': 'o', 'औ': 'au', 'ऑ': 'o', 'ऍ': 'e',
}
_MATRAS = {
    'ा': 'aa', 'ि': 'i', 'ी': 'ee', 'ु': 'u', 'ू': 'oo', 'ृ': 'ri', 'े': 'e', 'ै': 'ai',
    'ो': 'o', 'ौ': 'au', 'ॉ': 'o', 'ॅ': 'e',
}
_VIRAMA, _NUKTA_SIGN = '्', '़'
_NASAL = {'ं': 'n', 'ँ': 'n', 'ः': 'h'}
_DIGITS = {chr(0x966 + i): str(i) for i in range(10)}


def has_devanagari(text):
    return any('ऀ' <= c <= 'ॿ' for c in text)


def _word(word):
    # Units: [consonant, vowel] where vowel None means the inherent 'a', '' means none.
    units = []
    for c in word:
        if c in _CONS:
            units.append([_CONS[c], None])
        elif c == _NUKTA_SIGN and units:
            base = [k for k, v in _CONS.items() if v == units[-1][0]]
            if base and base[0] in _NUKTA:
                units[-1][0] = _NUKTA[base[0]]
        elif c in _MATRAS and units:
            units[-1][1] = _MATRAS[c]
        elif c == _VIRAMA and units:
            units[-1][1] = ''
        elif c in _VOWELS:
            units.append(['', _VOWELS[c]])
        elif c in _NASAL:
            units.append([_NASAL[c], ''])
        elif c in _DIGITS:
            units.append([_DIGITS[c], ''])
        elif c not in '‌‍':
            units.append([c, ''])
    # Schwa deletion: drop the final inherent 'a', and a medial one between a vowel and a
    # consonant that carries its own vowel (kapade -> kapde, but kar stays kar).
    n = len(units)
    if n > 1 and units[-1][1] is None:
        units[-1][1] = ''
    for i in range(1, n - 1):
        prev, cur, nxt = units[i - 1], units[i], units[i + 1]
        if (cur[1] is None and cur[0] and nxt[0] and nxt[1] not in ('',)
                and (prev[1] or prev[1] is None) and prev[0] not in _NASAL.values()):
            cur[1] = ''
    return ''.join(c + ('a' if v is None else v) for c, v in units)


def to_roman(text):
    """Roman spelling of any Devanagari in ``text``; other characters pass through."""
    if not has_devanagari(text):
        return text
    text = text.replace('।', '.')
    return re.sub(r'[ऀ-ॿ‌‍]+', lambda m: _word(m.group(0)), text)
