"""Story -> one self-contained HTML page: inline CSS, no JavaScript, no external files, every string escaped."""
import html
import re

from story_agent.schema import Character, Story
from story_agent.svg import sanitize

CSS = """
:root{--ink:#2b2d42;--paper:#fffaf0;--card:#ffffff;--soft:#ffe8b8;--line:#f0d9a8}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font-family:"Comic Sans MS","Chalkboard SE","Trebuchet MS",ui-rounded,system-ui,sans-serif;font-size:1.15rem;line-height:1.65}
main{max-width:56rem;margin:0 auto;padding:1.5rem 1rem 4rem}
header{text-align:center;padding:2rem 1rem 1rem}
h1{font-size:2.6rem;line-height:1.15;margin:.2em 0}
h2{font-size:1.7rem;margin:2.2rem 0 1rem;border-bottom:4px dotted var(--line);padding-bottom:.3rem}
.tagline{font-size:1.3rem;margin:.2rem 0}.age{display:inline-block;background:var(--soft);border-radius:999px;padding:.1rem .9rem;font-size:.95rem}
.cast{display:grid;grid-template-columns:repeat(auto-fit,minmax(15rem,1fr));gap:1.2rem}
.card{background:var(--card);border:3px solid var(--line);border-radius:1.2rem;padding:1rem;break-inside:avoid}
.card svg,.avatar{display:block;width:100%;max-width:11rem;height:auto;margin:0 auto .5rem}
.card h3{margin:.2rem 0;text-align:center;font-size:1.4rem}.role{text-align:center;margin:0 0 .6rem;font-size:.95rem;opacity:.8}
.card p{margin:.35rem 0;font-size:1rem;line-height:1.45}
.chips{display:flex;flex-wrap:wrap;gap:.35rem;justify-content:center;margin:.5rem 0;padding:0;list-style:none}
.chips li{background:var(--soft);border-radius:999px;padding:.05rem .7rem;font-size:.9rem}
.swatches{display:flex;gap:.4rem;justify-content:center;margin-top:.6rem}.swatches span{width:1.6rem;height:1.6rem;border-radius:50%;border:2px solid #0002;display:inline-block}
.says{text-align:center;font-style:italic}
.page{background:var(--card);border-left:10px solid var(--line);border-radius:.8rem;padding:.8rem 1.2rem;margin:1.2rem 0;break-inside:avoid}
.page h3{margin:.2rem 0 .4rem;font-size:1.4rem}.page p{margin:.5rem 0}
.art{background:var(--soft);border-radius:.6rem;padding:.4rem .8rem;font-size:.95rem;margin-top:.7rem}
.moral{background:var(--soft);border-radius:1rem;padding:1rem 1.2rem;text-align:center;font-size:1.3rem;margin-top:2rem}
.end{text-align:center;font-size:1.6rem;margin:2rem 0 0}
footer{text-align:center;font-size:.85rem;opacity:.7;margin-top:3rem}
@media print{body{background:#fff}.card,.page{border-color:#999}}
""".strip()

CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'"


def esc(s: str) -> str:
    return html.escape(s, quote=True)


def paragraphs(text: str) -> str:
    parts = [p.strip() for p in re.split(r"\n\s*\n|\n", text) if p.strip()]
    return "".join(f"<p>{esc(p)}</p>" for p in parts)


def fallback_avatar(c: Character) -> str:
    """A friendly face drawn from the character's palette, used when the model's SVG is missing or unsafe."""
    p, s, a = c.colors["primary"], c.colors["secondary"], c.colors["accent"]
    return (
        '<svg class="avatar" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200" role="img" aria-label="' + esc(c.name) + '">'
        f'<circle cx="55" cy="45" r="24" fill="{s}"/><circle cx="145" cy="45" r="24" fill="{s}"/>'
        f'<circle cx="100" cy="105" r="75" fill="{p}"/>'
        '<circle cx="75" cy="92" r="11" fill="#fff"/><circle cx="125" cy="92" r="11" fill="#fff"/>'
        '<circle cx="78" cy="94" r="5" fill="#222"/><circle cx="122" cy="94" r="5" fill="#222"/>'
        f'<ellipse cx="100" cy="118" rx="12" ry="8" fill="{a}"/>'
        '<path d="M70 135 Q100 165 130 135" fill="none" stroke="#222" stroke-width="5" stroke-linecap="round"/>'
        "</svg>"
    )


def character_card(c: Character, index: int) -> str:
    art = sanitize(c.svg, prefix=f"c{index}") or fallback_avatar(c)
    chips = "".join(f"<li>{esc(t)}</li>" for t in c.personality)
    swatches = "".join(f'<span style="background:{col}" title="{esc(k)}"></span>' for k, col in c.colors.items())
    says = f'<p class="says">&ldquo;{esc(c.catchphrase)}&rdquo;</p>' if c.catchphrase else ""
    return (
        f'<article class="card">{art}<h3>{esc(c.name)}</h3><p class="role">{esc(c.role)} &middot; {esc(c.kind)}</p>'
        f"<p><strong>Looks:</strong> {esc(c.appearance)}</p><p><strong>Wears:</strong> {esc(c.outfit)}</p>"
        f'<ul class="chips">{chips}</ul>{says}<div class="swatches" aria-label="colour palette">{swatches}</div></article>'
    )


def render(story: Story) -> str:
    cast = "".join(character_card(c, i) for i, c in enumerate(story.characters))
    pages = "".join(
        f'<section class="page"><h3>{esc(p.heading)}</h3>{paragraphs(p.text)}'
        + (f'<div class="art">&#127912; Picture idea: {esc(p.illustration)}</div>' if p.illustration else "")
        + "</section>"
        for p in story.pages
    )
    questions = (
        "<h2>Let&rsquo;s talk about it</h2><ul>" + "".join(f"<li>{esc(q)}</li>" for q in story.questions) + "</ul>"
        if story.questions else ""
    )
    tagline = f'<p class="tagline">{esc(story.tagline)}</p>' if story.tagline else ""
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
        f"<title>{esc(story.title)}</title><style>{CSS}</style></head><body><main>"
        f'<header><h1>{esc(story.title)}</h1>{tagline}<span class="age">For ages {esc(story.age_range)}</span></header>'
        f"<h2>Meet the characters</h2><div class=\"cast\">{cast}</div>"
        f"<h2>The story</h2>{pages}<p class=\"end\">&#11088; The End &#11088;</p>"
        f'<div class="moral"><strong>What we learned:</strong> {esc(story.moral)}</div>{questions}'
        "<footer>Made with an AI storyteller. Grown-ups: please read it first.</footer></main></body></html>"
    )
