"""
app/live/sounds.py
───────────────────
Matching a name by how it sounds, across scripts.

Hindi speech-to-text writes names in Devanagari ("लोथल", "मोहनजोदड़ो"), while a
storyboard often has them only in English ("Lothal", "Mohenjo-daro"). Each word
is reduced to a sound key — mostly its consonants — so both spellings of the
same name give the same key.

This is for names and transliterated words. It does not translate: "तांबा" will
never match "copper"; those need Hindi words in the storyboard itself.
"""

from __future__ import annotations

import re
import unicodedata
from typing import NamedTuple

_CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ल": "l", "व": "v",
    "श": "sh", "ष": "sh", "स": "s", "ह": "h",
}
_NUKTA = {"ड": "r", "ढ": "rh", "ज": "z", "फ": "f", "क": "k", "ख": "kh", "ग": "g"}
_VOWELS = {"अ": "a", "आ": "a", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u", "ए": "e", "ऐ": "e", "ओ": "o", "औ": "o",
           "ऋ": "ri", "ऑ": "o", "ऍ": "e"}
_MATRAS = {"ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "े": "e", "ै": "e", "ो": "o", "ौ": "o",
           "ृ": "ri", "ॉ": "o", "ॅ": "e"}
_VIRAMA, _NUKTA_SIGN = "्", "़"
_NASAL = {"ं", "ँ"}

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_WORD = re.compile(r"[\wऀ-ॿ]+")


def has_devanagari(text: str) -> bool:
    return bool(_DEVANAGARI.search(text))


def romanize(word: str) -> str:
    """Devanagari word → rough Latin spelling (inherent 'a' kept inside the word, dropped at its end)."""
    chars = unicodedata.normalize("NFD", word)      # splits ड़ into ड + nukta
    out: list[str] = []
    pending_a = False                               # the last consonant still owes its inherent 'a'
    i = 0
    while i < len(chars):
        ch = chars[i]
        nxt = chars[i + 1] if i + 1 < len(chars) else ""
        if ch in _CONSONANTS:
            if pending_a:
                out.append("a")
            if nxt == _NUKTA_SIGN:
                out.append(_NUKTA.get(ch, _CONSONANTS[ch]))
                i += 1
            else:
                out.append(_CONSONANTS[ch])
            pending_a = True
        elif ch in _MATRAS:
            out.append(_MATRAS[ch]); pending_a = False
        elif ch == _VIRAMA:
            pending_a = False
        elif ch in _NASAL:
            if pending_a:
                out.append("a")
            out.append("n"); pending_a = False
        elif ch in _VOWELS:
            if pending_a:
                out.append("a")
            out.append(_VOWELS[ch]); pending_a = False
        elif ch.isascii() and ch.isalnum():
            out.append(ch.lower()); pending_a = False
        i += 1
    return "".join(out)                             # a trailing inherent 'a' is silent: not added


class Sound(NamedTuple):
    plain:  str      # normalised spelling, for short words
    bones:  str      # consonants only
    lead:   int      # consonants before the first vowel
    vowel:  str      # class of the first vowel: a (a/e), i, o (o/u), or ""
    beats:  int      # number of vowel groups


_DIGRAPHS = [("chh", "C"), ("ch", "C"), ("sh", "s"), ("kh", "k"), ("gh", "g"), ("th", "t"), ("dh", "d"),
             ("bh", "b"), ("ph", "f"), ("jh", "j"), ("rh", "r"), ("ck", "k")]
_VOWEL_CLASS = {"a": "a", "e": "a", "i": "i", "o": "o", "u": "o"}


def sound(word: str) -> Sound:
    """Sound key of one word (Latin or Devanagari)."""
    w = romanize(word) if has_devanagari(word) else word.lower()
    for a, b in _DIGRAPHS:
        w = w.replace(a, b)
    w = re.sub(r"c(?=[eiy])", "s", w).replace("c", "k").replace("C", "c")
    w = w.replace("z", "j").replace("w", "v").replace("q", "k").replace("x", "ks")
    w = re.sub(r"(.)\1+", r"\1", w)                                   # pp → p, aa → a
    plain = re.sub(r"(?<=[aeiou])y(?=[aeiou])", "", w)                # mesopotamiya → mesopotamia
    bones = re.sub(r"[aeiouy]", "", w)
    first = re.search(r"[aeiou]", w)
    return Sound(
        plain=plain, bones=bones,
        lead=len(re.match(r"[^aeiou]*", w).group(0)),
        vowel=_VOWEL_CLASS[first.group(0)] if first else "",
        beats=len(re.findall(r"[aeiouy]+", w)),
    )


def same_word(a: Sound, b: Sound, short_ok: bool = False) -> bool:
    """
    Do two sound keys name the same word? Short words must agree more closely
    than long ones. `short_ok`: the word is part of a longer name, so an exact
    short match ("shah") can be trusted.
    """
    if a.plain == b.plain:
        # "तीन" (three) is not "tin"; too short to trust by itself
        return len(a.plain) >= 4 or (short_ok and len(a.plain) >= 2)
    if a.bones != b.bones or any(ch.isdigit() for ch in a.bones):
        return False
    if len(a.bones) >= 4:
        return True
    if len(a.bones) == 3:
        return a.vowel == b.vowel and a.lead == b.lead and abs(a.beats - b.beats) <= 1
    return False


def words_with_ends(text: str) -> list[tuple[str, int]]:
    """[(word, end offset)] of a text."""
    return [(m.group(0), m.end()) for m in _WORD.finditer(text)]


def phrase_sounds(phrase: str) -> list[Sound]:
    return [sound(w) for w, _ in words_with_ends(phrase)]
