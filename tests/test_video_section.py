"""The video section ships visible in the static HTML, with a poster cut from the demo video."""

import json
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


class _Collect(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.by_id: dict[str, dict[str, str | None]] = {}
        self.imgs_in_poster: list[dict[str, str | None]] = []
        self._in_poster = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if a.get("id"):
            self.by_id[str(a["id"])] = {"_tag": tag, **a}
        if a.get("id") == "video-poster":
            self._in_poster = True
        elif tag == "img" and self._in_poster:
            self.imgs_in_poster.append(a)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self._in_poster = False


def _page() -> _Collect:
    p = _Collect()
    p.feed((WEB / "index.html").read_text(encoding="utf-8"))
    return p


def test_video_section_is_not_hidden_in_static_html() -> None:
    section = _page().by_id["video"]
    assert section["_tag"] == "section"
    assert "hidden" not in section


def test_video_poster_is_a_shipped_image_with_its_size() -> None:
    page = _page()
    assert page.by_id["video-poster"]["_tag"] == "a"
    (img,) = page.imgs_in_poster
    src = str(img["src"]).split("?")[0].lstrip("/")
    assert (WEB / src).is_file()
    assert img.get("width") and img.get("height")


def test_video_strings_exist_in_both_languages() -> None:
    en = json.loads((WEB / "i18n" / "en.json").read_text(encoding="utf-8"))
    ms = json.loads((WEB / "i18n" / "ms.json").read_text(encoding="utf-8"))
    for key in ("video.title", "video.lede", "video.watch"):
        assert en[key] and ms[key]
