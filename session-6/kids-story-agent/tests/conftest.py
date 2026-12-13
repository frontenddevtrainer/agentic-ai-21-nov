import copy

import pytest

GOOD = {
    "title": "Pip the Baker Dragon", "tagline": "A tiny dragon with a very big oven", "age_range": "4-6",
    "moral": "Sharing what you love makes everyone happy.", "questions": ["What would you bake for a friend?"],
    "characters": [
        {"name": "Pip", "role": "hero", "kind": "small green dragon", "appearance": "Round belly and big kind eyes",
         "outfit": "A flour-dusted red apron", "personality": ["shy", "kind", "curious"], "catchphrase": "Let's see what happens!",
         "colors": {"primary": "#6BBF59", "secondary": "#f4d35e", "accent": "#ee6055"},
         "svg": '<svg viewBox="0 0 200 200"><circle cx="100" cy="110" r="70" fill="#6bbf59"/><circle cx="80" cy="97" r="6" fill="#222"/></svg>'},
        {"name": "Mo", "role": "friend", "kind": "mouse", "appearance": "Tiny and grey", "outfit": "A blue scarf",
         "personality": ["brave", "funny"], "catchphrase": "", "colors": {"primary": "#999999", "secondary": "#3366cc", "accent": "#ffcc00"}},
    ],
    "pages": [{"heading": f"Page {i + 1}", "text": f"Once upon a time {i}.\n\nThe end of the page.", "illustration": "Pip by the oven"} for i in range(6)],
}


@pytest.fixture
def good():
    return copy.deepcopy(GOOD)
