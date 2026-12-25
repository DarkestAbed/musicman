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
