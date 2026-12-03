"""Plain-code fuzzy matching of feature names. No AI involved.

Used wherever money or honesty is at stake, so we never take the model's word
for it: "is this already on file?", "which logged request does 'cancel the map
one' mean?", "is this name really one of the things we logged?".
"""
import re

# Words that carry no meaning about WHICH feature it is.
STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "for", "to", "in", "on", "with", "by", "my", "our",
    "your", "we", "i", "can", "could", "you", "please", "add", "adding", "want", "would",
    "like", "also", "some", "new", "feature", "features", "option", "app", "live", "support",
    "ability", "able", "be", "that", "this", "thing", "one", "get", "have", "need", "it",
    "is", "are", "do", "so", "just", "really", "maybe", "version", "page", "screen",
}

# Different words people use for the same idea, folded to one token.
SYNONYMS = {
    "gps": "tracking", "track": "tracking", "tracker": "tracking", "map": "tracking",
    "location": "tracking", "locate": "tracking",
    "notification": "notify", "notifications": "notify", "alert": "notify", "push": "notify",
    "reward": "loyalty", "rewards": "loyalty", "point": "loyalty", "points": "loyalty",
    "ios": "native", "android": "native", "iphone": "native", "mobile": "native",
    "language": "multilanguage", "languages": "multilanguage", "multi": "multilanguage",
    "translation": "multilanguage", "translate": "multilanguage", "spanish": "multilanguage",
    "french": "multilanguage", "multilingual": "multilanguage",
    "pay": "payment", "payments": "payment", "card": "payment", "stripe": "payment",
    "checkout": "payment", "cart": "payment",
    "signin": "login", "sign": "login", "log": "login",
    "driver": "drivers", "courier": "drivers", "couriers": "drivers",
}


def tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    out = set()
    for w in words:
        w = SYNONYMS.get(w, w)
        if w in STOPWORDS:
            continue
        if len(w) > 3 and w.endswith("s") and w not in SYNONYMS.values():
            w = w[:-1]  # crude plural strip: "emails" -> "email"
        out.add(w)
    return out


def similarity(a: str, b: str) -> float:
    """Share of the SHORTER name's meaningful words found in the other (0..1)."""
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / min(len(ta), len(tb))


def best_match(name: str, candidates: list[str], threshold: float = 0.6) -> str | None:
    """Return the candidate most similar to `name`, or None if nothing clears
    the threshold."""
    scored = [(similarity(name, c), c) for c in candidates]
    scored = [s for s in scored if s[0] >= threshold]
    return max(scored)[1] if scored else None
