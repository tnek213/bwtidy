"""TESTED of bw/server_version.py is a Vaultwarden the repo really tests with: the Vaultwarden
image that compose.dev.yaml and compose.demo.yaml pin is never older than it."""

import re

import pytest
from devlib.paths import ROOT

from bwtidy.bw.server_version import TESTED, parse_release

FILES = ["compose.dev.yaml", "compose.demo.yaml"]
## the image's tag, in a plain image line or as the default of ${VARIABLE:-image}
IMAGE = re.compile(r"vaultwarden/server:([^\s@}]+)")


def tags(text: str) -> list[str]:
    return IMAGE.findall(text)


@pytest.mark.parametrize("name", FILES)
def test_the_vaultwarden_pin_is_not_older_than_tested(name: str):
    found = tags((ROOT / name).read_text())
    assert found, f"{name} names no vaultwarden/server image"
    for tag in found:
        release = parse_release(tag)
        assert release is not None, f"{name} pins vaultwarden/server:{tag}, not a release"
        assert release >= TESTED, (
            f"{name} pins Vaultwarden {tag}, older than TESTED in bw/server_version.py"
        )


def test_the_tags_are_found_in_both_spellings():
    text = (
        "image: ${BWTIDY_VW_IMAGE:-vaultwarden/server:1.37.5}\n"
        "image: vaultwarden/server:1.38.0@sha256:" + "0" * 64 + "\n"
    )
    assert tags(text) == ["1.37.5", "1.38.0"]
