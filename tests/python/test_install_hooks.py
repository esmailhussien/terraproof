"""The installer's verification hook: its Claude Code Stop hook entry and its exit codes."""

from __future__ import annotations

import json
import subprocess
import sys

from shapely.geometry import Polygon

from terraproof.install import main as install_main


def _square(x: float, y: float, size: float = 10.0) -> Polygon:
    return Polygon([(x, y), (x + size, y), (x + size, y + size), (x, y + size)])


def _install_hooks(target):
    assert install_main(["--agent", "claude", "--skills", "gdal", "--target", str(target), "--with-hooks"]) == 0


def _run_hook(target, payload: dict | None = None):
    return subprocess.run([sys.executable, str(target / ".terraproof" / "verify_hook.py")],
                          input=json.dumps(payload if payload is not None else {"hook_event_name": "Stop",
                                                                                "stop_hook_active": False}),
                          cwd=target, capture_output=True, text=True, encoding="utf-8", timeout=180)


def _project(target, outputs, checks=("crs.defined",)):
    (target / "terraproof.json").write_text(json.dumps({
        "schema": "terraproof.project/1",
        "deliverables": [{"name": "parcels", "outputs": outputs, "checks": list(checks)}]}), encoding="utf-8")


def test_installer_merges_one_stop_hook_and_keeps_other_settings(tmp_path):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text(json.dumps({"theme": "dark", "hooks": {"PreToolUse": []}}),
                                                        encoding="utf-8")
    _install_hooks(tmp_path)
    settings = json.loads((tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert settings["theme"] == "dark" and settings["hooks"]["PreToolUse"] == []
    [group] = settings["hooks"]["Stop"]
    [hook] = group["hooks"]
    assert hook["type"] == "command" and "$CLAUDE_PROJECT_DIR/.terraproof/verify_hook.py" in hook["command"]
    _install_hooks(tmp_path)  # a rerun replaces the hook rather than adding a second one
    assert json.loads((tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8")) == settings


def test_hooks_need_an_agent_whose_files_announce_them(tmp_path, capsys):
    assert install_main(["--agent", "cursor", "--skills", "gdal", "--target", str(tmp_path), "--with-hooks"]) == 1
    assert "--with-hooks supports" in capsys.readouterr().err


def test_hook_exit_codes_follow_the_project_verdict(tmp_path, make_vector):
    _install_hooks(tmp_path)
    assert _run_hook(tmp_path).returncode == 0  # no project file: nothing to verify

    _project(tmp_path, ["missing.gpkg"])  # verify exits 3: the output is missing
    blocked = _run_hook(tmp_path)
    assert blocked.returncode == 2 and "missing.gpkg" in blocked.stderr and "did not pass" in blocked.stderr
    # Claude is already continuing because of this hook: let it stop rather than loop.
    assert _run_hook(tmp_path, {"hook_event_name": "Stop", "stop_hook_active": True}).returncode == 0

    good = make_vector("good.gpkg", [_square(500000, 5000000)])
    _project(tmp_path, [good])
    passed = _run_hook(tmp_path)
    assert passed.returncode == 0 and passed.stderr == ""

    review = make_vector("review.gpkg", [_square(500000, 5000000), Polygon()])  # an empty geometry warns
    _project(tmp_path, [review])
    reviewed = _run_hook(tmp_path)
    assert reviewed.returncode == 0 and "review required" in reviewed.stderr

    (tmp_path / "terraproof.json").write_text("{\"schema\": \"not-a-project\"}", encoding="utf-8")  # verify exits 1
    invalid = _run_hook(tmp_path)
    assert invalid.returncode == 2 and "exit 1" in invalid.stderr


def test_codex_gets_the_script_and_an_instruction_to_run_it_even_without_skills(tmp_path, capsys):
    task = "How much did the ground surface change between the 2015 and 2023 surveys?"  # routes to no skill
    assert install_main(["--agent", "codex", "--task", task, "--target", str(tmp_path), "--with-hooks"]) == 0
    assert "verification hook: .terraproof/verify_hook.py" in capsys.readouterr().out
    assert (tmp_path / ".terraproof" / "verify_hook.py").is_file()
    assert "python .terraproof/verify_hook.py" in (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert not (tmp_path / ".claude").exists()  # only Claude Code gets a Stop hook
