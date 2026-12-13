import copy
import re
from html.parser import HTMLParser

import pytest

from story_agent import render, schema, svg


# ---- schema ---------------------------------------------------------------------------------------------
def test_valid_story_parses(good):
    s = schema.parse(good)
    assert s.title == "Pip the Baker Dragon" and len(s.characters) == 2 and len(s.pages) == 6
    assert s.characters[0].colors["primary"] == "#6bbf59"  # normalised to lower case


@pytest.mark.parametrize("mutate,message", [
    (lambda d: d.pop("title"), "story.title is missing"),
    (lambda d: d.update(characters=[]), "characters must have between 1 and 5"),
    (lambda d: d["characters"][0].update(colors={"primary": "green", "secondary": "#fff000", "accent": "#fff000"}), "colors.primary must be a hex"),
    (lambda d: d["characters"][0].pop("colors"), "colors must be an object"),
    (lambda d: d["characters"][0].update(personality=["only one"]), "personality"),
    (lambda d: d.update(pages=d["pages"][:2]), "pages must have between"),
    (lambda d: d["pages"][0].update(text=""), "pages[0].text is missing"),
    (lambda d: d["pages"][0].update(text="x" * 2000), "too long"),
    (lambda d: d.update(questions="why?"), "questions must be a list"),
    (lambda d: d["characters"][0].update(name=5), "must be a string"),
])
def test_invalid_stories_give_messages_the_model_can_act_on(good, mutate, message):
    mutate(good)
    with pytest.raises(schema.StoryError) as e:
        schema.parse(good)
    assert message in str(e.value)


def test_top_level_must_be_an_object():
    with pytest.raises(schema.StoryError):
        schema.parse(["a story"])


# ---- svg sanitiser ------------------------------------------------------------------------------------------
def test_safe_shapes_survive_and_get_a_namespace():
    out = svg.sanitize('<svg viewBox="0 0 200 200"><g><circle cx="10" cy="10" r="5" fill="#fff"/><path d="M0 0 L10 10 Z" stroke="red"/></g></svg>')
    assert out and "<circle" in out and "<path" in out and 'xmlns="http://www.w3.org/2000/svg"' in out and 'role="img"' in out


@pytest.mark.parametrize("evil", [
    '<svg><script>alert(1)</script><circle r="5"/></svg>',
    '<svg><circle r="5" onload="alert(1)" onclick="x()"/></svg>',
    '<svg><foreignObject><div>hi</div></foreignObject><circle r="5"/></svg>',
    '<svg><image href="http://evil.test/x.png"/><circle r="5"/></svg>',
    '<svg><a href="javascript:alert(1)"><circle r="5"/></a></svg>',
    '<svg><style>circle{fill:url(http://evil.test)}</style><circle r="5"/></svg>',
    '<svg><circle r="5" fill="url(http://evil.test/x)"/></svg>',
    '<svg><circle r="5" style="fill:red"/><use href="#a"/></svg>',
])
def test_dangerous_markup_is_removed(evil):
    out = svg.sanitize(evil) or ""
    for bad in ("script", "onload", "onclick", "foreignObject", "http://evil", "javascript", "style", "<use", "<image", "<a "):
        assert bad.lower() not in out.lower(), (bad, out)


@pytest.mark.parametrize("bad", [
    None, "", "not svg at all", "<svg><circle", "<div>no</div>", "<svg></svg>",
    '<!DOCTYPE svg [<!ENTITY x "boom">]><svg><circle r="5">&x;</circle></svg>',
    "<svg>" + "<circle r='1'/>" * 500 + "</svg>", "<svg>" + "a" * 30_000 + "</svg>",
])
def test_unusable_svg_is_rejected(bad):
    assert svg.sanitize(bad) is None


def test_gradient_ids_are_prefixed_so_two_characters_cannot_clash():
    raw = '<svg><defs><linearGradient id="g"><stop offset="0" stop-color="#fff"/></linearGradient></defs><rect width="9" height="9" fill="url(#g)"/></svg>'
    a, b = svg.sanitize(raw, "c0"), svg.sanitize(raw, "c1")
    assert 'id="c0-g"' in a and 'fill="url(#c0-g)"' in a and 'id="c1-g"' in b


# ---- renderer ------------------------------------------------------------------------------------------------------
class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.attrs = [], []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attrs += [k for k, _ in attrs]


def test_page_contains_characters_story_moral_and_questions(good):
    page = render.render(schema.parse(good))
    for expected in ("Pip the Baker Dragon", "Meet the characters", "Pip", "Mo", "small green dragon", "A flour-dusted red apron",
                     "Page 6", "The End", "Sharing what you love", "What would you bake for a friend?", "Let&#x27;s see what happens!"):
        assert expected in page, expected
    assert page.count('class="card"') == 2 and page.count('class="page"') == 6
    assert "<svg" in page  # model's portrait for Pip, generated avatar for Mo
    assert re.search(r'<title>Pip the Baker Dragon</title>', page)


def test_page_is_self_contained_and_script_free(good):
    page = render.render(schema.parse(good))
    p = Tags()
    p.feed(page)
    assert "script" not in p.tags and "iframe" not in p.tags and "link" not in p.tags and "img" not in p.tags
    assert not [a for a in p.attrs if a.startswith("on")]
    assert "http://" not in page.replace("http://www.w3.org/2000/svg", "") and "https://" not in page
    assert "Content-Security-Policy" in page and "default-src 'none'" in page


def test_text_from_the_model_is_escaped(good):
    good["title"] = "<script>alert('t')</script>"
    good["characters"][0]["name"] = '"><img src=x onerror=alert(1)>'
    good["characters"][0]["svg"] = '<svg><script>alert(2)</script><circle cx="5" cy="5" r="5"/></svg>'
    good["pages"][0]["text"] = "<b>bold</b> & <i>x</i>"
    page = render.render(schema.parse(good))
    assert "<script>" not in page and "<img" not in page and "<b>" not in page
    assert "&lt;script&gt;alert(&#x27;t&#x27;)&lt;/script&gt;" in page                 # the title, escaped
    assert "&quot;&gt;&lt;img src=x onerror=alert(1)&gt;" in page                        # the name, escaped
    assert "&lt;b&gt;bold&lt;/b&gt; &amp; &lt;i&gt;x&lt;/i&gt;" in page


def test_missing_or_hostile_svg_falls_back_to_a_palette_avatar(good):
    good["characters"][0]["svg"] = "<svg><script>x</script></svg>"
    page = render.render(schema.parse(good))
    assert page.count('class="avatar"') == 2          # both characters got the generated face
    assert "#6bbf59" in page                           # drawn with Pip's palette


def test_paragraphs_split_on_blank_lines():
    assert render.paragraphs("One.\n\nTwo.\nThree.") == "<p>One.</p><p>Two.</p><p>Three.</p>"
