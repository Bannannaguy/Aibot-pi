"""Memory storage, categorization, retrieval, and automatic saving.

Memories are stored across Nova v1.2.5's twenty categories and recalled with
fuzzy and synonym-aware keyword matching. User statements are normalized to a
consistent third-person ("User ...") perspective before they are saved.
"""

import datetime
import difflib
import json
import os
import re
import threading

from . import config, mood, ollama

MEMORY_FILE = config.MEMORY_FILE

# The web server runs requests in multiple threads, so a lock protects the
# in-memory list while it is being read or changed.
_lock = threading.Lock()
_memories = []  # list of {"text", "category", "created"} dictionaries

# Users, the model, and the JSON file may use slightly different names for the
# same category. These aliases let the rest of the code expect one fixed key.
_CATEGORY_ALIASES = {
    "short_term": "short_term",
    "shortterm": "short_term",
    "short": "short_term",
    "short-term": "short_term",
    "temporary": "short_term",
    "temp": "short_term",
    "current": "short_term",
    "personal": "personal",
    "profile": "personal",
    "identity": "personal",
    "about": "personal",
    "preferences": "preferences",
    "preference": "preferences",
    "prefs": "preferences",
    "pref": "preferences",
    "likes": "preferences",
    "dislikes": "preferences",
    "favorites": "preferences",
    "favourites": "preferences",
    "routine": "routine",
    "routines": "routine",
    "habits": "routine",
    "habit": "routine",
    "schedule": "routine",
    "schedules": "routine",
    "projects": "projects",
    "project": "projects",
    "builds": "projects",
    "work": "work",
    "job": "work",
    "jobs": "work",
    "career": "work",
    "profession": "work",
    "workplace": "work",
    "education": "education",
    "school": "education",
    "study": "education",
    "studies": "education",
    "learning": "education",
    "family": "family",
    "families": "family",
    "relatives": "family",
    "relationships": "relationships",
    "relationship": "relationships",
    "social": "relationships",
    "friends": "relationships",
    "pets": "pets",
    "pet": "pets",
    "animals": "pets",
    "animal": "pets",
    "health": "health",
    "medical": "health",
    "wellness": "health",
    "healthcare": "health",
    "location": "location",
    "locations": "location",
    "place": "location",
    "places": "location",
    "address": "location",
    "where": "location",
    "hobbies": "hobbies",
    "hobby": "hobbies",
    "interests": "hobbies",
    "interest": "hobbies",
    "pastimes": "hobbies",
    "goals": "goals",
    "goal": "goals",
    "plans": "goals",
    "aspirations": "goals",
    "skills": "skills",
    "skill": "skills",
    "abilities": "skills",
    "ability": "skills",
    "talents": "skills",
    "technology": "technology",
    "tech": "technology",
    "software": "technology",
    "computing": "technology",
    "it": "technology",
    "devices": "devices",
    "device": "devices",
    "gadgets": "devices",
    "gadget": "devices",
    "hardware": "devices",
    "equipment": "devices",
    "possessions": "possessions",
    "possession": "possessions",
    "belongings": "possessions",
    "items": "possessions",
    "things": "possessions",
    "important_dates": "important_dates",
    "important dates": "important_dates",
    "important-date": "important_dates",
    "dates": "important_dates",
    "date": "important_dates",
    "events": "important_dates",
    "anniversaries": "important_dates",
    "birthdays": "important_dates",
    "general": "general",
    "other": "general",
    "misc": "general",
    "miscellaneous": "general",
    "unknown": "general",
}


def _now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def normalize_category(value):
    """Turn variants like 'Short-Term' or 'prefs' into a standard key."""
    if value is None:
        return None
    # re.sub replaces whitespace/hyphens with "_", so "short term" matches
    # the "short_term" key used everywhere else.
    key = re.sub(r"[\s\-]+", "_", str(value).strip().strip("\"'").casefold())
    return _CATEGORY_ALIASES.get(key)


# ---- Nova-perspective normalization ----------------------------------------
# Memories are stored from the assistant's point of view: "I like espresso"
# becomes "User likes espresso". This keeps recall and prompt injection clear
# no matter who wrote the original phrase.

_IRREGULAR_VERBS = {
    "am": "is",
    "is": "is",
    "are": "are",
    "was": "was",
    "were": "were",
    "have": "has",
    "has": "has",
    "had": "had",
    "do": "does",
    "does": "does",
    "did": "did",
    "go": "goes",
    "be": "is",
    "will": "will",
    "would": "would",
    "can": "can",
    "could": "could",
    "should": "should",
    "may": "may",
    "might": "might",
    "must": "must",
}

_ADVERB_RE = r"(?:really|also|usually|often|always|sometimes|still|just|never|actually|mostly|probably)"


def _third_person(verb):
    """Return the simple present third-person form of an English verb."""
    word = verb.casefold()
    if word in _IRREGULAR_VERBS:
        return _IRREGULAR_VERBS[word]
    if word.endswith(("s", "sh", "ch", "x", "z", "o")):
        return verb + "es"
    if len(verb) > 1 and verb.endswith("y") and verb[-2] not in "aeiou":
        return verb[:-1] + "ies"
    return verb + "s"


def normalize_memory_text(text):
    """Normalize a memory to third person ("User ...") and tidy whitespace."""
    text = " ".join(str(text).split()).strip().strip("\"'").strip()
    if not text:
        return ""

    # Contractions and negations first, so the generic verb helper sees the
    # expanded words. Both straight and curly apostrophes are accepted.
    replacements = [
        (r"\bI['’]m\b", "User is"),
        (r"\bI['’]ve\b", "User has"),
        (r"\bI['’]ll\b", "User will"),
        (r"\bI['’]d\b", "User would"),
        (r"\bI\s+don['’]?t\b", "User does not"),
        (r"\bI\s+can['’]?t\b", "User cannot"),
        (r"\bI\s+won['’]?t\b", "User will not"),
        (r"\bI\s+isn['’]?t\b", "User is not"),
    ]
    for pattern, replacement in replacements:
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)

    # "I <adverb?> <verb>" -> "User <adverb?> <third-person verb>".
    verb_re = re.compile(
        r"\bI\s+((?:" + _ADVERB_RE + r")\s+)?([A-Za-z]+)\b", re.IGNORECASE
    )

    def _verb_repl(match):
        adverb = match.group(1) or ""
        verb = match.group(2)
        # Leave a word that is already part of "User ..." alone.
        if verb.casefold() in {"user", "users"}:
            return "User"
        return f"User {adverb}{_third_person(verb)}"

    text = verb_re.sub(_verb_repl, text)

    # Possessives and object pronouns. Order matters: myself before my.
    text = re.sub(r"\bmyself\b", "the user", text, flags=re.IGNORECASE)
    text = re.sub(r"\bmine\b", "User's", text, flags=re.IGNORECASE)
    text = re.sub(r"\bmy\b", "User's", text, flags=re.IGNORECASE)
    text = re.sub(r"\bme\b", "the user", text, flags=re.IGNORECASE)
    # A lone remaining "I" (for example in a list) becomes User.
    text = re.sub(r"\bI\b", "User", text)

    # After an "I ..." clause, "my" reads more naturally as "their"
    # ("I love my laptop" -> "User loves their laptop").
    while True:
        updated = re.sub(r"(User\b[^.!?]*?)\bUser's\b", r"\1their", text, count=1)
        if updated == text:
            break
        text = updated

    # Tidy double spaces and stray possessive casing like "User's".
    text = " ".join(text.split())
    return text[: config.MEMORY_MAX_CHARS].rstrip()


# Keep a short alias for callers/tests that use the Nova name.
normalize_perspective = normalize_memory_text


# ---- Category evidence rules ------------------------------------------------
# Each category has weighted keyword evidence. A category wins only when it has
# at least one clear signal; otherwise the memory falls back to "general".
# Weights are deliberately small so specific content words (e.g. "dog",
# "birthday", "employer") beat generic verbs like "like" or "work".
_CATEGORY_EVIDENCE = {
    "short_term": [
        (r"\b(today|tonight|tomorrow|right now|currently|this week|this weekend)\b", 3),
        (
            r"\b(remind|reminder|todo|to-do|working on|need to|plan to|planning to|"
            r"going to|about to|this morning|this afternoon|this evening)\b",
            2,
        ),
        (
            r"^\s*(?:hi|hello|hey|howdy|yo|good morning|good afternoon|"
            r"good evening|good night|bye|goodbye|thanks|thank you|thx|cheers)\b",
            3,
        ),
    ],
    "personal": [
        (r"\b(name is|age|years old|born|birthplace|pronouns?|nickname)\b", 3),
        (r"\b(named|called)\b", 1),
        (r"\b(?:i am|i'm|user is)\s+(?:a|an)\s+\w+", 1),
    ],
    "preferences": [
        (
            r"\b(like|likes|love|loves|hate|hates|dislike|dislikes|enjoy|enjoys|"
            r"rather|allergic)\b",
            1,
        ),
        (r"\b(favorite|favourite|prefer|prefers|preference|preferences)\b", 2),
    ],
    "routine": [
        (
            r"\b(every|each day|each morning|each evening|daily|weekly|monthly|"
            r"usually|always|routine|schedule|habit)\b",
            2,
        ),
        (
            r"\b(mornings?|evenings?|afternoons?|nights?|weekends?|mondays?|"
            r"tuesdays?|wednesdays?|thursdays?|fridays?|saturdays?|sundays?)\b",
            1,
        ),
    ],
    "projects": [
        (r"\b(project|projects|prototype|build|builds|building)\b", 2),
        (r"\b(developing|designing|creating|making|fabricating|coding)\b", 1),
    ],
    "work": [
        (
            r"\b(job|career|profession|employer|boss|coworker|colleague|office|"
            r"workplace|work at|works at|work for|works for|shift|client|company|"
            r"business|freelance|salary|retired|unemployed)\b",
            3,
        ),
        (r"\b(work|works|working)\b", 1),
    ],
    "education": [
        (
            r"\b(school|college|university|student|degree|major|class|course|"
            r"studying|study|studies|exam|homework|teacher|professor|graduate|"
            r"semester|lesson|tuition)\b",
            2,
        ),
    ],
    "family": [
        (
            r"\b(mom|mother|dad|father|parents?|brother|sister|sibling|son|"
            r"daughter|kid|kids|child|children|wife|husband|spouse|family|aunt|"
            r"uncle|cousin|grandma|grandmother|grandpa|grandfather|nephew|niece)\b",
            2,
        ),
    ],
    "relationships": [
        (
            r"\b(girlfriend|boyfriend|partner|best friend|friends?|married|"
            r"dating|fiance|fiancee|engaged|roommate|neighbor|relationship|"
            r"ex-wife|ex-husband)\b",
            2,
        ),
    ],
    "pets": [
        (
            r"\b(dog|dogs|puppy|puppies|cat|cats|kitten|kittens|pet|pets|bird|"
            r"parrot|fish|aquarium|hamster|rabbit|bunny|horse|turtle|lizard|"
            r"snake|guinea pig)\b",
            2,
        ),
    ],
    "health": [
        (
            r"\b(doctor|physician|nurse|hospital|clinic|medication|medicine|pills?"
            r"|meds|diagnosis|therapy|therapist|allergy|allergic|asthma|diabetes|"
            r"pain|migraine|illness|disease|symptom|symptoms|surgery|prescription|"
            r"mental health|anxiety|depression|diet|weight|vitamin)\b",
            2,
        ),
        (r"\b(sick|unwell|injured|recovering)\b", 1),
    ],
    "location": [
        (r"\b(live|lives|living)\s+(?:in|at|near)\b", 3),
        (r"\b(moved to|lives at|located in|based in|hometown)\b", 3),
        (
            r"\b(address|city|town|country|state|zip|postal code|timezone|"
            r"neighborhood|apartment|house)\b",
            2,
        ),
        (r"\b(home|town)\b", 1),
    ],
    "hobbies": [
        (
            r"\b(hobby|hobbies|reading|hiking|fishing|painting|cooking|baking|"
            r"gardening|photography|gaming|video games|guitar|piano|drums|chess|"
            r"woodworking|knitting|sewing|cycling|running|swimming|travel|"
            r"traveling|sports|soccer|basketball|football|baseball|camping|"
            r"astronomy|3d printing|electronics)\b",
            2,
        ),
    ],
    "goals": [
        (r"\b(goal|goals|aspiration|aspirations|dream|dreams)\b", 3),
        (r"\b(hope to|someday|in the future|intend to|aim to|aiming to|working toward)\b", 2),
        (r"\b(want to|saving up|save up|planning for)\b", 1),
    ],
    "skills": [
        (
            r"\b(skill|skills|talent|fluent|proficient|proficiency|expert|"
            r"good at|great at|know how to|can code|can speak|experienced in|"
            r"certified)\b",
            2,
        ),
    ],
    "technology": [
        (
            r"\b(technology|tech|software|programming|program|python|javascript|"
            r"typescript|java|c\+\+|linux|unix|artificial intelligence|machine "
            r"learning|\bai\b|code|coding|app|application|api|database|server|"
            r"network|internet|web|website|cloud|raspberry pi|arduino|docker|git|"
            r"algorithm)\b",
            2,
        ),
    ],
    "devices": [
        (
            r"\b(phone|smartphone|iphone|android|laptop|desktop|computer|pc|"
            r"tablet|ipad|camera|printer|scanner|microphone|headphones|headset|"
            r"monitor|keyboard|mouse|drone|robot|smartwatch|device|devices|gadget|"
            r"gadgets|console|playstation|xbox|nintendo)\b",
            2,
        ),
    ],
    "possessions": [
        (
            r"\b(own|owns|owned|possess|possesses|possession|possessions|"
            r"belongings|belongs to|bought|purchased|car|truck|motorcycle|bike|"
            r"bicycle|tool|tools|toolbox|collection|collects|jewelry|furniture|"
            r"equipment|keepsake)\b",
            2,
        ),
    ],
    "important_dates": [
        (
            r"\b(birthday|bday|anniversary|wedding|date of birth|graduation|"
            r"important date|important dates|due date)\b",
            3,
        ),
        (
            r"\b(?:january|february|march|april|may|june|july|august|september|"
            r"october|november|december)\s+\d{1,2}(?:st|nd|rd|th)?\b",
            2,
        ),
        (r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b", 1),
    ],
}

# Compiled once at import time. Using a separate priority list breaks ties in
# favour of specific content categories over broad ones.
_COMPILED_EVIDENCE = {
    category: [
        (re.compile(pattern, re.IGNORECASE), weight)
        for pattern, weight in rules
    ]
    for category, rules in _CATEGORY_EVIDENCE.items()
}
_CATEGORY_PRIORITY = (
    "important_dates",
    "pets",
    "family",
    "relationships",
    "work",
    "education",
    "projects",
    "skills",
    "health",
    "location",
    "devices",
    "possessions",
    "technology",
    "hobbies",
    "goals",
    "routine",
    "preferences",
    "short_term",
    "personal",
    "general",
)


def _write_memories(memories):
    """Write memories to disk via a temp file so the JSON cannot be corrupted."""
    try:
        MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = MEMORY_FILE.with_name(MEMORY_FILE.name + ".tmp")
        tmp.write_text(
            json.dumps({"memories": memories}, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        # Atomic rename: readers see either the old complete file or the new
        # complete file, never a partially written one.
        os.replace(tmp, MEMORY_FILE)
    except OSError as exc:
        print(f"Warning: could not save memories: {exc}")


def _trim_short_term(memories):
    """Keep only the newest MAX_SHORT_TERM_MEMORIES short-term entries.

    Other categories are never trimmed here. The list is stored oldest-first,
    so the oldest short-term indexes are removed first.
    """
    short_indices = [
        i for i, m in enumerate(memories) if m.get("category") == "short_term"
    ]
    overflow = len(short_indices) - config.MAX_SHORT_TERM_MEMORIES
    if overflow <= 0:
        return list(memories), []
    drop = set(short_indices[:overflow])
    kept = []
    removed = []
    for i, memory in enumerate(memories):
        if i in drop:
            removed.append(memory)
        else:
            kept.append(memory)
    return kept, removed


def load_memories():
    """Read Code/memories.json into memory, migrating old formats if needed."""
    memories = []
    try:
        raw = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
        # Current format is {"memories": [...]}; a bare list is also accepted.
        items = raw.get("memories", []) if isinstance(raw, dict) else raw
        if isinstance(items, list):
            for item in items:
                # Older versions stored plain strings. Convert those to the
                # current dictionary format instead of crashing.
                if isinstance(item, str):
                    text, created, category = item, None, None
                elif isinstance(item, dict):
                    text = str(item.get("text", ""))
                    created = item.get("created")
                    category = normalize_category(item.get("category"))
                else:
                    continue
                text = normalize_memory_text(text)[: config.MEMORY_MAX_CHARS]
                if text:
                    memories.append(
                        {
                            "text": text,
                            "category": category or guess_memory_category(text),
                            "created": str(created) if created else _now_iso(),
                        }
                    )
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        print(f"Warning: could not read memories from {MEMORY_FILE}")
    memories, _ = _trim_short_term(memories)
    # 200-entry safety cap: never let the memory file grow without bound.
    with _lock:
        _memories[:] = memories[-config.MAX_MEMORIES :]
    return len(_memories)


def list_memories():
    with _lock:
        return [dict(m) for m in _memories]


def categories_payload():
    return [
        {"key": key, "label": config.MEMORY_CATEGORY_LABELS[key]}
        for key in config.MEMORY_CATEGORIES
    ]


def add_memory(text, category=None):
    """Add one memory, normalize perspective, skip duplicates, and cap size."""
    text = normalize_memory_text(text)
    if not text:
        return False
    text = text[: config.MEMORY_MAX_CHARS].rstrip()
    # If no category was supplied, guess one from category evidence.
    category = normalize_category(category) or guess_memory_category(text)
    key = text.casefold()  # case-insensitive duplicate check
    removed = []
    with _lock:
        if any(m["text"].casefold() == key for m in _memories):
            return False
        _memories.append(
            {"text": text, "category": category, "created": _now_iso()}
        )
        trimmed, removed = _trim_short_term(_memories)
        _memories[:] = trimmed[-config.MAX_MEMORIES :]
        _write_memories(_memories)
    print(f"Memory saved [{category}]: {text}")
    for old in removed:
        print(f"Short-term memory expired: {old['text']}")
    return True


def delete_memory(text):
    key = normalize_memory_text(text).casefold()
    if not key:
        return False
    with _lock:
        before = len(_memories)
        _memories[:] = [m for m in _memories if m["text"].casefold() != key]
        changed = len(_memories) != before
        if changed:
            _write_memories(_memories)
    return changed


# re.compile() builds a reusable pattern. The leading r means "raw string", so
# backslashes are passed to the regex engine instead of being escaped by Python.
# \b marks a word boundary, so "now" matches a whole word, not "know".
_ONE_TIME_RE = re.compile(
    r"\b(today|tonight|tomorrow|right now|currently|this week|this weekend|now)\b",
    re.IGNORECASE,
)
_RECURRING_RE = re.compile(
    r"\b(every|each day|daily|weekly|monthly|usually|always|routine|schedule|habit)\b",
    re.IGNORECASE,
)


def refine_memory_category(text, category):
    """Keep one-time 'today' tasks out of the routine category."""
    if (
        category == "routine"
        and _ONE_TIME_RE.search(str(text))
        and not _RECURRING_RE.search(str(text))
    ):
        return "short_term"
    return category


def category_evidence(text):
    """Return {category: score} for every category that has keyword evidence."""
    value = str(text).casefold()
    scores = {}
    for category, rules in _COMPILED_EVIDENCE.items():
        score = 0
        for pattern, weight in rules:
            # Count distinct matching cues in each rule so a sentence with two
            # strong signals ("building a robot prototype") scores above one
            # weak/incidental match. Identical repeats only count once.
            found = {match.group(0).strip() for match in pattern.finditer(value)}
            if found:
                score += weight * len(found)
        if score:
            scores[category] = score
    return scores


def resolve_memory_category(text, model_category=None):
    """Use strong keyword evidence first, then the model's category, then general."""
    guessed = guess_memory_category(text)
    if guessed != config.DEFAULT_MEMORY_CATEGORY:
        return refine_memory_category(text, guessed)
    category = normalize_category(model_category)
    if category:
        return refine_memory_category(text, category)
    return config.DEFAULT_MEMORY_CATEGORY


def guess_memory_category(text):
    """Pick the category with the strongest keyword evidence, else general."""
    scores = category_evidence(text)
    if not scores:
        return config.DEFAULT_MEMORY_CATEGORY
    # Highest score wins; _CATEGORY_PRIORITY (lower index = higher priority)
    # breaks ties in favour of specific categories.
    best = min(
        scores,
        key=lambda cat: (-scores[cat], _CATEGORY_PRIORITY.index(cat)),
    )
    return refine_memory_category(text, best)


def heuristic_memory_category(text):
    """Return a category when a message clearly contains a saveable fact."""
    if not str(text).strip() or str(text).rstrip().endswith("?"):
        return None
    category = guess_memory_category(text)
    return category if category != config.DEFAULT_MEMORY_CATEGORY else None


# ---- Fuzzy / synonym-aware recall ------------------------------------------
# Simple keyword matching plus synonym expansion and typo tolerance. Stopwords
# are common words like "the", "and", "please" that would match everything.
_WORD_RE = re.compile(r"[a-z0-9']+")
_STOPWORDS = frozenset(
    """
    a about after again all also am an and any are as at be because been before
    being but by can could did do does doing don't dont for from get got had has
    have having he her here hers him his how i if in into is it its just know
    like me more most my no nor not now of off on once only or other our out over
    own please really remember same she should so some such tell than that the
    their them then there these they this those through to too under until up
    very was we were what when where which while who whom why will with would yes
    you your yours
    """.split()
)

# Synonym groups: any two words in the same group are considered a recall
# match. Keep the first word in each row as the canonical form.
_SYNONYM_GROUPS = (
    ("dog", "puppy", "puppies", "hound", "canine"),
    ("cat", "kitten", "kittens", "feline"),
    ("pet", "animal"),
    ("car", "vehicle", "automobile", "truck", "suv"),
    ("bike", "bicycle", "cycle"),
    ("phone", "mobile", "cell", "cellphone", "smartphone"),
    ("laptop", "notebook", "computer", "pc", "desktop"),
    ("work", "job", "career", "employment", "profession", "occupation"),
    ("home", "house", "apartment", "flat", "residence", "hometown"),
    ("live", "reside", "dwell", "lives", "resides"),
    ("city", "town", "village", "municipality"),
    ("country", "nation"),
    ("like", "love", "enjoy", "adore", "prefer", "fond", "favorite", "favourite"),
    ("hate", "dislike", "detest", "loathe"),
    ("allergy", "allergic", "allergies"),
    ("medicine", "medication", "meds", "pills", "pill", "prescription"),
    ("doctor", "physician", "gp", "medic"),
    ("sick", "ill", "unwell", "disease", "illness"),
    ("mom", "mother", "mum", "mama"),
    ("dad", "father", "papa"),
    ("kid", "child", "children", "kids", "son", "daughter"),
    ("sibling", "brother", "sister", "relative", "relatives"),
    ("wife", "spouse", "husband", "partner"),
    ("friend", "buddy", "pal", "mate"),
    ("girlfriend", "boyfriend"),
    ("project", "build", "prototype", "creation"),
    ("goal", "aim", "target", "dream", "aspiration", "ambition"),
    ("hobby", "interest", "pastime", "activity"),
    ("skill", "talent", "ability", "strength"),
    ("technology", "tech", "software", "computing"),
    ("device", "gadget", "electronics", "hardware"),
    ("own", "owns", "possess", "possesses", "have", "has", "bought", "purchased"),
    ("name", "named", "called", "call"),
    ("birthday", "bday", "dob"),
    ("anniversary", "anniversaries"),
    ("study", "learn", "studying", "learning"),
    ("school", "college", "university", "academy"),
    ("teacher", "professor", "instructor", "tutor"),
    ("code", "coding", "programming", "program", "develop"),
    ("read", "reading", "books"),
    ("music", "songs", "song"),
    ("game", "gaming", "games"),
    ("travel", "traveling", "travelling", "trip", "vacation"),
    ("guitar", "instrument"),
    ("tool", "tools", "equipment"),
    ("important", "special", "key"),
    ("date", "day"),
    ("remember", "recall", "know"),
)
# Build connected components so overlapping synonym groups always map to the
# same canonical word (for example work/job/career/employment).
_SYNONYM_ADJ = {}
for _group in _SYNONYM_GROUPS:
    for _word in _group:
        _SYNONYM_ADJ.setdefault(_word, set()).update(_group)
_SYNONYM_MAP = {}
for _word in _SYNONYM_ADJ:
    if _word in _SYNONYM_MAP:
        continue
    _seen = set()
    _stack = [_word]
    while _stack:
        _current = _stack.pop()
        if _current in _seen:
            continue
        _seen.add(_current)
        _stack.extend(_SYNONYM_ADJ.get(_current, ()))
    _canonical = min(_seen)
    for _item in _seen:
        _SYNONYM_MAP[_item] = _canonical


def _keywords(text):
    """Turn text into a set of useful lowercase words for overlap matching."""
    words = set()
    for raw in _WORD_RE.findall(str(text).lower()):
        word = raw.replace("'s", "").strip("'")
        if len(word) < 3 or word in _STOPWORDS:
            continue
        # Very simple plural handling: "dogs" -> "dog", "babies" -> "baby".
        if len(word) > 4 and word.endswith("ies"):
            word = word[:-3] + "y"
        elif len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        words.add(word)
    return words


def _canonical_keywords(text):
    """Return canonical keywords, expanding known synonyms."""
    result = set()
    for word in _keywords(text):
        result.add(_SYNONYM_MAP.get(word, word))
    return result


def _edit_distance_at_most_one(a, b):
    """Small O(n) check for a single insertion/deletion/substitution."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = j = 0
    edited = False
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i += 1
            j += 1
            continue
        if edited:
            return False
        edited = True
        if len(a) == len(b):
            i += 1
            j += 1
        else:
            j += 1
    return True


def _fuzzy_equal(a, b):
    """Return True when two tokens match closely enough for fuzzy recall."""
    if a == b:
        return True
    if min(len(a), len(b)) < 4:
        return False
    if abs(len(a) - len(b)) <= 1 and _edit_distance_at_most_one(a, b):
        return True
    # SequenceMatcher catches common transpositions such as "piza"/"pizza".
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.82


def _recall_score(query_words, memory):
    """Score one memory against a query using exact, synonym, and fuzzy hits."""
    memory_words = _keywords(memory.get("text", ""))
    if not query_words or not memory_words:
        return 0
    query_canon = {_SYNONYM_MAP.get(w, w) for w in query_words}
    memory_canon = {_SYNONYM_MAP.get(w, w) for w in memory_words}

    exact = query_canon & memory_canon
    score = len(exact) * 2

    # Fuzzy matching on canonical words not already matched exactly. Each
    # query word can contribute at most one fuzzy hit.
    remaining_query = query_canon - exact
    remaining_memory = memory_canon - exact
    for q_word in remaining_query:
        for m_word in remaining_memory:
            if _fuzzy_equal(q_word, m_word):
                score += 1
                break
    # Also compare the original surface forms so a typo of a synonym (for
    # example "siter" against "sister") still matches.
    for q_raw in query_words:
        for m_raw in memory_words:
            if q_raw != m_raw and _fuzzy_equal(q_raw, m_raw):
                score += 1
                break
    return score


def relevant_memories(query_text, limit=config.MAX_INJECTED_MEMORIES):
    """Return saved memories matching the query by keyword, synonym, or typo."""
    query_words = _keywords(query_text)
    if not query_words:
        return []
    with _lock:
        memories = [dict(m) for m in _memories]
    scored = []
    for memory in memories:
        score = _recall_score(query_words, memory)
        if score:
            category = memory.get("category") or config.DEFAULT_MEMORY_CATEGORY
            scored.append((score, memory.get("created", ""), category, memory["text"]))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [
        {"text": text, "category": category}
        for _, _, category, text in scored[:limit]
    ]


# Matches explicit requests like "remember my name is Tyler" or
# "don't forget that I like tea". Common misspellings are included on purpose.
_REMEMBER_RE = re.compile(
    r"\b(?:please\s+)?(?:"
    r"(?:remember|remeber|rember|remembr|rememeber)(?:\s+that)?|"
    r"(?:don'?t|do\s+not)\s+forget(?:\s+that)?"
    r")\b[:,]?\s+(.+)",
    re.IGNORECASE,
)
# These words before "remember" usually mean the sentence is a question or
# general comment ("do you remember ...") rather than a save command.
_REMEMBER_GUARD_WORDS = frozenset(
    {
        "i", "you", "we", "they", "he", "she", "it", "to", "not", "can", "could",
        "would", "will", "did", "do", "does", "ever", "still", "already", "just",
        "who", "that", "which",
    }
)


def extract_remember_fact(text):
    """Return a fact from an explicit 'remember ...' instruction, if any."""
    # Questions are not save commands ("do you remember my name?").
    if str(text).rstrip().endswith("?"):
        return None
    # match.group(1) is the captured text inside the regex's last parentheses.
    match = _REMEMBER_RE.search(str(text))
    if not match:
        return None
    # Look at the word just before "remember". "Can you remember..." is a
    # question/request, not an instruction to store a fact, so skip it.
    before = str(text)[: match.start()].strip().lower()
    if before:
        last_word = before.split()[-1].strip(",!:;.")
        if last_word in _REMEMBER_GUARD_WORDS:
            return None
    fact = match.group(1).strip().strip("\"'").strip()
    return fact or None


# Instructions sent to the small decision model when a message is ambiguous.
# Keeping the prompt here makes the model's job easier to read and edit.
_CATEGORY_LIST_PROMPT = "|".join(config.MEMORY_CATEGORIES)

DECISION_SYSTEM_PROMPT = (
    "Decide if the user's latest message contains a lasting fact about the "
    "user worth remembering.\n"
    "Reply with JSON only: {\"save\": true/false, \"category\": "
    f"\"{_CATEGORY_LIST_PROMPT}\"}}.\n"
    "save=true only for lasting facts, preferences, routines, personal "
    "details, projects, work, education, family, relationships, pets, health, "
    "location, hobbies, goals, skills, technology, devices, possessions, "
    "important dates, or current tasks/plans about the user. save=false for "
    "questions, commands, greetings, thanks, compliments, insults, or small "
    "talk.\n"
    "category: short_term=current task, plan, or greeting today/soon; "
    "personal=identity, age, name; preferences=likes, dislikes, favorites; "
    "routine=recurring habits or schedules; projects=things being built or "
    "created; work=job or career; education=school or learning; family=relatives; "
    "relationships=friends or partners; pets=animals; health=medical or wellness; "
    "location=places and homes; hobbies=activities and interests; goals=future "
    "plans; skills=abilities; technology=software or computing; devices=gadgets "
    "and hardware; possessions=owned items; important_dates=birthdays, "
    "anniversaries, key dates; general=any other lasting fact.\n"
    "When unsure, use save=false."
)

CATEGORY_SYSTEM_PROMPT = (
    "You classify one saved memory about the user into exactly one category.\n"
    "- short_term: temporary context, current activity/task, immediate plans, "
    "reminders, greetings, one-time things happening today or soon\n"
    "- personal: identity and personal details (name, age, background)\n"
    "- preferences: likes, dislikes, favorites, preferred settings or styles\n"
    "- routine: recurring habits, schedules, or regular practices\n"
    "- projects: things the user is building, designing, or creating\n"
    "- work: job, career, employer, workplace, or business\n"
    "- education: school, college, courses, studying, or teaching\n"
    "- family: parents, siblings, children, spouse, or relatives\n"
    "- relationships: friends, partners, dating, marriage, or social ties\n"
    "- pets: animals and pets\n"
    "- health: medical conditions, medication, fitness, diet, or wellbeing\n"
    "- location: home, city, country, address, or places\n"
    "- hobbies: activities, interests, games, sports, music, or crafts\n"
    "- goals: future plans, dreams, aims, or aspirations\n"
    "- skills: abilities, languages, talents, or expertise\n"
    "- technology: software, programming, computers, AI, or networks\n"
    "- devices: phones, laptops, cameras, gadgets, or hardware\n"
    "- possessions: items the user owns or collects\n"
    "- important_dates: birthdays, anniversaries, weddings, key dates\n"
    "- general: any other lasting fact\n"
    "Rules: words like today, tonight, tomorrow, now, currently, this week, "
    "or a one-time activity mean short_term, never routine. Words like every, "
    "daily, weekly, usually, or always mean routine. If there is no clear "
    "evidence for a category, choose general.\n"
    "Reply with ONLY JSON: {\"category\": \"one of the twenty category names\"}"
)

# Messages that are only short acknowledgements; they are not worth saving.
_SOCIAL_ONLY_RE = re.compile(
    r"^\s*(?:ok|okay|cool|nice|great|awesome)\b",
    re.IGNORECASE,
)
_QUESTION_START_RE = re.compile(
    r"^\s*(what|who|where|when|why|how|which|do|does|did|is|are|was|were|"
    r"can|could|would|should|will|have|has)\b",
    re.IGNORECASE,
)
_ASSISTANT_TARGET_RE = re.compile(
    r"\bi\s+(?:really\s+|so\s+much\s+)?(?:love|like|adore|hate)\s+(?:you|u|ya)\b",
    re.IGNORECASE,
)
_REACTION_ONLY_RE = re.compile(
    r"^\s*(?:i\s+)?(?:really\s+)?(?:love|like|hate|adore)\s+(?:it|that|this)"
    r"\s*[.!]*\s*$",
    re.IGNORECASE,
)


def clean_memory_text(text):
    return normalize_memory_text(text)


def _is_skippable_message(text):
    """Return True when a message clearly should not become a memory."""
    stripped = str(text).strip()
    if not stripped or stripped.endswith("?"):
        return True
    if _QUESTION_START_RE.match(stripped):
        return True
    if _SOCIAL_ONLY_RE.match(stripped):
        return True
    if _ASSISTANT_TARGET_RE.search(stripped) or _REACTION_ONLY_RE.match(stripped):
        return True
    if mood.heuristic_mood_delta(stripped) < 0:
        return True
    return False


def heuristic_decision(text):
    """Fast deterministic memory decision for clear cases.

    Returns a decision dict, or None when the decision model should classify
    an ambiguous message. Doing clear cases with rules is instant and avoids
    waiting for the small model.
    """
    # 1. Explicit "remember ..." always saves the requested fact.
    explicit = extract_remember_fact(text)
    if explicit:
        fact = clean_memory_text(explicit)
        if fact:
            return {
                "save": True,
                "text": fact,
                "category": resolve_memory_category(fact),
            }
    # 2. Questions, greetings-only reactions, insults, etc. are skipped.
    if _is_skippable_message(text):
        return {
            "save": False,
            "text": "",
            "category": config.DEFAULT_MEMORY_CATEGORY,
        }
    # 3. Keyword evidence saves the user's own wording (normalized to the
    #    assistant's third-person perspective).
    category = guess_memory_category(text)
    if category != config.DEFAULT_MEMORY_CATEGORY:
        fact = clean_memory_text(text)
        if fact:
            return {
                "save": True,
                "text": fact,
                "category": refine_memory_category(fact, category),
            }
    # 4. Unknown/ambiguous message: let the decision model decide.
    return None


def decide_memory(text, recent_messages=None):
    """Classify whether text should be saved as a memory.

    Clear cases are handled deterministically; only ambiguous messages go to
    the small decision model.
    """
    heuristic = heuristic_decision(text)
    if heuristic is not None:
        return heuristic

    # Build a short context snippet so the small model knows what the user
    # was talking about. Keeping it short makes the decision fast.
    context_lines = []
    for message in (recent_messages or [])[-4:]:
        content = " ".join(str(message.get("content", "")).split())[:300]
        if not content:
            continue
        speaker = "User" if message.get("role") == "user" else "Knox"
        context_lines.append(f"{speaker}: {content}")
    prompt = ""
    if context_lines:
        prompt += "Recent conversation:\n" + "\n".join(context_lines) + "\n\n"
    prompt += f"Latest user message:\n{str(text).strip()[:1000]}"

    data = ollama.ask_json_model(DECISION_SYSTEM_PROMPT, prompt)
    if data is None:
        # Model unavailable or returned bad JSON; skip saving this turn.
        return None

    save_raw = data.get("save")
    # Models sometimes return the string "true" instead of real boolean true.
    if isinstance(save_raw, str):
        save = save_raw.strip().casefold() in {"true", "yes", "1", "save"}
    else:
        save = bool(save_raw)
    # Final safety net: never save questions/insults even if the model says yes.
    if _is_skippable_message(text):
        save = False
    memory = clean_memory_text(text) if save else ""
    if save and memory:
        category = resolve_memory_category(memory, data.get("category"))
    else:
        save = False
        category = config.DEFAULT_MEMORY_CATEGORY
    return {
        "save": save,
        "text": memory,
        "category": category,
    }


def classify_memory_category(text):
    """Pick a category, using keyword evidence first and the decision model only
    for ambiguous memories."""
    guessed = guess_memory_category(text)
    # A non-general guess means the evidence rules gave a confident answer.
    if guessed != config.DEFAULT_MEMORY_CATEGORY:
        return refine_memory_category(text, guessed)
    data = ollama.ask_json_model(
        CATEGORY_SYSTEM_PROMPT,
        f"Memory: {str(text).strip()[:1000]}",
    )
    if data:
        category = normalize_category(
            data.get("category") or data.get("memory_category")
        )
        return resolve_memory_category(text, category)
    return config.DEFAULT_MEMORY_CATEGORY


def save_heuristic_memory(user_text):
    """Save a clear explicit/preference/routine fact immediately."""
    decision = heuristic_decision(user_text)
    if decision and decision["save"] and decision["text"]:
        return add_memory(decision["text"], decision["category"])
    return False


def process_turn_memories(user_text, recent_messages, tagged_facts=()):
    """Auto-classify memories from one completed chat turn."""
    try:
        decision = decide_memory(user_text, recent_messages)
        if decision and decision["save"] and decision["text"]:
            add_memory(decision["text"], decision["category"])

        # Knox can also emit hidden [REMEMBER: ...] facts in its reply. Save
        # those too, but skip a duplicate of what the user message already saved.
        saved_key = (
            normalize_memory_text(decision["text"]).casefold()
            if decision and decision["save"] and decision["text"]
            else ""
        )
        for fact in tagged_facts:
            if saved_key and normalize_memory_text(fact).casefold() == saved_key:
                continue
            add_memory(fact, classify_memory_category(fact))
    except Exception as exc:
        # Memory errors should never crash the chat request.
        print(f"Warning: memory processing failed: {exc}")


_REMEMBER_TAG_RE = re.compile(r"\[REMEMBER:\s*(.*?)\]", re.IGNORECASE | re.DOTALL)
_REMEMBER_TAG_PREFIX = "[REMEMBER:"


def filter_reply_chunk(buffer, delta="", flush=False, on_fact=None):
    """Strip [REMEMBER: ...] tags from streamed text and collect their facts.

    Text arrives in small pieces, so a tag can be split across chunks
    ("[REMEM" then "BER: dogs]"). `buffer` keeps the unfinished tail until the
    next piece arrives.

    Returns (pending_buffer, safe_text_to_emit).
    """
    buffer += delta
    # Remove every complete [REMEMBER: ...] tag that is now in the buffer.
    while True:
        match = _REMEMBER_TAG_RE.search(buffer)
        if not match:
            break
        # group(1) with .*? captures the text inside the brackets.
        fact = match.group(1).strip()
        if fact:
            if on_fact is not None:
                # Caller (backend) collects the fact for later processing.
                on_fact(fact)
            else:
                add_memory(fact, guess_memory_category(fact))
        # Cut the tag out of the text shown to the user.
        buffer = buffer[: match.start()] + buffer[match.end() :]

    if flush:
        # End of stream: discard a broken, never-closed tag instead of showing it.
        idx = buffer.upper().rfind(_REMEMBER_TAG_PREFIX)
        if idx != -1 and "]" not in buffer[idx:]:
            buffer = buffer[:idx]
        return "", buffer

    # Hold back a trailing "[" or partial tag because it might finish in the
    # next chunk. rfind returns the last occurrence, or -1 if not found.
    idx = buffer.rfind("[")
    if idx != -1:
        tail = buffer[idx:].upper()
        if tail.startswith(_REMEMBER_TAG_PREFIX) or _REMEMBER_TAG_PREFIX.startswith(tail):
            return buffer[idx:], buffer[:idx]
    return "", buffer
