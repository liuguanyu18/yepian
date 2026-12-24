from __future__ import annotations

from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Any
from urllib.parse import urlparse
import os
import re

import yaml
from dotenv import dotenv_values


_write_lock = Lock()
_placeholder_keys = {"sk-...", "your-api-key", "replace-me"}
_default_api_key_env = "THNL_DEFAULT_MODEL_API_KEY"
_default_base_url_env = "THNL_DEFAULT_MODEL_BASE_URL"


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as handle:
        handle.write(content)
        temporary = Path(handle.name)
    try:
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _set_env_values(content: str, updates: dict[str, str]) -> str:
    lines = content.splitlines()
    remaining = dict(updates)
    result: list[str] = []
    for line in lines:
        match = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
        key = match.group(1) if match else None
        if key not in remaining:
            result.append(line)
            continue
        value = remaining.pop(key)
        escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        result.append(f'{key}="{escaped}"')
    if remaining and result and result[-1].strip():
        result.append("")
    for key, value in remaining.items():
        escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        result.append(f'{key}="{escaped}"')
    return "\n".join(result) + "\n"


def _replace_model_block(content: str, model: dict[str, Any]) -> str:
    lines = content.splitlines()
    start = next((index for index, line in enumerate(lines) if re.match(r"^model\s*:\s*(?:#.*)?$", line)), None)
    block = yaml.safe_dump({"model": model}, allow_unicode=True, sort_keys=False).rstrip().splitlines()
    if start is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend(block)
        return "\n".join(lines) + "\n"
    end = start + 1
    while end < len(lines):
        line = lines[end]
        if line and not line[0].isspace():
            break
        end += 1
    return "\n".join(lines[:start] + block + lines[end:]) + "\n"


def _replace_top_level_block(content: str, name: str, value: dict[str, Any]) -> str:
    lines = content.splitlines()
    pattern = re.compile(rf"^{re.escape(name)}\s*:\s*(?:#.*)?$")
    start = next((index for index, line in enumerate(lines) if pattern.match(line)), None)
    block = yaml.safe_dump({name: value}, allow_unicode=True, sort_keys=False).rstrip().splitlines()
    if start is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend(block)
        return "\n".join(lines) + "\n"
    end = start + 1
    while end < len(lines):
        line = lines[end]
        if line and not line[0].isspace():
            break
        end += 1
    return "\n".join(lines[:start] + block + lines[end:]) + "\n"


def _vendor_for(base_url: str, configured: Any) -> str:
    if configured:
        return str(configured)
    host = (urlparse(base_url).hostname or "").lower()
    if host.endswith("blsc.cn"):
        return "BLSc"
    return "自定义"


def read_model_settings(config_file: Path, env_file: Path) -> dict[str, Any]:
    config = yaml.safe_load(config_file.read_text(encoding="utf-8")) if config_file.is_file() else {}
    model = (config or {}).get("model") or {}
    env = dotenv_values(env_file) if env_file.is_file() else {}
    api_key_env = str(model.get("api_key_env") or "OPENAI_API_KEY")
    base_url_env = str(model.get("base_url_env") or "OPENAI_BASE_URL")
    api_key = str(env.get(api_key_env) or "").strip()
    api_key_configured = bool(api_key and api_key.lower() not in _placeholder_keys)
    return {
        "model_type": str(model.get("model_type") or "云端模型"),
        "vendor": _vendor_for(str(env.get(base_url_env) or ""), model.get("vendor")),
        "model": str(model.get("model") or ""),
        "base_url": str(env.get(base_url_env) or ""),
        "temperature": float(model.get("temperature", 0.7)),
        "api_key_configured": api_key_configured,
        "api_key_hint": f"••••{api_key[-4:]}" if api_key_configured and len(api_key) >= 4 else ("••••" if api_key_configured else None),
    }


def ensure_default_model_settings(config_file: Path, env_file: Path) -> None:
    """Snapshot the original active model once; later edits never overwrite it."""
    with _write_lock:
        config_content = config_file.read_text(encoding="utf-8") if config_file.is_file() else ""
        config = yaml.safe_load(config_content) or {}
        env_content = env_file.read_text(encoding="utf-8") if env_file.is_file() else ""
        env = dotenv_values(env_file) if env_file.is_file() else {}
        changed_config = False
        changed_env = False
        if not config.get("model_default"):
            active = dict(config.get("model") or {})
            active_key_env = str(active.get("api_key_env") or "OPENAI_API_KEY")
            active_base_env = str(active.get("base_url_env") or "OPENAI_BASE_URL")
            base_url = str(env.get(active_base_env) or "")
            active.update(
                model_type=str(active.get("model_type") or "云端模型"),
                vendor=_vendor_for(base_url, active.get("vendor")),
                api_key_env=_default_api_key_env,
                base_url_env=_default_base_url_env,
                temperature=float(active.get("temperature", 0.7)),
            )
            config_content = _replace_top_level_block(config_content, "model_default", active)
            changed_config = True
        default_key = str(env.get(_default_api_key_env) or "")
        default_base = str(env.get(_default_base_url_env) or "")
        if not default_key or not default_base:
            active_model = config.get("model") or {}
            active_key_env = str(active_model.get("api_key_env") or "OPENAI_API_KEY")
            active_base_env = str(active_model.get("base_url_env") or "OPENAI_BASE_URL")
            updates: dict[str, str] = {}
            if not default_key:
                updates[_default_api_key_env] = str(env.get(active_key_env) or "")
            if not default_base:
                updates[_default_base_url_env] = str(env.get(active_base_env) or "")
            env_content = _set_env_values(env_content, updates)
            changed_env = True
        if changed_config:
            _atomic_write(config_file, config_content)
        if changed_env:
            _atomic_write(env_file, env_content)


def restore_default_model_settings(config_file: Path, env_file: Path) -> dict[str, Any]:
    ensure_default_model_settings(config_file, env_file)
    with _write_lock:
        config_content = config_file.read_text(encoding="utf-8")
        config = yaml.safe_load(config_content) or {}
        default_model = dict(config.get("model_default") or {})
        if not default_model:
            raise ValueError("默认模型配置不存在")
        env_content = env_file.read_text(encoding="utf-8") if env_file.is_file() else ""
        env = dotenv_values(env_file) if env_file.is_file() else {}
        active_key_env = str((config.get("model") or {}).get("api_key_env") or "OPENAI_API_KEY")
        active_base_env = str((config.get("model") or {}).get("base_url_env") or "OPENAI_BASE_URL")
        default_key = str(env.get(str(default_model.get("api_key_env") or _default_api_key_env)) or "")
        default_base = str(env.get(str(default_model.get("base_url_env") or _default_base_url_env)) or "")
        if not default_key or not default_base:
            raise ValueError("默认模型的地址或密钥不存在")
        active_model = {
            **default_model,
            "api_key_env": active_key_env,
            "base_url_env": active_base_env,
        }
        _atomic_write(config_file, _replace_model_block(config_content, active_model))
        _atomic_write(env_file, _set_env_values(env_content, {active_key_env: default_key, active_base_env: default_base}))
    return read_model_settings(config_file, env_file)


def write_model_settings(config_file: Path, env_file: Path, payload: dict[str, Any]) -> dict[str, Any]:
    parsed = urlparse(str(payload["base_url"]))
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Base URL 必须是有效的 http 或 https 地址")
    ensure_default_model_settings(config_file, env_file)
    with _write_lock:
        config_content = config_file.read_text(encoding="utf-8") if config_file.is_file() else ""
        config = yaml.safe_load(config_content) or {}
        previous = config.get("model") or {}
        model = {
            **previous,
            "model_type": str(payload["model_type"]).strip(),
            "vendor": str(payload["vendor"]).strip(),
            # All currently supported services use the OpenAI-compatible Pi provider.
            "provider": str(previous.get("provider") or "openai"),
            "model": str(payload["model"]).strip(),
            "api": str(previous.get("api") or "openai-completions"),
            "api_key_env": str(previous.get("api_key_env") or "OPENAI_API_KEY"),
            "base_url_env": str(previous.get("base_url_env") or "OPENAI_BASE_URL"),
            "temperature": float(payload["temperature"]),
        }
        env_content = env_file.read_text(encoding="utf-8") if env_file.is_file() else ""
        env_updates = {model["base_url_env"]: str(payload["base_url"]).strip().rstrip("/")}
        api_key = payload.get("api_key")
        if api_key is not None and str(api_key).strip():
            env_updates[model["api_key_env"]] = str(api_key).strip()
        else:
            existing_key = str(dotenv_values(env_file).get(model["api_key_env"]) or "").strip() if env_file.is_file() else ""
            if not existing_key or existing_key.lower() in _placeholder_keys:
                raise ValueError("首次配置时必须填写 API Key")
        _atomic_write(config_file, _replace_model_block(config_content, model))
        _atomic_write(env_file, _set_env_values(env_content, env_updates))
    return read_model_settings(config_file, env_file)
