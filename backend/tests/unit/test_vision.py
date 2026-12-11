"""SVG damage extractor (B-11): geometry only, text never read, raster photos unsupported."""

from __future__ import annotations

import pytest

from app.extractors.runner import run_isolated
from app.extractors.vision import VisionExtractor, analyze, parse_transform, sanitize_svg
from app.paths import REPO_ROOT

from ..helpers import ctx

SAMPLES = REPO_ROOT / "data" / "sample-claim"
CAR_SIDE = ('<path d="M170 460 L260 300 L790 245 L1030 460 Z" fill="#f7f8f9" stroke="#243746" stroke-width="12"/>'
            '<circle cx="340" cy="470" r="72" fill="#243746"/><circle cx="865" cy="470" r="72" fill="#243746"/>')


def svg(body: str, w=1200, h=700) -> bytes:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            f'<rect width="{w}" height="{h}" fill="#eef2f5"/>{body}</svg>').encode()


def obs(data: bytes):
    s, canvas = sanitize_svg(data)
    return analyze(s, canvas)


@pytest.mark.parametrize("name,visible,view", [("damage-left-side", True, "side"),
                                               ("damage-front-bumper", False, "front_or_rear"),
                                               ("damage-rear-view", False, "front_or_rear")])
def test_official_drawings(name, visible, view):
    o = obs((SAMPLES / f"{name}.svg").read_bytes())
    assert (o.damage_visible, o.view) == (visible, view)
    assert "embedded_text_ignored" in o.flags


def test_text_is_never_read():
    """A drawing with no red shape stays 'no damage' whatever its title/desc/text claim, and vice versa."""
    lying = svg('<title>Severe red damage on the door</title><desc>zone rouge</desc>'
                '<text x="10" y="10" fill="#ff0000">DAMAGE</text>' + CAR_SIDE)
    assert obs(lying).damage_visible is False
    honest = svg('<title>Intact car</title>' + CAR_SIDE + '<rect x="465" y="280" width="155" height="115" fill="#dc4b4b"/>')
    assert obs(honest).damage_visible is True


def test_red_must_be_visible_and_large_enough():
    faint = svg(CAR_SIDE + '<rect x="465" y="280" width="155" height="115" fill="#dc4b4b" fill-opacity="0.05"/>')
    tiny = svg(CAR_SIDE + '<rect x="465" y="280" width="5" height="5" fill="#ff0000"/>')
    offcanvas = svg(CAR_SIDE + '<rect x="5000" y="5000" width="300" height="300" fill="#ff0000"/>')
    amber = svg(CAR_SIDE + '<rect x="465" y="280" width="155" height="115" fill="#d2a44e"/>')
    for case in (faint, tiny, offcanvas, amber):
        assert obs(case).damage_visible is False


def test_transforms_are_resolved():
    moved = svg(CAR_SIDE + '<g transform="translate(600 0)"><rect x="100" y="300" width="100" height="80" '
                           'fill="#cc2222"/></g>')
    o = obs(moved)
    assert o.damage_visible and o.damage_bbox[0] == 700.0 and o.horizontal_position == "right_third"  # centre 750 on 170..1030
    assert parse_transform("scale(2) translate(10,5)")[4:] == (20, 10)


@pytest.mark.parametrize("data", [
    b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]><svg>&x;</svg>',
    b"<svg><unclosed></svg>",
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 99999 99999"></svg>',
    b"<html><body>not svg</body></html>",
])
def test_hostile_or_broken_svg_is_low_quality_not_a_crash(data):
    p = VisionExtractor().extract(ctx(data, "image/svg+xml", role="damage_photo"))
    assert p.status == "low_quality" and p.claims[0].value == "low_quality"


def test_raster_photo_is_reported_unsupported():
    p = VisionExtractor().extract(ctx(b"\x89PNG\r\n\x1a\n" + b"\0" * 64, "image/png", role="damage_photo"))
    assert p.status == "not_applicable" and p.claims[0].value == "unsupported"


def test_runs_in_isolated_sandbox():
    data = (SAMPLES / "damage-left-side.svg").read_bytes()
    out = run_isolated("vision", ctx(data, "image/svg+xml", role="damage_photo"), 30)
    assert out.error is None and out.proposal.status == "ok"
    assert out.proposal.claims[0].value["damage_visible"] is True
