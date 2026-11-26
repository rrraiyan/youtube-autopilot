"""The relevance gate in pick_clip / pick_image, with a fake scorer (no model is loaded)."""
import httpx
import pytest

from autopilot import __main__ as cli
from autopilot import relevance
from autopilot.footage import Candidate, pick_clip
from autopilot.images import pick_image


def _client():
    def handler(request):
        if request.url.host == "prev":
            return httpx.Response(200, content=request.url.path.encode())  # the preview's bytes name the picture
        return httpx.Response(200, content=b"full")
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def scorer(monkeypatch):
    """Model "available"; a preview's score comes from SCORES by its path. Records every text asked."""
    table, asked = {}, []
    monkeypatch.setattr(relevance, "_load", lambda: object())

    def score(text, images):
        asked.append(text)
        return [table[p.read_bytes().decode()] for p in images]

    monkeypatch.setattr(relevance, "score", score)
    return table, asked


def _cand(n, tags):
    return Candidate(f"pixabay_{n}.mp4", set(tags), 20.0, f"https://cdn/{n}.mp4", f"page{n}", f"user{n}", f"https://prev/{n}.jpg")


def _rec(n, words):
    return {
        "key": f"commons_{n}.jpg", "url": f"https://cdn/{n}.jpg", "page_url": f"page{n}", "author": "a", "licence": "CC0",
        "words": set(words), "title_words": set(words), "preview": f"https://prev/{n}.jpg",
    }


def test_low_score_clip_rejected_even_when_words_match(tmp_path, scorer):
    table, asked = scorer
    table.update({"/1.jpg": 0.12})
    assert pick_clip([_cand(1, ["nile", "river"])], {"nile"}, set(), tmp_path, _client(), describe="the Nile at dawn") is None
    assert asked == ["the Nile at dawn"]  # the picture description, not the bare words
    assert relevance.STATS == {"scored": 1, "rejected": 1, "unjudged": 0}
    assert not (tmp_path / "pixabay_1.mp4").exists()  # never downloaded


def test_higher_score_beats_word_order_and_ties_keep_order(tmp_path, scorer):
    table, _ = scorer
    table.update({"/1.jpg": 0.25, "/2.jpg": 0.31, "/3.jpg": 0.31})
    cands = [_cand(1, ["ship", "lock"]), _cand(2, ["ship"]), _cand(3, ["ship"])]
    clip = pick_clip(cands, {"ship", "lock"}, set(), tmp_path, _client(), describe="ship in a lock")
    assert clip.path.name == "pixabay_2.mp4"  # 0.31 beats the 0.25 that matched more words; 2 before 3 on a tie
    assert relevance.STATS == {"scored": 3, "rejected": 0, "unjudged": 0}


def test_photo_gate_rejects_and_ranks(tmp_path, scorer):
    table, _ = scorer
    table.update({"/1.jpg": 0.10, "/2.jpg": 0.22, "/3.jpg": 0.30})
    records = [_rec(1, ["library", "alexandria"]), _rec(2, ["library"]), _rec(3, ["library"])]
    clip = pick_image(records, {"library"}, set(), tmp_path, _client(), describe="a library")
    assert clip.path.name == "commons_3.jpg"
    assert relevance.STATS == {"scored": 3, "rejected": 1, "unjudged": 0}
    assert pick_image(records[:1], {"library"}, set(), tmp_path, _client(), describe="a library") is None


def test_candidate_without_a_preview_is_not_judged_and_goes_last(tmp_path, scorer):
    table, _ = scorer
    table.update({"/2.jpg": 0.30})
    bare = _cand(1, ["ship"])
    bare.preview = ""
    clip = pick_clip([bare, _cand(2, ["ship"])], {"ship"}, set(), tmp_path, _client(), describe="ship")
    assert clip.path.name == "pixabay_2.mp4"


def test_unavailable_scorer_behaves_as_today(tmp_path):  # the autouse fixture makes the model unavailable
    cands = [_cand(1, ["city"]), _cand(2, ["ship", "lock"])]
    assert pick_clip(cands, {"ship", "lock"}, set(), tmp_path, _client(), describe="ship in a lock").path.name == "pixabay_2.mp4"
    assert relevance.STATS == {"scored": 0, "rejected": 0, "unjudged": 0}


def test_no_describe_means_no_scoring(tmp_path, scorer):
    _, asked = scorer
    assert pick_clip([_cand(1, ["ship"])], {"ship"}, set(), tmp_path, _client()).path.name == "pixabay_1.mp4"
    assert asked == []


def test_choose_finder_passes_the_description(tmp_path, scorer, monkeypatch):
    table, asked = scorer
    table.update({"/1.jpg": 0.30})
    monkeypatch.setattr(cli, "pixabay_candidates", lambda q, cache, key, client: [_cand(1, ["nile"])])
    find = cli.choose_finder({"PIXABAY_API_KEY": "k"}, tmp_path, _client())
    assert find("the Nile at dawn", {"nile"}, set()).path.name == "pixabay_1.mp4"
    assert asked == ["the Nile at dawn", relevance.TEXT_PROBE]  # the description first, then the text check


def test_maps_and_ai_pictures_are_not_scored(tmp_path, scorer, monkeypatch):
    _, asked = scorer
    drawn = tmp_path / "egypt.png"
    drawn.write_bytes(b"x")
    ai = tmp_path / "ai.jpg"
    ai.write_bytes(b"x")
    monkeypatch.setattr(cli, "map_clip", lambda name, cache, client: cli.Clip(drawn, "u", "a", 1e9, frozenset()))
    monkeypatch.setattr(cli.aiimage, "generate", lambda *a, **k: ai)
    assert cli.map_finder(tmp_path, _client())("Egypt") is not None
    assert cli.ai_finder({"CLOUDFLARE_ACCOUNT_ID": "a", "CLOUDFLARE_AI_TOKEN": "t"}, tmp_path, _client())("a stone hall") is not None
    assert asked == [] and relevance.STATS == {"scored": 0, "rejected": 0, "unjudged": 0}


def test_counts_reach_metadata_and_the_summary(tmp_path, capsys):
    import json

    from autopilot.models import Claim, Section, Short, Script, Source
    from autopilot.package import write_package

    script = Script("t", "T", "Desc", [], "TH", [Section("n", "q", [Claim("c", "http://a", "q")])], [Short("a b")])
    write_package(tmp_path, script, [Source("http://a", "A", "t")], [], [], relevance={"scored": 12, "rejected": 4})
    assert json.loads((tmp_path / "metadata.json").read_text(encoding="utf-8"))["relevance"] == {"scored": 12, "rejected": 4}
    cli._print_fallbacks(tmp_path)
    assert "Relevance: 12 candidates scored, 4 rejected" in capsys.readouterr().out


def test_a_refused_preview_is_not_retried_or_waited_for(tmp_path):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(429, headers={"Retry-After": "600"})

    assert relevance._preview("https://upload.wikimedia.org/x.jpg", tmp_path, httpx.Client(transport=httpx.MockTransport(handler))) is None
    assert len(calls) == 1


def test_retry_after_is_capped():
    from autopilot.research import MAX_WAIT, get

    answers = [httpx.Response(429, headers={"Retry-After": "600"}), httpx.Response(200)]
    waited = []
    get(httpx.Client(transport=httpx.MockTransport(lambda r: answers.pop(0))), "https://example.org/", sleep=waited.append)
    assert waited == [MAX_WAIT]


def test_only_the_top_eight_are_scored(tmp_path, scorer):
    table, asked = scorer
    table.update({f"/{n}.jpg": 0.30 for n in range(12)})
    gated = relevance.gate("x", [_cand(n, ["a"]) for n in range(12)], lambda c: c.preview, tmp_path, _client())
    assert [c.key for c in gated] == [f"pixabay_{n}.mp4" for n in range(8)]
    assert relevance.STATS["scored"] == 8


def _no_previews_client():
    return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))


def test_when_every_preview_fails_nothing_wins_and_they_are_counted(tmp_path, scorer):
    cands = [_cand(1, ["ship"]), _cand(2, ["ship"])]
    assert relevance.gate("ship", cands, lambda c: c.preview, tmp_path, _no_previews_client()) == []
    assert relevance.STATS["unjudged"] == 2
    assert pick_clip(cands, {"ship"}, set(), tmp_path, _no_previews_client(), describe="ship") is None


def test_unjudged_never_win_when_no_scored_candidate_passes(tmp_path, scorer):
    table, _ = scorer
    table.update({"/2.jpg": 0.05})  # scored, but below MIN_RELEVANCE
    bare = _cand(1, ["ship"])
    bare.preview = ""
    assert pick_clip([bare, _cand(2, ["ship"])], {"ship"}, set(), tmp_path, _client(), describe="ship") is None
    assert relevance.STATS == {"scored": 1, "rejected": 1, "unjudged": 1}


def test_metadata_carries_the_full_relevance_status(tmp_path, monkeypatch):
    import json

    from autopilot.models import Claim, Section, Short, Script, Source
    from autopilot.package import write_package

    monkeypatch.setattr(relevance, "_state", {"model": None, "reason": "RuntimeError: boom"})
    script = Script("t", "T", "Desc", [], "TH", [Section("n", "q", [Claim("c", "http://a", "q")])], [Short("a b")])
    write_package(tmp_path, script, [Source("http://a", "A", "t")], [], [], relevance={**relevance.STATS, **relevance.status()})
    meta = json.loads((tmp_path / "metadata.json").read_text(encoding="utf-8"))["relevance"]
    assert meta == {"scored": 0, "rejected": 0, "unjudged": 0, "available": False, "reason": "RuntimeError: boom"}


@pytest.fixture
def text_scorer(monkeypatch):
    """Model "available"; scores come from {(text, preview path): value}. A text missing from the table gives None."""
    table, asked = {}, []
    monkeypatch.setattr(relevance, "_load", lambda: object())

    def score(text, images):
        asked.append(text)
        values = [table.get((text, p.read_bytes().decode())) for p in images]
        return None if None in values else values

    monkeypatch.setattr(relevance, "score", score)
    return table, asked


def test_a_picture_that_looks_more_like_text_is_rejected(tmp_path, text_scorer):
    table, asked = text_scorer
    table.update({("a harbour", "/1.jpg"): 0.25, ("a harbour", "/2.jpg"): 0.25,
                  (relevance.TEXT_PROBE, "/1.jpg"): 0.30, (relevance.TEXT_PROBE, "/2.jpg"): 0.18})
    cands = [_cand(1, ["harbour"]), _cand(2, ["harbour"])]
    gated = relevance.gate("a harbour", cands, lambda c: c.preview, tmp_path, _client())
    assert [c.key for c in gated] == ["pixabay_2.mp4"]
    assert asked == ["a harbour", relevance.TEXT_PROBE]
    assert relevance.STATS == {"scored": 2, "rejected": 1, "unjudged": 0}


def test_a_description_about_text_skips_the_text_check(tmp_path, text_scorer):
    table, asked = text_scorer
    table.update({("ancient scrolls in a library", "/1.jpg"): 0.25, (relevance.TEXT_PROBE, "/1.jpg"): 0.30})
    gated = relevance.gate("ancient scrolls in a library", [_cand(1, ["scroll"])], lambda c: c.preview, tmp_path, _client())
    assert [c.key for c in gated] == ["pixabay_1.mp4"]
    assert asked == ["ancient scrolls in a library"]
    assert relevance.STATS["rejected"] == 0


def test_an_unavailable_text_check_keeps_the_picture(tmp_path, text_scorer):
    table, asked = text_scorer
    table.update({("a harbour", "/1.jpg"): 0.25})  # no probe value: the fake returns None
    gated = relevance.gate("a harbour", [_cand(1, ["harbour"])], lambda c: c.preview, tmp_path, _client())
    assert [c.key for c in gated] == ["pixabay_1.mp4"]
    assert asked == ["a harbour", relevance.TEXT_PROBE]
    assert relevance.STATS["rejected"] == 0


def test_the_text_check_is_not_asked_when_nothing_passed(tmp_path, text_scorer):
    table, asked = text_scorer
    table.update({("a harbour", "/1.jpg"): 0.10})
    assert relevance.gate("a harbour", [_cand(1, ["harbour"])], lambda c: c.preview, tmp_path, _client()) == []
    assert asked == ["a harbour"]


def _counting_client(fetched):
    def handler(request):
        fetched.append(request.url.path)
        return httpx.Response(200, content=request.url.path.encode())
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_a_second_batch_is_looked_at_when_the_first_all_fail(tmp_path, scorer):
    table, _ = scorer
    table.update({f"/{n}.jpg": 0.10 for n in range(8)})
    table["/8.jpg"] = 0.25
    gated = relevance.gate("x", [_cand(n, ["a"]) for n in range(9)], lambda c: c.preview, tmp_path, _client())
    assert [c.key for c in gated] == ["pixabay_8.mp4"]
    assert relevance.STATS == {"scored": 9, "rejected": 8, "unjudged": 0}


def test_the_second_batch_is_not_fetched_when_the_first_has_a_pass(tmp_path, scorer):
    table, _ = scorer
    table.update({f"/{n}.jpg": 0.10 for n in range(9)})
    table["/3.jpg"] = 0.30
    fetched = []
    gated = relevance.gate("x", [_cand(n, ["a"]) for n in range(9)], lambda c: c.preview, tmp_path, _counting_client(fetched))
    assert [c.key for c in gated] == ["pixabay_3.mp4"]
    assert "/8.jpg" not in fetched and len(fetched) == 8


def test_at_most_sixteen_are_looked_at(tmp_path, scorer):
    table, _ = scorer
    table.update({f"/{n}.jpg": 0.10 for n in range(20)})
    fetched = []
    assert relevance.gate("x", [_cand(n, ["a"]) for n in range(20)], lambda c: c.preview, tmp_path, _counting_client(fetched)) == []
    assert len(fetched) == 16
    assert relevance.STATS["scored"] == 16


def test_pictures_of_text_in_the_first_batch_do_not_count_as_passing(tmp_path, text_scorer):
    table, _ = text_scorer
    for n in range(8):
        table[("a harbour", f"/{n}.jpg")] = 0.25
        table[(relevance.TEXT_PROBE, f"/{n}.jpg")] = 0.30  # all look like writing
    table[("a harbour", "/8.jpg")] = 0.25
    table[(relevance.TEXT_PROBE, "/8.jpg")] = 0.10
    gated = relevance.gate("a harbour", [_cand(n, ["harbour"]) for n in range(9)], lambda c: c.preview, tmp_path, _client())
    assert [c.key for c in gated] == ["pixabay_8.mp4"]


def test_a_failed_preview_in_the_first_batch_does_not_stop_the_second(tmp_path, scorer):
    table, _ = scorer
    table.update({f"/{n}.jpg": 0.10 for n in range(8)})
    table["/8.jpg"] = 0.25
    gated = relevance.gate("x", [_cand(n, ["a"]) for n in range(9)], lambda c: c.preview if n_of(c) != 0 else "", tmp_path, _client())
    assert [c.key for c in gated] == ["pixabay_8.mp4", "pixabay_0.mp4"]  # the unjudged one follows the pass
    assert relevance.STATS["unjudged"] == 1


def n_of(c):
    return int(c.key.split("_")[1].split(".")[0])


def test_a_description_about_maps_skips_the_text_check(tmp_path, text_scorer):
    table, asked = text_scorer
    table.update({("maps of the Roman empire", "/1.jpg"): 0.25, (relevance.TEXT_PROBE, "/1.jpg"): 0.30})
    gated = relevance.gate("maps of the Roman empire", [_cand(1, ["map"])], lambda c: c.preview, tmp_path, _client())
    assert [c.key for c in gated] == ["pixabay_1.mp4"]
    assert asked == ["maps of the Roman empire"]


def test_a_description_about_hieroglyphs_skips_the_text_check(tmp_path, text_scorer):
    table, asked = text_scorer
    table.update({("hieroglyphs on a temple wall", "/1.jpg"): 0.25, (relevance.TEXT_PROBE, "/1.jpg"): 0.30})
    gated = relevance.gate("hieroglyphs on a temple wall", [_cand(1, ["hieroglyph"])], lambda c: c.preview, tmp_path, _client())
    assert [c.key for c in gated] == ["pixabay_1.mp4"]
    assert asked == ["hieroglyphs on a temple wall"]
