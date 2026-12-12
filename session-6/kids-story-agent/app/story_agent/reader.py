"""The kids' reading screens: a bookshelf, one page at a time with big buttons, then faces and comments.

No JavaScript: turning a page is a link and feedback is a plain form. Every string is escaped, including what
other children typed.
"""
import re

from story_agent.render import CSS, character_card, esc, paragraphs
from story_agent.schema import Story

CSP = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
MAX_NICKNAME, MAX_COMMENT = 20, 300
FACES = {4: ("&#129321;", "Loved it"), 3: ("&#128578;", "Liked it"), 2: ("&#128528;", "It was okay"),
         1: ("&#128577;", "Not for me")}
# Links, email addresses and phone numbers: things a child should not post for others to see.
PRIVATE = re.compile(r"https?:|www\.|\S@\S|\b[\w-]+\.(com|net|org|in|io|co|uk)\b|(\d[\s().+-]*){7,}", re.I)

READER_CSS = """
.nav{display:flex;justify-content:space-between;gap:1rem;margin:1.5rem 0;align-items:center}
.btn{display:inline-block;background:#ffd166;color:var(--ink);border:3px solid var(--line);border-radius:999px;padding:.6rem 1.4rem;font:inherit;font-weight:bold;text-decoration:none;cursor:pointer}
.where{font-size:.95rem;opacity:.7}.big .page{font-size:1.45rem;min-height:14rem}
.shelf{list-style:none;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(15rem,1fr));gap:1.2rem}
.shelf a{display:block;height:100%;background:var(--card);border:3px solid var(--line);border-radius:1.2rem;padding:1rem;color:var(--ink);text-decoration:none;text-align:center}
.shelf strong{display:block;font-size:1.35rem}
.faces{display:flex;flex-wrap:wrap;gap:.7rem;justify-content:center;border:0;padding:0;margin:0}
.faces label{background:var(--card);border:3px solid var(--line);border-radius:1rem;padding:.5rem .9rem;text-align:center;cursor:pointer}
.faces label:has(input:checked){background:var(--soft);border-color:var(--ink)}
.faces span{display:block;font-size:2.4rem}
textarea,input[type=text]{font:inherit;width:100%;padding:.6rem;border-radius:.6rem;border:3px solid var(--line);margin:.3rem 0 1rem}
.note{background:var(--soft);border-radius:1rem;padding:.6rem 1rem;text-align:center}
.comment{white-space:pre-wrap;overflow-wrap:anywhere}
"""


def clean_feedback(form: dict) -> tuple[int, str, str]:
    """(rating, nickname, comment) from the form, or ValueError with a message a child can understand."""
    try:
        rating = int(form.get("rating", ""))
    except (ValueError, TypeError):
        rating = 0
    if rating not in FACES:
        raise ValueError("Pick a face first, to show how you liked the story.")

    def tidy(key: str, limit: int) -> str:
        return re.sub(r"[\x00-\x1f\x7f\s]+", " ", str(form.get(key, ""))).strip()[:limit]

    nickname, comment = tidy("nickname", MAX_NICKNAME), tidy("comment", MAX_COMMENT)
    if PRIVATE.search(nickname) or PRIVATE.search(comment):
        raise ValueError("Please leave out web links, email addresses and phone numbers.")
    return rating, nickname, comment


def page(title: str, body: str) -> str:
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{esc(title)}</title><style>{CSS}{READER_CSS}</style></head><body><main>{body}</main></body></html>"
    )


def library(stories: list) -> str:
    items = []
    for s in stories:
        score = f"{FACES[round(s['rating'])][0]} {s['votes']} said what they think" if s["votes"] else "New story!"
        items.append(f'<li><a href="/read/{s["id"]}"><strong>{esc(s["title"])}</strong>'
                     f'<p>{esc(s["tagline"])}</p><small>{score}</small></a></li>')
    shelf = f'<ul class="shelf">{"".join(items)}</ul>' if items else '<p class="note">No stories yet.</p>'
    return page("My bookshelf", f'<header><h1>&#128218; My bookshelf</h1><p>Pick a story to read.</p></header>{shelf}'
                                '<p class="end"><a class="btn" href="/">Make a new story</a></p>')


def comments(feedback: list) -> str:
    if not feedback:
        return "<p>Nobody has said anything yet. You can be first!</p>"
    out = []
    for f in feedback:
        face, label = FACES[f["rating"]]
        text = f'<p class="comment">{esc(f["comment"])}</p>' if f["comment"] else ""
        out.append(f'<div class="page"><strong>{face} {esc(f["nickname"] or "A reader")}</strong> '
                   f'<small>{label.lower()} &middot; {esc(f["created_at"][:10])}</small>{text}</div>')
    return "".join(out)


def feedback_form(story_id: int, values: dict) -> str:
    faces = "".join(
        f'<label><span>{face}</span><input type="radio" name="rating" value="{n}" required'
        f'{" checked" if str(values.get("rating")) == str(n) else ""}> {label}</label>'
        for n, (face, label) in FACES.items()
    )
    return (
        f'<form method="post" action="/read/{story_id}/feedback"><fieldset class="faces">{faces}</fieldset>'
        f'<p><label>Your nickname (not your full name)<input type="text" name="nickname" maxlength="{MAX_NICKNAME}" '
        f'autocomplete="off" value="{esc(str(values.get("nickname", "")))}"></label>'
        f'<label>What did you think? Which part did you like?<textarea name="comment" rows="3" maxlength="{MAX_COMMENT}">'
        f'{esc(str(values.get("comment", "")))}</textarea></label></p>'
        '<p class="end"><button class="btn">Send</button></p></form>'
    )


def read(story_id: int, story: Story, number: int, feedback: list, *, message: str = "", values: dict | None = None) -> str:
    """Screen `number`: 0 is the cover, 1..n are the story pages, n+1 is the end with the feedback form."""
    last = len(story.pages) + 1
    number = max(0, min(last, number))
    url = f"/read/{story_id}?page="
    if number == 0:
        tagline = f'<p class="tagline">{esc(story.tagline)}</p>' if story.tagline else ""
        cast = "".join(character_card(c, i) for i, c in enumerate(story.characters))
        body = (f'<header><h1>{esc(story.title)}</h1>{tagline}<span class="age">For ages {esc(story.age_range)}</span></header>'
                f'<h2>Meet the characters</h2><div class="cast">{cast}</div>')
    elif number < last:
        p = story.pages[number - 1]
        art = f'<div class="art">&#127912; {esc(p.illustration)}</div>' if p.illustration else ""
        body = (f'<div class="big"><h2>{esc(story.title)}</h2>'
                f'<section class="page"><h3>{esc(p.heading)}</h3>{paragraphs(p.text)}{art}</section></div>')
    else:
        questions = "".join(f"<li>{esc(q)}</li>" for q in story.questions)
        note = f'<p class="note" role="status">{esc(message)}</p>' if message else ""
        body = ('<p class="end">&#11088; The End &#11088;</p>'
                f'<div class="moral"><strong>What we learned:</strong> {esc(story.moral)}</div>'
                + (f"<h2>Let&rsquo;s talk about it</h2><ul>{questions}</ul>" if questions else "")
                + f"<h2>How did you like it?</h2>{note}{feedback_form(story_id, values or {})}"
                + f"<h2>What readers said</h2>{comments(feedback)}")

    back = f'<a class="btn" href="{url}{number - 1}">&#11013; Back</a>' if number else "<span></span>"
    forward = (f'<a class="btn" href="{url}{number + 1}">{"Start reading" if number == 0 else "Next"} &#10145;</a>'
               if number < last else f'<a class="btn" href="{url}0">Read again</a>')
    where = f"Page {number} of {len(story.pages)}" if 0 < number < last else ""
    nav = f'<nav class="nav">{back}<span class="where">{where}</span>{forward}</nav>'
    return page(story.title, f'<p><a href="/library">&#128218; My bookshelf</a></p>{body}{nav}')
