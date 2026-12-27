import re
from pathlib import Path


def worktree_slug(root: Path) -> str:
    """The worktree name reduced to a valid Docker image name part."""
    slug = re.sub(r"[^a-z0-9_-]+", "-", root.name.lower()).strip("-_") or "root"
    output = []
    index = 0
    while index < len(slug):
        if slug[index] not in "-_":
            output.append(slug[index])
            index += 1
            continue
        end = index
        while end < len(slug) and slug[end] in "-_":
            end += 1
        separator = slug[index:end]
        if "-" not in separator and len(separator) <= 2:
            output.append(separator)
        elif "-" not in separator:
            output.append("-")
        else:
            output.append("-")
        index = end
    return "".join(output)
