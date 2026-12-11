import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_license_file_is_mit():
    assert (ROOT / "LICENSE").read_text().startswith("MIT License")


def test_python_projects_declare_mit():
    for name in ("backend", "demo"):
        data = tomllib.loads((ROOT / name / "pyproject.toml").read_text())
        assert data["project"]["license"] == "MIT"


def test_frontend_declares_mit():
    data = json.loads((ROOT / "frontend" / "package.json").read_text())
    assert data["license"] == "MIT"


def test_image_labels_say_mit():
    text = (ROOT / ".github" / "workflows" / "image.yml").read_text()
    assert text.count("org.opencontainers.image.licenses=MIT") == 2
    assert "org.opencontainers.image.licenses=AGPL" not in text
