"""Install, update, and verify HeyGemini's Antigravity MCP server, PreInvocation hook, global rule, and skills."""

import json
import shutil
import sys
from pathlib import Path

MCP_SERVER_NAME = "heygemini_screen"
HOOK_NAME = "heygemini-screen-context"
SCREEN_SKILL_NAME = "heygemini-screen"
IGNORE_SKILL_NAME = "heygemini-ignore"
RULE_START_MARKER = "<!-- HEYGEMINI-IGNORE-START -->"
RULE_END_MARKER = "<!-- HEYGEMINI-IGNORE-END -->"
GLOBAL_RULE_BLOCK = (
    f"{RULE_START_MARKER}\n"
    "## HeyGemini Local Voice Commands\n"
    "Standalone utterances of `Hey Gemini`, `Open Gemini`, `Screen Gemini`, `Stop Gemini`, "
    "`Sleep Gemini`, or `Close Gemini` (and minor speech-to-text variants) are local Windows OS "
    "controls handled externally by HeyGemini with its own notification sound. Take zero action, "
    "call no tools, and do not reply when a turn consists only of these commands. Only respond "
    "when the user gives an actual question or task.\n"
    f"{RULE_END_MARKER}\n"
)


def get_antigravity_config_dir() -> Path:
    return Path.home() / ".gemini" / "config"


def get_global_rule_path() -> Path:
    return get_antigravity_config_dir() / "GEMINI.md"


def get_mcp_config_path() -> Path:
    return get_antigravity_config_dir() / "mcp_config.json"


def get_hooks_config_path() -> Path:
    return get_antigravity_config_dir() / "hooks.json"


def get_global_skills_dir() -> Path:
    return get_antigravity_config_dir() / "skills"


def _resolve_python_exe(base_dir: Path) -> Path:
    venv_py = base_dir / ".venv" / "Scripts" / "python.exe"
    if venv_py.exists():
        return venv_py
    return Path(sys.executable)


def _read_mcp_config(mcp_path: Path) -> dict:
    if not mcp_path.exists():
        return {"mcpServers": {}}
    raw = mcp_path.read_text(encoding="utf-8").strip()
    if not raw:
        return {"mcpServers": {}}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"Unexpected JSON root in {mcp_path}")
    if not isinstance(data.get("mcpServers"), dict):
        data["mcpServers"] = {}
    return data


def _write_mcp_config(mcp_path: Path, data: dict) -> None:
    mcp_path.parent.mkdir(parents=True, exist_ok=True)
    mcp_path.write_text(json.dumps(data, indent=4, ensure_ascii=False) + "\n", encoding="utf-8")


def _read_hooks_config(hooks_path: Path) -> dict:
    if not hooks_path.exists():
        return {}
    raw = hooks_path.read_text(encoding="utf-8").strip()
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"Unexpected JSON root in {hooks_path}")
    return data


def _write_hooks_config(hooks_path: Path, data: dict) -> None:
    hooks_path.parent.mkdir(parents=True, exist_ok=True)
    hooks_path.write_text(json.dumps(data, indent=4, ensure_ascii=False) + "\n", encoding="utf-8")


def _upsert_global_rule(rule_path: Path) -> None:
    rule_path.parent.mkdir(parents=True, exist_ok=True)
    existing = rule_path.read_text(encoding="utf-8") if rule_path.exists() else ""
    if RULE_START_MARKER in existing and RULE_END_MARKER in existing:
        before = existing.split(RULE_START_MARKER, 1)[0].rstrip()
        after = existing.split(RULE_END_MARKER, 1)[1].lstrip()
        parts = [p for p in (before, GLOBAL_RULE_BLOCK.strip(), after) if p]
        new_text = "\n\n".join(parts) + "\n"
    elif existing.strip():
        new_text = existing.rstrip() + "\n\n" + GLOBAL_RULE_BLOCK
    else:
        new_text = GLOBAL_RULE_BLOCK
    rule_path.write_text(new_text, encoding="utf-8")


def _remove_global_rule(rule_path: Path) -> bool:
    if not rule_path.exists():
        return False
    existing = rule_path.read_text(encoding="utf-8")
    if RULE_START_MARKER not in existing or RULE_END_MARKER not in existing:
        return False
    before = existing.split(RULE_START_MARKER, 1)[0].rstrip()
    after = existing.split(RULE_END_MARKER, 1)[1].lstrip()
    parts = [p for p in (before, after) if p]
    if parts:
        rule_path.write_text("\n\n".join(parts) + "\n", encoding="utf-8")
    else:
        rule_path.unlink(missing_ok=True)
    return True


def _install_skill(base_dir: Path, skill_name: str) -> Path:
    src_dir = base_dir / "skills" / skill_name
    if not (src_dir / "SKILL.md").exists():
        raise FileNotFoundError(f"Skill source not found: {src_dir / 'SKILL.md'}")
    dst_dir = get_global_skills_dir() / skill_name
    dst_dir.parent.mkdir(parents=True, exist_ok=True)
    if dst_dir.exists():
        shutil.rmtree(dst_dir)
    shutil.copytree(src_dir, dst_dir)
    return dst_dir


def install_screen_vision(base_dir: Path, also_install_ignore_skill: bool = True) -> tuple[bool, str]:
    """Register the heygemini_screen MCP server, PreInvocation hook, global rule, and skills."""
    try:
        script_path = (base_dir / "heygemini" / "screen" / "mcp_server.py").resolve()
        if not script_path.exists():
            return False, f"Missing MCP server script: {script_path}"
        python_exe = _resolve_python_exe(base_dir).resolve()

        mcp_path = get_mcp_config_path()
        mcp_data = _read_mcp_config(mcp_path)
        mcp_data["mcpServers"][MCP_SERVER_NAME] = {
            "command": str(python_exe),
            "args": [str(script_path)],
        }
        _write_mcp_config(mcp_path, mcp_data)

        hook_script = (base_dir / "heygemini" / "screen" / "hook.py").resolve()
        hooks_path = get_hooks_config_path()
        if hook_script.exists():
            hooks_data = _read_hooks_config(hooks_path)
            hooks_data[HOOK_NAME] = {
                "enabled": True,
                "PreInvocation": [
                    {
                        "type": "command",
                        "command": f'"{python_exe}" "{hook_script}"',
                        "timeout": 5,
                    }
                ],
            }
            _write_hooks_config(hooks_path, hooks_data)

        installed_skills = [str(_install_skill(base_dir, SCREEN_SKILL_NAME))]
        if also_install_ignore_skill and (base_dir / "skills" / IGNORE_SKILL_NAME / "SKILL.md").exists():
            installed_skills.append(str(_install_skill(base_dir, IGNORE_SKILL_NAME)))

        rule_path = get_global_rule_path()
        _upsert_global_rule(rule_path)

        return (
            True,
            f"Installed MCP server '{MCP_SERVER_NAME}' in {mcp_path}, PreInvocation hook in {hooks_path}, "
            f"global rule in {rule_path}, and skills: {', '.join(installed_skills)}. "
            "Restart Antigravity once so it connects.",
        )
    except Exception as exc:
        return False, f"Failed to install Screen Vision integration: {exc}"


def uninstall_screen_vision() -> tuple[bool, str]:
    """Remove the heygemini_screen MCP entry, PreInvocation hook, global rule, and screen skill."""
    try:
        mcp_path = get_mcp_config_path()
        removed_mcp = False
        if mcp_path.exists():
            mcp_data = _read_mcp_config(mcp_path)
            if MCP_SERVER_NAME in mcp_data.get("mcpServers", {}):
                del mcp_data["mcpServers"][MCP_SERVER_NAME]
                _write_mcp_config(mcp_path, mcp_data)
                removed_mcp = True

        skill_dir = get_global_skills_dir() / SCREEN_SKILL_NAME
        removed_skill = False
        if skill_dir.exists():
            shutil.rmtree(skill_dir)
            removed_skill = True

        hooks_path = get_hooks_config_path()
        removed_hook = False
        if hooks_path.exists():
            hooks_data = _read_hooks_config(hooks_path)
            if HOOK_NAME in hooks_data:
                del hooks_data[HOOK_NAME]
                _write_hooks_config(hooks_path, hooks_data)
                removed_hook = True

        removed_rule = _remove_global_rule(get_global_rule_path())

        if not removed_mcp and not removed_skill and not removed_hook and not removed_rule:
            return True, "Screen Vision integration was not installed."
        return (
            True,
            f"Removed Screen Vision integration (MCP={removed_mcp}, hook={removed_hook}, "
            f"rule={removed_rule}, skill={removed_skill}).",
        )
    except Exception as exc:
        return False, f"Failed to uninstall Screen Vision integration: {exc}"


def get_screen_vision_status(base_dir: Path) -> dict:
    """Inspect whether heygemini_screen MCP, PreInvocation hook, global rule, and skill are installed."""
    mcp_path = get_mcp_config_path()
    hooks_path = get_hooks_config_path()
    rule_path = get_global_rule_path()
    skill_path = get_global_skills_dir() / SCREEN_SKILL_NAME / "SKILL.md"
    expected_script = str((base_dir / "heygemini" / "screen" / "mcp_server.py").resolve())

    mcp_installed = False
    mcp_matches_repo = False
    if mcp_path.exists():
        try:
            data = _read_mcp_config(mcp_path)
            entry = data.get("mcpServers", {}).get(MCP_SERVER_NAME)
            if isinstance(entry, dict):
                mcp_installed = True
                args = entry.get("args") or []
                if args and Path(str(args[0])).resolve() == Path(expected_script):
                    mcp_matches_repo = True
        except Exception:
            pass

    hook_installed = False
    if hooks_path.exists():
        try:
            hook_installed = HOOK_NAME in _read_hooks_config(hooks_path)
        except Exception:
            pass

    rule_installed = False
    if rule_path.exists():
        try:
            rule_installed = RULE_START_MARKER in rule_path.read_text(encoding="utf-8")
        except Exception:
            pass

    return {
        "mcp_config_path": str(mcp_path),
        "mcp_installed": mcp_installed,
        "mcp_matches_repo": mcp_matches_repo,
        "hook_installed": hook_installed,
        "rule_installed": rule_installed,
        "skill_installed": skill_path.exists(),
        "skill_path": str(skill_path),
    }
