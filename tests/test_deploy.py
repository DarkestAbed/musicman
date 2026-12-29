"""Publishing to GHCR and testing a deployed stack: scripts/publish.sh, scripts/smoke.sh --no-build."""
import os
import shutil
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).parent.parent
COMPOSE = yaml.safe_load((ROOT / "compose.yaml").read_text())
REGISTRY = "ghcr.io/darkestabed"
SERVICES = ["data", "business", "presentation"]

FAKE = """#!/usr/bin/env bash
echo "$(basename "$0") $*" >> "$CALLS"
case "$(basename "$0") $*" in
  "docker compose ps"*) printf 'healthy\\nhealthy\\nhealthy\\n' ;;
  "curl "*) exit 7 ;;
esac
exit 0
"""


def _fakes(tmp_path, *names):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for name in names:
        (bin_ / name).write_text(FAKE)
        (bin_ / name).chmod(0o755)
    calls = tmp_path / "calls"
    calls.touch()
    return {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "CALLS": str(calls)}, calls


def _checkout(tmp_path, script):
    """A throwaway git checkout holding just the script, so its clean-tree check sees a clean tree."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / script, repo / "scripts" / script)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-qm", "x"], check=True)
    return repo


def test_compose_names_every_image_for_ghcr_with_a_tag_from_env():
    # lowercase: GHCR refuses image names with capitals, and the owner is DarkestAbed
    for svc in SERVICES:
        assert COMPOSE["services"][svc]["image"] == f"{REGISTRY}/musicman-{svc}:${{MUSICMAN_TAG:-latest}}"
    assert "MUSICMAN_TAG=" in (ROOT / ".env.example").read_text()


def test_publish_builds_tags_and_pushes_all_three_images(tmp_path):
    repo = _checkout(tmp_path, "publish.sh")
    env, calls = _fakes(tmp_path, "docker")
    r = subprocess.run(["bash", str(repo / "scripts" / "publish.sh"), "v1.2"], env=env,
                       capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    log = calls.read_text()
    for svc in SERVICES:
        assert f"-f services/{svc}/Dockerfile" in log
        assert f"-t {REGISTRY}/musicman-{svc}:v1.2" in log
        assert f"docker push {REGISTRY}/musicman-{svc}:v1.2" in log
        assert f"docker push {REGISTRY}/musicman-{svc}:latest" in log
    # links each package to the repository on GitHub
    assert "org.opencontainers.image.source=https://github.com/DarkestAbed/musicman" in log


def test_publish_dry_run_builds_but_pushes_nothing(tmp_path):
    repo = _checkout(tmp_path, "publish.sh")
    env, calls = _fakes(tmp_path, "docker")
    r = subprocess.run(["bash", str(repo / "scripts" / "publish.sh"), "--dry-run"], env=env,
                       capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    log = calls.read_text()
    assert "docker build" in log and "docker push" not in log


def test_publish_refuses_uncommitted_changes(tmp_path):
    # the tag must name code that exists in git
    repo = _checkout(tmp_path, "publish.sh")
    (repo / "stray.txt").write_text("x")
    env, calls = _fakes(tmp_path, "docker")
    r = subprocess.run(["bash", str(repo / "scripts" / "publish.sh"), "v1"], env=env,
                       capture_output=True, text=True, check=False)
    assert r.returncode != 0 and "uncommitted" in r.stderr
    assert calls.read_text() == ""


def test_smoke_no_build_checks_the_running_stack_without_touching_it(tmp_path):
    repo = _checkout(tmp_path, "smoke.sh")
    (repo / ".env").write_text("LAN_IP=127.0.0.1\nPORT=1\nINCOMING_DIR=/nonexistent\n")
    env, calls = _fakes(tmp_path, "docker", "curl", "jq")
    r = subprocess.run(["bash", str(repo / "scripts" / "smoke.sh"), "--no-build"], env=env,
                       capture_output=True, text=True, check=False)
    log = calls.read_text()
    assert "presentation /ready" in r.stderr   # got as far as the first HTTP check (the fake curl fails)
    assert "docker compose up" not in log and "build" not in log


def test_smoke_says_which_tools_are_missing(tmp_path):
    repo = _checkout(tmp_path, "smoke.sh")
    (repo / ".env").write_text("LAN_IP=127.0.0.1\nPORT=1\n")
    env, _ = _fakes(tmp_path, "docker")
    for tool in ["bash", "dirname", "basename"]:   # just enough to start the script; no curl, no jq
        (tmp_path / "bin" / tool).symlink_to(shutil.which(tool))
    env["PATH"] = str(tmp_path / "bin")
    r = subprocess.run([shutil.which("bash"), str(repo / "scripts" / "smoke.sh"), "--no-build"], env=env,
                       capture_output=True, text=True, check=False)
    assert r.returncode != 0 and "curl jq" in r.stderr


def test_ci_publishes_only_from_main_after_the_tests_pass():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())
    on = wf[True] if True in wf else wf["on"]   # YAML 1.1 reads a bare "on" key as True
    assert on["push"]["branches"] == ["main"]
    publish = wf["jobs"]["publish"]
    assert publish["needs"] == "test"
    assert "refs/heads/main" in publish["if"] and "push" in publish["if"]
    assert publish["permissions"] == {"contents": "read", "packages": "write"}
    assert wf["permissions"] == {"contents": "read"}   # nothing else may write
    runs = [s.get("run", "") for s in publish["steps"]]
    assert "scripts/publish.sh" in runs   # one way to publish, the same one the README documents
    tests = " ".join(s.get("run", "") for s in wf["jobs"]["test"]["steps"])
    assert "ffmpeg" in tests and "pytest" in tests and "ruff check" in tests
