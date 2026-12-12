"""Turn a model-written SVG into a safe one (or nothing).

An SVG can carry scripts, event handlers, external images and styles, so the model's markup is never inserted as-is:
it is parsed, only allow-listed elements and attributes survive, and the result is re-serialised by us.
Anything we cannot make safe is dropped and the renderer draws a generated avatar instead.
"""
import re
import xml.etree.ElementTree as ET

SVG_NS = "http://www.w3.org/2000/svg"
MAX_BYTES = 20_000
MAX_ELEMENTS = 200

TAGS = {"svg", "g", "defs", "linearGradient", "radialGradient", "stop", "circle", "ellipse", "rect", "line",
        "polyline", "polygon", "path"}
ATTRS = {"viewBox", "x", "y", "cx", "cy", "r", "rx", "ry", "x1", "y1", "x2", "y2", "width", "height", "points", "d",
         "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "opacity", "fill-opacity",
         "stroke-opacity", "transform", "offset", "stop-color", "stop-opacity", "id", "gradientUnits",
         "fx", "fy", "fill-rule"}
NUMBERISH = re.compile(r"^[0-9eE+\-.,\s%a-zA-Z#()]*$")
PAINT = re.compile(r"^(none|currentColor|#[0-9a-fA-F]{3,8}|rgba?\([0-9.,\s%]+\)|[a-zA-Z]{3,20}|url\(#[A-Za-z][\w-]{0,40}\))$")
IDENT = re.compile(r"^[A-Za-z][\w-]{0,40}$")
PATH_DATA = re.compile(r"^[MmLlHhVvCcSsQqTtAaZz0-9eE+\-.,\s]*$")
TRANSFORM = re.compile(r"^((translate|rotate|scale|skewX|skewY)\([0-9eE+\-.,\s]*\)\s*)*$")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def sanitize(raw: str | None, prefix: str = "a") -> str | None:
    """Return safe SVG markup, or None if `raw` is missing, malformed or not worth keeping."""
    if not raw or len(raw.encode()) > MAX_BYTES:
        return None
    if re.search(r"<!\s*(DOCTYPE|ENTITY)|<\?(?!xml)", raw, re.I):  # no DTDs / entities / processing instructions
        return None
    try:
        root = ET.fromstring(raw.strip())
    except ET.ParseError:
        return None
    if _local(root.tag) != "svg":
        return None
    count = [0]

    def clean(el: ET.Element) -> ET.Element | None:
        name = _local(el.tag)
        if name not in TAGS:
            return None
        count[0] += 1
        if count[0] > MAX_ELEMENTS:
            raise ValueError("too many elements")
        out = ET.Element(name)
        for key, val in el.attrib.items():
            key = _local(key)
            if key not in ATTRS or len(val) > 2000:
                continue
            if key == "id":
                if IDENT.match(val):
                    out.set("id", f"{prefix}-{val}")
            elif key in ("fill", "stroke", "stop-color"):
                m = re.fullmatch(r"url\(#([A-Za-z][\w-]{0,40})\)", val)
                if m:
                    out.set(key, f"url(#{prefix}-{m.group(1)})")
                elif PAINT.match(val) and "url" not in val:
                    out.set(key, val)
            elif key == "d":
                if PATH_DATA.match(val):
                    out.set(key, val)
            elif key == "transform":
                if TRANSFORM.match(val):
                    out.set(key, val)
            elif NUMBERISH.match(val) and not re.search(r"javascript|data:|url|expression", val, re.I):
                out.set(key, val)
        for child in el:
            c = clean(child)
            if c is not None:
                out.append(c)
        return out

    try:
        safe = clean(root)
    except ValueError:
        return None
    if safe is None or len(safe) == 0:
        return None
    safe.set("xmlns", SVG_NS)
    safe.set("role", "img")
    safe.attrib.setdefault("viewBox", "0 0 200 200")
    return ET.tostring(safe, encoding="unicode")
