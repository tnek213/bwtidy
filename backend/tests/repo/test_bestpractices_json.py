import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FILE = ROOT / ".bestpractices.json"
STATUSES = {"Met", "Unmet", "N/A"}
## the limits of the badge site's reader (repo_json_detective.rb, Project::MAX_TEXT_LENGTH)
MAX_FILE_SIZE = 100_000
MAX_JUSTIFICATION = 8192
REPO_URL = re.compile(r"https://github\.com/tnek213/bwtidy/blob/main/([^\s#?)]+)")


def answers() -> dict:
    return json.loads(FILE.read_text())


def test_file_is_a_json_object_within_the_size_limit():
    assert isinstance(answers(), dict)
    assert len(FILE.read_bytes()) <= MAX_FILE_SIZE


def test_file_is_formatted_with_sorted_keys():
    text = FILE.read_text()
    assert text == json.dumps(answers(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def test_every_key_is_a_status_or_a_justification():
    for key in answers():
        assert key.endswith(("_status", "_justification")), key


def test_every_status_is_met_unmet_or_na():
    for key, value in answers().items():
        if key.endswith("_status"):
            assert value in STATUSES, key


def test_every_justification_has_its_status():
    data = answers()
    for key, value in data.items():
        if key.endswith("_justification"):
            assert key.removesuffix("_justification") + "_status" in data, key
            assert isinstance(value, str), key
            assert 0 < len(value.strip()) <= MAX_JUSTIFICATION, key


def test_every_repo_url_names_a_file_that_exists():
    for key, value in answers().items():
        if key.endswith("_justification"):
            for path in REPO_URL.findall(value):
                assert (ROOT / path).is_file(), f"{key}: {path}"
