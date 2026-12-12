"""The contract between the model and the renderer.

The agent writes story.json. Nothing from it is trusted: every field is type-checked, trimmed and size-limited
here, and the renderer escapes it again on the way out.
"""
import re
from dataclasses import dataclass, field

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


class StoryError(ValueError):
    """The model's output does not match the schema. The message is written to be sent back to the model."""


@dataclass
class Character:
    name: str
    role: str
    kind: str
    appearance: str
    outfit: str
    personality: list[str]
    catchphrase: str
    colors: dict[str, str]
    svg: str | None = None


@dataclass
class Page:
    heading: str
    text: str
    illustration: str


@dataclass
class Story:
    title: str
    tagline: str
    moral: str
    age_range: str
    characters: list[Character]
    pages: list[Page]
    questions: list[str] = field(default_factory=list)


def _text(obj: dict, key: str, where: str, max_len: int, required: bool = True) -> str:
    v = obj.get(key)
    if v is None or v == "":
        if required:
            raise StoryError(f"{where}.{key} is missing")
        return ""
    if not isinstance(v, str):
        raise StoryError(f"{where}.{key} must be a string")
    v = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", v).strip()
    if len(v) > max_len:
        raise StoryError(f"{where}.{key} is too long ({len(v)} characters, limit {max_len})")
    if required and not v:
        raise StoryError(f"{where}.{key} is empty")
    return v


def _list(obj: dict, key: str, where: str, lo: int, hi: int) -> list:
    v = obj.get(key)
    if not isinstance(v, list):
        raise StoryError(f"{where}.{key} must be a list")
    if not lo <= len(v) <= hi:
        raise StoryError(f"{where}.{key} must have between {lo} and {hi} items, not {len(v)}")
    return v


def parse(data: object, min_pages: int = 4, max_pages: int = 12) -> Story:
    if not isinstance(data, dict):
        raise StoryError("the top level must be a JSON object")
    characters = []
    for i, c in enumerate(_list(data, "characters", "story", 1, 5)):
        w = f"characters[{i}]"
        if not isinstance(c, dict):
            raise StoryError(f"{w} must be an object")
        colors = c.get("colors")
        if not isinstance(colors, dict):
            raise StoryError(f"{w}.colors must be an object with primary, secondary and accent")
        for k in ("primary", "secondary", "accent"):
            if not (isinstance(colors.get(k), str) and HEX.match(colors[k])):
                raise StoryError(f"{w}.colors.{k} must be a hex colour like #ff8800")
        traits = [t.strip() for t in _list(c, "personality", w, 2, 6) if isinstance(t, str) and t.strip()]
        if len(traits) < 2 or any(len(t) > 40 for t in traits):
            raise StoryError(f"{w}.personality needs 2-6 short words or phrases (40 characters at most each)")
        svg = c.get("svg")
        characters.append(Character(
            name=_text(c, "name", w, 40), role=_text(c, "role", w, 60), kind=_text(c, "kind", w, 60),
            appearance=_text(c, "appearance", w, 500), outfit=_text(c, "outfit", w, 300), personality=traits,
            catchphrase=_text(c, "catchphrase", w, 120, required=False),
            colors={k: colors[k].lower() for k in ("primary", "secondary", "accent")},
            svg=svg if isinstance(svg, str) and svg.strip() else None,
        ))
    pages = []
    for i, p in enumerate(_list(data, "pages", "story", min_pages, max_pages)):
        w = f"pages[{i}]"
        if not isinstance(p, dict):
            raise StoryError(f"{w} must be an object")
        pages.append(Page(_text(p, "heading", w, 80), _text(p, "text", w, 1500), _text(p, "illustration", w, 400, required=False)))
    questions = data.get("questions", [])
    if not isinstance(questions, list) or not all(isinstance(q, str) for q in questions):
        raise StoryError("story.questions must be a list of strings")
    return Story(
        title=_text(data, "title", "story", 100), tagline=_text(data, "tagline", "story", 200, required=False),
        moral=_text(data, "moral", "story", 300), age_range=_text(data, "age_range", "story", 20, required=False) or "4-7",
        characters=characters, pages=pages, questions=[q.strip()[:200] for q in questions[:4] if q.strip()],
    )
