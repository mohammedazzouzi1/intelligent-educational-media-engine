"""Arabic normalization helpers for keyword and text matching."""

import re
import unicodedata

_DIAC = re.compile('[ؐ-ًؚ-ٰٟۖ-ۭ࣓-ࣿـ]')
_MAP = str.maketrans({'أ': '', 'إ': '', 'آ': '', 'ٱ': '', 'ا': '', 'ى': 'ي', 'ئ': 'ي', 'ؤ': 'و',
                      'ء': '', 'ة': 'ه', 'ک': 'ك', 'ی': 'ي'})
_NONLETTER = re.compile('[^ء-ي]')


def skeleton(text: str) -> str:
    t = unicodedata.normalize('NFC', text or '').replace('﻿', '')
    t = _DIAC.sub('', t).translate(_MAP)
    return _NONLETTER.sub('', t)


def words(text: str) -> list[str]:
    """Skeletonised words (empty ones dropped), for n-gram search."""
    return [w for w in (skeleton(x) for x in re.split(r'\s+', text or '')) if w]


def exact_form(text: str) -> str:
    """Keeps diacritics; only unifies tatweel, BOM, spaces and the two common dagger-alif encodings."""
    t = unicodedata.normalize('NFC', text or '').replace('﻿', '').replace('ـ', '')
    t = re.sub(r'[۪۟ۡ-ۭۖ-ٖۜ]', '', t)
    return re.sub(r'\s+', ' ', t).strip()


_ALIF = str.maketrans({'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ٱ': 'ا', 'ى': 'ي'})


def plain(text: str) -> str:
    """Readable normal form for keyword matching: no diacritics/tatweel, alif forms unified, single spaces."""
    t = _DIAC.sub('', unicodedata.normalize('NFC', text or '').replace('﻿', '')).translate(_ALIF)
    return re.sub(r'\s+', ' ', t).strip()
