"""compose.yaml guards: the GUI must never be published on every interface."""
import re
from pathlib import Path

import yaml

COMPOSE = yaml.safe_load((Path(__file__).parent.parent / "compose.yaml").read_text())


def test_only_presentation_publishes_ports():
    published = [name for name, svc in COMPOSE["services"].items() if svc.get("ports")]
    assert published == ["presentation"]


def test_bind_addresses_are_required_variables():
    # "${LAN_IP}" left blank becomes ":8484:8000", which Docker publishes on all interfaces
    for mapping in COMPOSE["services"]["presentation"]["ports"]:
        host_ip = mapping.split(":${PORT")[0]
        assert re.fullmatch(r"\$\{[A-Z_]+:\?[^}]+\}", host_ip), mapping


def test_dockerignore_keeps_secrets_and_local_state_out_of_the_build_context():
    ignored = (Path(__file__).parent.parent / ".dockerignore").read_text().split()
    for entry in [".env", ".venv", ".git", ".docs", ".eigenmemory", "graphify-out"]:
        assert entry in ignored, entry


def test_smoke_test_counts_only_healthy_containers():
    # "grep -c healthy" also matches "unhealthy"; the match must be the whole line
    smoke = (Path(__file__).parent.parent / "scripts" / "smoke.sh").read_text()
    assert "grep -c healthy" not in smoke
    assert "grep -cx healthy" in smoke


def test_readme_creates_every_host_folder_before_first_start():
    # folders Docker creates on its own are owned by root, and the containers run as PUID:PGID
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    for var in ["INCOMING_DIR", "MUSIC_DIR", "REMOVED_DIR", "DATA_DIR", "TARGETS_DIR"]:
        assert var in readme.split("## Run")[1].split("##")[0], var


def test_readme_reads_env_in_a_subshell():
    # exported shell variables beat .env in Compose, so later .env edits would be ignored in that shell
    run = (Path(__file__).parent.parent / "README.md").read_text().split("## Run")[1].split("##")[0]
    assert "( set -a; . ./.env; mkdir -p" in run and "set -a; . ./.env; set +a" not in run


def test_presentation_takes_allowed_origins_from_env():
    # behind a reverse proxy that rewrites Host, the owner lists the address they browse to
    assert "ALLOWED_ORIGINS" in COMPOSE["services"]["presentation"]["environment"]
    assert "ALLOWED_ORIGINS=" in (Path(__file__).parent.parent / ".env.example").read_text()
