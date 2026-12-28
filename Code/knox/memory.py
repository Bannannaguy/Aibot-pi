"""Memory storage, categorization, retrieval, and automatic saving."""

import datetime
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
    "temporary": "short_term",
    "temp": "short_term",
    "personal": "personal",
    "profile": "personal",
    "identity": "personal",
    "preferences": "preferences",
    "preference": "preferences",
    "prefs": "preferences",
    "pref": "preferences",
    "likes": "preferences",
    "routine": "routine",
    "routines": "routine",
    "habits": "routine",
    "habit": "routine",
    "schedule": "routine",
    "general": "general",
    "other": "general",
    "misc": "general",
    "miscellaneous": "general",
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

    Other categories (personal, preferences, routine, general) are never
    trimmed here. The list is stored oldest-first, so the oldest short-term
    indexes are removed first.
    """
    short_indices = [
        i for i, m in enumerate(memories) if m.get("category") == "short_term"
    ]
    overflow = len(short_indices) - config.MAX_SHORT_TERM_MEMORIES
    if overflow <= 0:
        return list(memories), []
    # Using a set makes the `i in drop` check O(1) instead of scanning a list.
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
                text = " ".join(text.split()).strip()[: config.MEMORY_MAX_CHARS]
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
    with _lock:
        _memories[:] = memories[-config.MAX_MEMORIES:]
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
    """Add one memory, skip duplicates, and enforce the short-term limit."""
    # Collapse extra whitespace so "hi   knox" and "hi knox" count as the same.
    text = " ".join(str(text).split()).strip().strip("\"'").strip()
    if not text:
        return False
    text = text[: config.MEMORY_MAX_CHARS].rstrip()
    # If no category was supplied, guess one from keywords.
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
    key = " ".join(str(text).split()).strip().casefold()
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


def resolve_memory_category(text, model_category=None):
    """Use strong keyword signals first, then the model's category.

    Keywords come first because they are instant and predictable. The model's
    answer is only used when no keyword clearly matches.
    """
    guessed = guess_memory_category(text)
    if guessed != config.DEFAULT_MEMORY_CATEGORY:
        return refine_memory_category(text, guessed)
    category = normalize_category(model_category)
    if category:
        return refine_memory_category(text, category)
    return config.DEFAULT_MEMORY_CATEGORY


_GREETING_ONLY_RE = re.compile(
    r"^\s*(?:hi|hello|hey|howdy|yo|good morning|good afternoon|good evening|"
    r"good night|bye|goodbye|thanks|thank you|thx|cheers)\b",
    re.IGNORECASE,
)


def guess_memory_category(text):
    """Keyword fallback used when the decision model cannot be reached.

    Order matters: short-term patterns are checked before routine/preferences
    so phrases like "today I feel like..." land in short_term.
    """
    # Search lowercase text so "Today" and "today" behave the same.
    lower = str(text).casefold()
    if _GREETING_ONLY_RE.match(lower):
        return "short_term"
    if re.search(
        r"\b(today|tonight|tomorrow|right now|currently|this week|this weekend|"
        r"remind|reminder|todo|to-do|working on|need to|plan to|planning to|"
        r"going to|about to)\b",
        lower,
    ):
        return "short_term"
    if re.search(
        r"\b(every|each day|daily|weekly|monthly|usually|routine|schedule|habit|"
        r"mornings?|evenings?|afternoons?|nights?|weekends?|mondays?|tuesdays?|"
        r"wednesdays?|thursdays?|fridays?|saturdays?|sundays?)\b",
        lower,
    ):
        return "routine"
    if re.search(
        r"\b(like[sd]?|love[sd]?|hate[sd]?|dislike[sd]?|enjoy[sd]?|favorite|"
        r"favourite|prefer(?:s|red|ence)?|rather|allergic)\b",
        lower,
    ):
        return "preferences"
    if re.search(
        r"\b(name is|named|called|live[sd]? in|born|birthday|wife|husband|"
        r"partner|girlfriend|boyfriend|son|daughter|kids?|child|children|dogs?|"
        r"cats?|pets?|job|works? at|family|brother|sister|mom|dad|age|years old)\b",
        lower,
    ):
        return "personal"
    return config.DEFAULT_MEMORY_CATEGORY


def heuristic_memory_category(text):
    """Return a category when a message clearly contains a saveable fact."""
    if not str(text).strip() or str(text).rstrip().endswith("?"):
        return None
    category = guess_memory_category(text)
    return category if category != config.DEFAULT_MEMORY_CATEGORY else None


# Simple keyword matching for memory injection. Stopwords are common words
# like "the", "and", "please" that would make every message match every memory.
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


def _keywords(text):
    """Turn text into a set of useful lowercase words for overlap matching."""
    words = set()
    for raw in _WORD_RE.findall(str(text).lower()):
        word = raw.replace("'s", "").strip("'")
        if len(word) < 3 or word in _STOPWORDS:
            continue
        # Very simple plural handling: "dogs" -> "dog", but keep "class".
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        words.add(word)
    return words


def relevant_memories(query_text, limit=config.MAX_INJECTED_MEMORIES):
    """Return saved memories that share useful keywords with the query."""
    query_words = _keywords(query_text)
    if not query_words:
        return []
    with _lock:
        memories = [dict(m) for m in _memories]
    scored = []
    for memory in memories:
        overlap = query_words & _keywords(memory["text"])
        if overlap:
            category = memory.get("category") or config.DEFAULT_MEMORY_CATEGORY
            scored.append((len(overlap), memory["created"], category, memory["text"]))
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
DECISION_SYSTEM_PROMPT = (
    "Decide if the user's latest message contains a lasting fact about the "
    "user worth remembering.\n"
    "Reply with JSON only: {\"save\": true/false, \"category\": "
    "\"short_term|personal|preferences|routine|general\"}.\n"
    "save=true only for lasting facts, preferences, routines, personal "
    "details, or current tasks/plans about the user. save=false for questions, "
    "commands, greetings, thanks, compliments, insults, or small talk.\n"
    "category: short_term=current task, plan, or greeting today/soon; personal=name, "
    "age, location, family, pets, job, health; preferences=likes, dislikes, "
    "favorites; routine=recurring habits or schedules; general=other lasting "
    "fact.\n"
    "When unsure, use save=false."
)

CATEGORY_SYSTEM_PROMPT = (
    "You classify one saved memory about the user into exactly one category.\n"
    "- short_term: temporary context, current activity/task, immediate plans, "
    "reminders, greetings/small talk, one-time things happening today or soon\n"
    "- personal: identity and personal details (name, age, location, family, "
    "pets, work, health, background)\n"
    "- preferences: likes, dislikes, favorites, preferred settings or styles\n"
    "- routine: recurring habits, schedules, or regular practices (every "
    "morning, usually, weekly); not one-time activities\n"
    "- general: any other lasting fact\n"
    "Rules: words like today, tonight, tomorrow, now, currently, this week, "
    "or a one-time activity mean short_term, never routine. Words like every, "
    "daily, weekly, usually, or always mean routine.\n"
    "Reply with ONLY JSON: {\"category\": \"one of the five category names\"}"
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
    text = " ".join(str(text).split()).strip().strip("\"'").strip()
    return text[: config.MEMORY_MAX_CHARS].rstrip()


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
    # 3. Keyword categories (personal, preferences, routine, short-term) save
    #    the user's own wording, so the model cannot invent extra details.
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
    """Pick a category, using keywords first and the decision model only for
    ambiguous memories."""
    guessed = guess_memory_category(text)
    # A non-default guess means a keyword gave us a confident answer.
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
        for fact in tagged_facts:
            if (
                decision
                and decision["save"]
                and decision["text"].casefold() == fact.casefold()
            ):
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
