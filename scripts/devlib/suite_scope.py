"""Integration and browser coverage used by the normal check tier."""

from dataclasses import dataclass, field
from pathlib import Path

from devlib.paths import ROOT

API = "backend/src/bwtidy/api/"
DEV_STACK = {
    "scripts/ci",
    "scripts/dev-vault",
    "scripts/dev-app",
    "Dockerfile",
    ".dockerignore",
    "compose.dev.yaml",
    "backend/tests/conftest.py",
}
SHARED = (
    "backend/src/bwtidy/gateway/",
    "backend/tests/support/",
    "scripts/devlib/",
    "docker/",
    "dev/fixture-",
    "dev/attachments/",
)

## the page and the script every backup holds, and the tests that run the script
RESTORE_FILES = {"docs/restore.md", "docs/restore.py"}
RESTORE_TESTS = (
    "tests/repo/test_restore_doc.py",
    "tests/repo/test_restore_doc_without_premium.py",
    "tests/unit/backups/test_collect.py",
)
RESTORE_INTEGRATION = "tests/integration/test_backup_import.py"

## Names without the test_ prefix or .py suffix. Docs tests have a docs/ prefix.
## Include routes called through the UI and helpers as well as direct requests.
API_COVERAGE = {
    "account": ("gateway", "accounts cookie_notice delete_data"),
    "backups": (
        "backup gateway reencrypt",
        "accessibility backups date_format delete_data master_password_change "
        "no_password_manager docs/explanation docs/tutorials",
    ),
    "bwlogin": ("bw_login gateway worker_mode", "accounts bw_login bw_login_race bw_logout"),
    "datatypes": (
        "templates",
        "create_item datatypes datatypes_grid statistics templates docs/tutorials docs/types",
    ),
    "generator": ("generator", "accessibility create_item generator docs/reference"),
    "grid": (
        "bw_login create gateway grid mcp normalize ssh_key templates to_fill writes",
        "cell_menu create_item dismiss editing folders grid mcp near_miss normalize restore "
        "reflow statistics to_fill unavailable_cells docs/column_chooser docs/merge_duplicates "
        "docs/reference docs/tutorials docs/vault_grid",
    ),
    "mcp": ("gateway mcp set_uris", "mcp docs/explanation docs/mcp_dialog docs/tutorials"),
    "operations": (
        "backup create mcp normalize queue_ui rename_attachment restore set_uris ssh_key writes",
        "accessibility backups cell_menu change_log_filters create_item datatypes_grid delete_data "
        "dismiss editing folders generator mcp move_to_personal normalize rename_attachment_ui "
        "restore docs/explanation docs/reference docs/rename_attachment docs/tutorials",
    ),
    "queue": (
        "create mcp queue_ui queued_edits restore session set_uris templates to_fill",
        "accessibility auto_commit create_item delete_data dismiss editing folders generator "
        "mcp normalize queue_unread reflow rename_attachment_ui tab_closed templates to_fill "
        "docs/explanation docs/tutorials",
    ),
    "session": (
        "backup bw_login gateway grid mcp reencrypt session worker_mode",
        "accounts auto_commit bw_login bw_login_race bw_logout cookie_notice delete_data dismiss "
        "master_password_change mcp no_password_manager reflow rename_attachment_ui session "
        "tab_closed docs/reference_pages docs/tutorials",
    ),
    "settings": (
        "",
        "color_mode compact_layout date_format grid no_password_manager reflow "
        "docs/more_menu docs/reference_pages",
    ),
    "statistics": ("gateway", "reflow statistics"),
    "templates": (
        "mcp session templates",
        "datatypes editing name_suffix near_miss template_fields templates docs/tutorials",
    ),
}

## These files cover the stack or CLI outside an API route, or the screenshot tooling itself.
OTHER_COVERAGE = (
    "archived backup_import bw_cli_build seed",
    "browser_headers docs_shot_switches docs_accessibility docs_site vault_only_compose",
)
## compose.yaml with the override that lets bwtidy reach only the vault
VAULT_ONLY = ("compose.yaml", "compose.vault-only.yaml", "vault-only/")
UI_COVERAGE = {
    "backups": ("backups",),
    "changelog": ("backups", "operations"),
    "commit": ("operations", "queue"),
    "grid": ("datatypes", "grid", "operations", "templates"),
    "queue": ("queue",),
    "session": ("account", "bwlogin", "session"),
    "settings": ("mcp", "settings"),
    "statistics": ("statistics",),
    "templates": ("datatypes", "templates"),
}


def files(suite: str, names: str) -> set[str]:
    result = set()
    for name in names.split():
        path = Path(name)
        result.add(f"tests/{suite}/{path.with_name(f'test_{path.name}.py')}")
    return result


def covered_files() -> set[str]:
    """The test files mentioned in the coverage table, including standalone tests."""
    coverage: set[str] = set()
    for integration, e2e in (*API_COVERAGE.values(), OTHER_COVERAGE):
        coverage.update(files("integration", integration))
        coverage.update(files("e2e", e2e))
    return coverage


@dataclass
class Selection:
    integration: set[str] = field(default_factory=set)
    e2e: set[str] = field(default_factory=set)
    full_integration: bool = False
    full_e2e: bool = False

    def add_api(self, module: str, include_integration: bool = True) -> None:
        integration, e2e = API_COVERAGE[module]
        if include_integration:
            self.integration.update(files("integration", integration))
        self.e2e.update(files("e2e", e2e))


def test_file(path: str) -> bool:
    name = Path(path).name
    return name.startswith("test_") and name.endswith(".py") and (ROOT / path).is_file()


def select(paths: list[str] | None) -> Selection:
    """Pick whole files, with full suites for shared or unmapped backend code."""
    selected = Selection()
    if paths is None:
        return Selection(full_integration=True, full_e2e=True)
    for path in paths:
        if path in DEV_STACK or path.startswith(SHARED):
            return Selection(full_integration=True, full_e2e=True)
        if path.startswith("backend/tests/integration/"):
            if test_file(path):
                selected.integration.add(path.removeprefix("backend/"))
            else:
                selected.full_integration = True
        elif path.startswith("backend/tests/e2e/"):
            if test_file(path):
                selected.e2e.add(path.removeprefix("backend/"))
            else:
                selected.full_e2e = True
        elif path.startswith("backend/"):
            module = path.removeprefix(API).removesuffix(".py")
            if path.startswith(API) and module in API_COVERAGE:
                selected.add_api(module)
            elif not path.startswith("backend/tests/"):
                return Selection(full_integration=True, full_e2e=True)
        elif path.startswith("frontend/"):
            area = path.removeprefix("frontend/src/").split("/", 1)[0]
            if area in UI_COVERAGE:
                for module in UI_COVERAGE[area]:
                    selected.add_api(module, include_integration=False)
            else:
                selected.full_e2e = True
        elif path in {"scripts/integration", "scripts/e2e", "scripts/docs-shots"}:
            selected.full_integration |= path == "scripts/integration"
            selected.full_e2e |= path != "scripts/integration"
        elif path in {"scripts/docs-site", "zensical.toml"} or path.startswith(
            ("docs/", "overrides/")
        ):
            selected.e2e.update(files("e2e", "docs_accessibility docs_site"))
            if path in RESTORE_FILES:
                selected.integration.add(RESTORE_INTEGRATION)
        elif path.startswith(VAULT_ONLY):
            selected.e2e.update(files("e2e", "vault_only_compose"))
    return selected
