import subprocess
from typing import Any

import pytest
from devlib import test_history

from tests.support import docs_shots
from tests.support.docs_shots import (
    IMAGES,
    ROOT,
    SETTLE,
    UNSCROLL_SWITCHES,
    ShotError,
    check_name,
    clip,
    fixed_queue,
    images_dir,
    shot,
)

VIEW = {"width": 1600, "height": 900}
BAR = {"x": 0, "y": 0, "width": 1600, "height": 64}
BUTTON = {"x": 100.4, "y": 200.6, "width": 50, "height": 30}
OTHER = {"x": 300, "y": 250, "width": 40, "height": 20}


@pytest.mark.parametrize("record", [True, False])
def test_docs_shots_passes_its_suite_to_e2e(load_script, tmp_path, monkeypatch, record):
    script = load_script("docs-shots")
    monkeypatch.setattr(script, "IMAGES", tmp_path / "images")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("BWTIDY_TEST_HISTORY", "1" if record else "0")
    monkeypatch.setenv(test_history.RUN, "parent")
    monkeypatch.setenv(test_history.SPOOL, str(tmp_path))
    monkeypatch.delenv(test_history.SUITE, raising=False)
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs["env"]))
        return subprocess.CompletedProcess(command, 3)

    monkeypatch.setattr(subprocess, "run", run)
    assert script.main(["-k", "more_menu"]) == 3
    [(command, env)] = calls
    assert command == [str(script.SCRIPTS / "e2e"), "tests/e2e/docs", "-k", "more_menu"]
    assert env[test_history.RUN] == "parent"
    assert env[test_history.SPOOL] == str(tmp_path)
    if record:
        assert env[test_history.SUITE] == "docs"
    else:
        assert test_history.SUITE not in env


def test_the_images_go_to_docs_images():
    assert IMAGES == ROOT / "docs" / "images"


def test_the_shots_go_to_the_directory_the_script_names_else_to_docs_images(monkeypatch, tmp_path):
    monkeypatch.delenv("BWTIDY_DOCS_SHOTS_DIR", raising=False)
    assert images_dir() == IMAGES
    monkeypatch.setenv("BWTIDY_DOCS_SHOTS_DIR", str(tmp_path))
    assert images_dir() == tmp_path


def test_a_window_is_the_viewport():
    assert clip("window", [("button", BUTTON)], VIEW) == {
        "x": 0,
        "y": 0,
        "width": 1600,
        "height": 900,
    }


def test_a_band_takes_the_full_width_and_the_margin_above_and_below():
    assert clip("band", [("button", BUTTON)], VIEW, 10) == {
        "x": 0,
        "y": 190,
        "width": 1600,
        "height": 51,
    }


def test_a_band_takes_two_margins():
    rect = clip("band", [("button", BUTTON), ("other", OTHER)], VIEW, (20, 5))
    assert rect == {"x": 0, "y": 180, "width": 1600, "height": 95}


def test_a_box_is_the_union_plus_the_margin_on_every_side():
    rect = clip("box", [("button", BUTTON), ("other", OTHER)], VIEW, 8)
    assert rect == {"x": 92, "y": 192, "width": 256, "height": 86}


def test_the_rectangle_is_clamped_to_the_viewport():
    assert clip("band", [("bar", BAR)], VIEW, 8) == {"x": 0, "y": 0, "width": 1600, "height": 72}
    corner = {"x": 1580, "y": 880, "width": 20, "height": 20}
    assert clip("box", [("corner", corner)], VIEW, 16) == {
        "x": 1564,
        "y": 864,
        "width": 36,
        "height": 36,
    }


@pytest.mark.parametrize(
    "box",
    [
        {"x": 1590, "y": 10, "width": 20, "height": 20},
        {"x": 10, "y": -30, "width": 20, "height": 20},
        {"x": 10, "y": 1000, "width": 20, "height": 20},
    ],
)
def test_an_element_outside_the_viewport_is_an_error_with_its_name(box):
    for frame in ("window", "band", "box"):
        with pytest.raises(ShotError, match="the menu button is outside the viewport"):
            clip(frame, [("button", BUTTON), ("the menu button", box)], VIEW)


def test_a_hidden_element_is_an_error_with_its_name():
    with pytest.raises(ShotError, match="the dialog is not visible"):
        clip("box", [("the dialog", None)], VIEW)


def test_a_band_or_box_needs_an_element():
    for frame in ("band", "box"):
        with pytest.raises(ShotError, match="at least one element"):
            clip(frame, [], VIEW)


def test_only_a_band_takes_two_margins():
    with pytest.raises(ShotError, match="only a band"):
        clip("box", [("button", BUTTON)], VIEW, (4, 8))


def test_an_unknown_frame_is_an_error():
    frame: Any = "page"
    with pytest.raises(ShotError, match="unknown frame"):
        clip(frame, [("button", BUTTON)], VIEW)


@pytest.mark.parametrize("name", ["app-bar", "menu-2", "x"])
def test_a_name_of_lowercase_letters_digits_and_hyphens_is_taken(name):
    taken: dict[str, str] = {}
    check_name(name, "test_a", taken)
    assert taken == {name: "test_a"}


@pytest.mark.parametrize("name", ["App-bar", "app_bar", "app bar", "app.png", "", "app/bar"])
def test_any_other_name_fails(name):
    with pytest.raises(ShotError, match="lowercase letters, digits and hyphens"):
        check_name(name, "test_a", {})


def test_a_name_taken_twice_fails_with_both_tests():
    taken: dict[str, str] = {}
    check_name("app-bar", "test_x.py::test_a", taken)
    with pytest.raises(ShotError, match=r"by test_x.py::test_a and test_y.py::test_b"):
        check_name("app-bar", "test_y.py::test_b", taken)


def test_outside_a_docs_run_a_shot_does_nothing(monkeypatch):
    monkeypatch.delenv("BWTIDY_DOCS_SHOTS", raising=False)
    ## no page at all: it must not touch one
    page: Any = None
    shot(page, "Not a valid name")


class RecordingPage:
    """Stands in for a Playwright page: records the scripts it runs and the screenshot it takes."""

    viewport_size = VIEW

    def __init__(self) -> None:
        self.calls: list[str] = []

    def evaluate(self, script: str, *args: Any) -> None:
        self.calls.append(script)

    def screenshot(self, **options: Any) -> None:
        self.calls.append("screenshot")


def test_a_shot_scrolls_every_switch_back_before_it_measures(monkeypatch, tmp_path):
    monkeypatch.setenv("BWTIDY_DOCS_SHOTS", "1")
    monkeypatch.setenv("BWTIDY_DOCS_SHOTS_DIR", str(tmp_path))
    monkeypatch.setattr(docs_shots, "_taken", {})
    page: Any = RecordingPage()
    shot(page, "switches")
    calls = page.calls
    assert calls.index(UNSCROLL_SWITCHES) < calls.index(SETTLE) < calls.index("screenshot")


def test_the_switches_script_scrolls_each_switch_root_to_its_start():
    assert "document.querySelectorAll('.MuiSwitch-root')" in UNSCROLL_SWITCHES
    assert "scrollTo(0, 0)" in UNSCROLL_SWITCHES


def test_pending_edits_keep_their_times_as_the_queue_grows_even_in_one_second():
    times = ["2026-11-17T09:41:12Z", "2026-11-17T09:41:35Z"]
    entries = [
        {"id": 1, "createdAt": "2026-12-01T12:00:00Z", "summary": "Rename"},
        {"id": 2, "createdAt": "2026-12-01T12:00:00Z", "summary": "Merge"},
    ]
    first = {"id": 1, "createdAt": times[0], "summary": "Rename"}
    second = {"id": 2, "createdAt": times[1], "summary": "Merge"}
    assert fixed_queue([], times) == []
    assert fixed_queue(entries[:1], times) == [first]
    assert fixed_queue(entries, times) == [first, second]
