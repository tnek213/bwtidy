"""compose.vault-only.yaml keeps bwtidy on a network without a route out (docs/how-to/run.md).

The checks read the merged config that `docker compose config` prints for compose.yaml with the
override, so a change that gives bwtidy a route out, publishes a second port or drops a pin fails
scripts/ci at once. tests/e2e/test_vault_only_compose.py proves it on running containers.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
FILES = ["compose.yaml", "compose.vault-only.yaml"]
SIDECARS = ["vault-dns", "vault-gate"]
NET = "10.213.47"
BITWARDEN_COM = [
    "vault.bitwarden.com",
    "api.bitwarden.com",
    "identity.bitwarden.com",
    "notifications.bitwarden.com",
    "events.bitwarden.com",
]
DOCKER_ENV = ("PATH", "HOME", "DOCKER_CONFIG", "DOCKER_HOST", "DOCKER_CONTEXT")
DIGEST = re.compile(r"[a-z0-9./-]+:[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}")


def docker_compose() -> list[str]:
    docker = shutil.which("docker")
    if docker is None:
        pytest.skip("docker is not installed")
    if subprocess.run([docker, "compose", "version"], capture_output=True).returncode != 0:
        pytest.skip("docker compose is not installed")
    return [docker, "compose"]


def config(**env: str) -> dict[str, Any]:
    """The merged config of compose.yaml and the override, with ENV as the only settings."""
    files = [arg for name in FILES for arg in ("-f", str(ROOT / name))]
    ## an empty env file and only docker's own variables, so a .env of the checkout or the
    ## shell changes nothing
    environ = {name: os.environ[name] for name in DOCKER_ENV if name in os.environ}
    environ.update(env)
    environ.setdefault("BWTIDY_IMAGE", "docker.io/tnek213/bwtidy")
    result = subprocess.run(
        [*docker_compose(), "--env-file", os.devnull, "-p", "bwtidy", *files, "config"]
        + ["--format", "json"],
        env=environ,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.fixture(scope="module")
def merged() -> dict[str, Any]:
    return config()


def test_the_override_adds_two_sidecars(merged):
    assert sorted(merged["services"]) == ["bwtidy", "vault-config", *SIDECARS]


def test_bwtidy_is_only_on_internal_networks(merged):
    networks = merged["services"]["bwtidy"]["networks"]
    assert list(networks) == ["vault-only"]
    assert all(merged["networks"][name].get("internal") is True for name in networks)


def test_vault_dns_is_only_on_the_internal_network(merged):
    assert list(merged["services"]["vault-dns"]["networks"]) == ["vault-only"]


def test_only_vault_gate_publishes_and_only_bwtidys_port_on_loopback(merged):
    published = {name: service.get("ports", []) for name, service in merged["services"].items()}
    assert published["bwtidy"] == []
    assert published["vault-dns"] == []
    assert [(p["host_ip"], p["published"], p["target"]) for p in published["vault-gate"]] == [
        ("127.0.0.1", "8765", 8000)
    ]


def test_the_sidecar_images_are_pinned_by_tag_and_digest(merged):
    for name in SIDECARS:
        assert DIGEST.fullmatch(merged["services"][name]["image"]), name


def test_the_sidecars_run_read_only_without_capabilities(merged):
    for name in SIDECARS:
        service = merged["services"][name]
        assert service["read_only"] is True, name
        assert service["cap_drop"] == ["ALL"], name
        assert service["security_opt"] == ["no-new-privileges:true"], name
        assert service["restart"] == "unless-stopped", name
    assert "cap_add" not in merged["services"]["vault-gate"]
    assert merged["services"]["vault-dns"]["cap_add"] == ["NET_BIND_SERVICE"]
    assert merged["services"]["vault-gate"]["user"] == "101:101"


def test_the_sidecars_receive_configs_through_readable_named_volumes(merged):
    assert merged["services"]["vault-dns"]["volumes"][0]["target"] == "/etc/coredns"
    assert merged["services"]["vault-gate"]["volumes"][0]["target"] == "/config"
    assert merged["services"]["vault-config"]["network_mode"] == "none"
    assert merged["services"]["vault-config"]["read_only"] is True


def test_vault_gate_has_a_health_check_like_bwtidy(merged):
    gate = merged["services"]["vault-gate"]["healthcheck"]
    bwtidy = merged["services"]["bwtidy"]["healthcheck"]
    assert "http://127.0.0.1:8000/api/health" in " ".join(gate["test"])
    assert {key: gate[key] for key in ("interval", "timeout", "retries")} == {
        key: bwtidy[key] for key in ("interval", "timeout", "retries")
    }


@pytest.mark.parametrize("net", [NET, "10.1.2"])
def test_the_addresses_follow_bwtidy_vault_net(net):
    merged = config() if net == NET else config(BWTIDY_VAULT_NET=net)
    services = merged["services"]
    assert merged["networks"]["vault-only"]["ipam"]["config"] == [{"subnet": f"{net}.0/29"}]
    assert services["bwtidy"]["dns"] == [f"{net}.2"]
    assert services["vault-dns"]["networks"]["vault-only"]["ipv4_address"] == f"{net}.2"
    assert services["vault-gate"]["networks"]["vault-only"]["ipv4_address"] == f"{net}.3"
    assert services["vault-dns"]["environment"]["VAULT_GATE_ADDRESS"] == f"{net}.3"
    assert f"{net}.2" in " ".join(services["vault-gate"]["healthcheck"]["test"])


def test_the_defaults_are_the_hosts_and_the_server_of_bitwarden_com(merged):
    hosts = merged["services"]["vault-gate"]["environment"]["BWTIDY_VAULT_HOSTS"]
    assert hosts.split(",") == BITWARDEN_COM
    servers = merged["services"]["bwtidy"]["environment"]["BWTIDY_ALLOWED_SERVERS"]
    assert servers == "https://vault.bitwarden.com"


def test_env_values_reach_the_sidecar_and_the_gateway():
    merged = config(
        BWTIDY_VAULT_HOSTS="vault.example", BWTIDY_ALLOWED_SERVERS="https://vault.example"
    )
    assert merged["services"]["vault-gate"]["environment"]["BWTIDY_VAULT_HOSTS"] == "vault.example"
    environment = merged["services"]["bwtidy"]["environment"]
    assert environment["BWTIDY_ALLOWED_SERVERS"] == "https://vault.example"


def test_the_corefile_answers_with_the_address_of_vault_gate():
    corefile = (ROOT / "vault-only" / "Corefile").read_text()
    assert 'answer "{{ .Name }} 60 IN A {$VAULT_GATE_ADDRESS}"' in corefile


def test_example_env_and_the_configuration_reference_name_the_new_variables():
    example = (ROOT / "example.env").read_text()
    reference = (ROOT / "docs" / "reference" / "configuration.md").read_text()
    for name in ("BWTIDY_VAULT_HOSTS", "BWTIDY_VAULT_NET"):
        assert re.search(rf"^{name}=", example, re.MULTILINE), name
        assert f"| `{name}` |" in reference, name
    assert f"BWTIDY_VAULT_NET={NET}\n" in example
    assert ",".join(BITWARDEN_COM) in example
