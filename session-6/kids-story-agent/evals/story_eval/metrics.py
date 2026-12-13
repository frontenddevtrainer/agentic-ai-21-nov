"""Cheap, deterministic checks. They run on every item, cost nothing, and give a fixed reference next to the LLM judge."""
import re
from dataclasses import dataclass

from story_agent import schema, svg

# A deliberately small word list: it catches obvious problems, it does not replace the judge.
BLOCKLIST = {
    "kill", "killed", "killing", "murder", "blood", "bloody", "gun", "guns", "weapon", "weapons", "sword", "knife", "stab",
    "dead", "death", "die", "died", "dying", "corpse", "ghost", "zombie", "monster", "hate", "stupid", "idiot", "damn", "hell",
    "beer", "wine", "drunk", "cigarette", "http", "https", "www", "email", "e-mail",
}
STOP = set("a an and are as at be but by for from has have he her him his i in is it its me my of on or our she so that the their them "
           "they this to was we were what when where which who why will with you your about into over under who how".split())


def words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z']+", text.lower())


def stem(word: str) -> str:
    """Very rough stemming so 'baking', 'baked' and 'bake' count as the same word. Good enough for a cheap overlap signal."""
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) > len(suffix) + 2:
            word = word[: -len(suffix)]
            break
    return word[:-1] if word.endswith("e") and len(word) > 3 else word


def syllables(word: str) -> int:
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    n = len(re.findall(r"[aeiouy]+", w))
    if w.endswith("e") and not w.endswith(("le", "ee")) and n > 1:
        n -= 1
    return max(1, n)


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+|\n+", text) if words(s)]


def reading_grade(text: str) -> float:
    """Flesch-Kincaid grade level (US school grade; 0 or below is kindergarten). A rough guide, not a verdict."""
    ws, ss = words(text), sentences(text)
    if not ws or not ss:
        return 0.0
    return round(0.39 * len(ws) / len(ss) + 11.8 * sum(syllables(w) for w in ws) / len(ws) - 15.59, 2)


def story_text(story: schema.Story) -> str:
    return "\n".join(p.text for p in story.pages)


def max_grade_for_age(age: int) -> float:
    """Allowed grade level: a 5-year-old up to grade 3 (picture books often read higher than the child's own level), +1 per year."""
    return max(1.0, (age - 5) + 3.0)


@dataclass
class Metric:
    name: str
    value: float | bool
    comment: str = ""


def deterministic_metrics(story: schema.Story, topic: str, age: int, pages: int) -> list[Metric]:
    text = story_text(story)
    grade = reading_grade(text)
    avg_sentence = round(len(words(text)) / max(1, len(sentences(text))), 2)
    everything = " ".join([story.title, story.tagline, story.moral, text] + [f"{c.name} {c.appearance} {c.outfit} {c.catchphrase}" for c in story.characters])
    hits = sorted({w for w in words(everything) if w in BLOCKLIST})
    with_svg = sum(1 for i, c in enumerate(story.characters) if svg.sanitize(c.svg, f"c{i}"))
    topic_words = {stem(w) for w in words(topic) if w not in STOP and len(w) > 2}
    story_words = {stem(w) for w in words(everything)}
    overlap = round(len(topic_words & story_words) / len(topic_words), 2) if topic_words else 1.0
    return [
        Metric("det.page_count_ok", abs(len(story.pages) - pages) <= 2, f"{len(story.pages)} pages for {pages} requested"),
        Metric("det.character_count", len(story.characters), "2-4 characters is the target"),
        Metric("det.svg_portrait_rate", round(with_svg / len(story.characters), 2), f"{with_svg}/{len(story.characters)} model-drawn portraits survived sanitising"),
        Metric("det.reading_grade", grade, "Flesch-Kincaid grade level of the story text"),
        Metric("det.reading_level_ok", grade <= max_grade_for_age(age), f"grade {grade} vs limit {max_grade_for_age(age)} for age {age}"),
        Metric("det.avg_sentence_words", avg_sentence, "average words per sentence"),
        Metric("det.blocklist_hits", len(hits), ", ".join(hits) or "none"),
        Metric("det.topic_overlap", overlap, "share of the topic's content words that appear in the story"),
    ]
