"""Bangla on screen: Bangla text gets a font that has Bengali letters (Arial shows empty boxes)."""
from pathlib import Path

from autopilot import captions, render
from autopilot.render import Overlay, Shot

BN = "আম্মু বলল, ক্ষমা চাও!"


def fake_fonts(tmp_path, monkeypatch):
    bn, latin = tmp_path / "bangla.ttf", tmp_path / "latin.ttf"
    bn.write_bytes(b"x")
    latin.write_bytes(b"x")
    monkeypatch.setattr(captions, "BANGLA_FONTS", ((bn, "Bangla Sans"),))
    monkeypatch.setattr(captions, "FONTS", ((latin, "Latin Sans"),))
    return bn, latin


def test_bangla_is_detected():
    assert captions.is_bangla(BN)
    assert captions.is_bangla("meeting টা offline")
    assert not captions.is_bangla("Hello, world!")
    assert not captions.is_bangla("")


def test_bangla_text_gets_a_bangla_font(tmp_path, monkeypatch):
    bn, latin = fake_fonts(tmp_path, monkeypatch)
    assert captions.font(BN) == ("Bangla Sans", tmp_path)
    assert captions.font("Hello") == ("Latin Sans", tmp_path)
    assert captions.font_file(BN, [latin]) == bn
    assert captions.font_file("Hello", [latin]) == latin


def test_no_bangla_font_falls_back(tmp_path, monkeypatch):
    latin = tmp_path / "latin.ttf"
    latin.write_bytes(b"x")
    monkeypatch.setattr(captions, "BANGLA_FONTS", ((tmp_path / "missing.ttf", "Gone"),))
    assert captions.font_file(BN, [latin]) == latin


def test_overlays_choose_font_per_text(tmp_path, monkeypatch):
    bn, latin = fake_fonts(tmp_path, monkeypatch)
    monkeypatch.setattr(render, "BOLD_FONTS", (latin,))
    seen = {}
    monkeypatch.setattr(render, "_run", lambda args, cwd: seen.setdefault("graph", args[args.index("-filter_complex") + 1]))
    voice = tmp_path / "v.wav"
    voice.write_bytes(b"")
    overlays = [Overlay(0, 1, BN, "title"), Overlay(1, 2, "Part 1", "label")]
    render.render_window(voice, 0, 2, [Shot(0, 2, None)], overlays, "", tmp_path / "out.mp4", vertical=True)
    draws = [p for p in seen["graph"].split(";") if "drawtext" in p]
    assert "bangla.ttf" in draws[0] and "latin.ttf" in draws[1]
