"""Idle resource manager — unloads LM Studio / local model after inactivity.

Config keys (defaults.yaml):
  startup.idle_unload_minutes — 0 = disabled (default: 15)
"""

from __future__ import annotations

import asyncio
import logging
import time

import httpx

from src.config.config_loader import config

logger = logging.getLogger(__name__)

# ── Shared state ──────────────────────────────────────────────────────────────
_last_chat_activity: float = time.monotonic()
_last_vacuum: float = 0.0
_llm_unloaded: bool = False


def record_activity() -> None:
    """Call on every incoming chat message to reset the idle timer."""
    global _last_chat_activity, _llm_unloaded
    _last_chat_activity = time.monotonic()
    _llm_unloaded = False  # model will be confirmed loaded by ensure_llm_loaded()


# ── LM Studio / Local model idle-unload ──────────────────────────────────────


async def _get_lm_studio_base_url() -> str:
    return config.get_main_model_base_url().rstrip("/")


async def _get_loaded_model_key() -> str | None:
    """Return the model key currently loaded, or None."""
    base = await _get_lm_studio_base_url()
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(f"{base}/models")
            resp.raise_for_status()
            data = resp.json()
            models = data.get("data", [])
            if models:
                return models[0].get("id")
    except Exception as e:
        logger.debug("Local model check failed: %s", e)
    return None


async def _unload_llm() -> None:
    """Unload model if using an external manager that supports unload."""
    provider = config.get("models.provider", "llama.cpp")
    if provider == "ollama":
        return

    model_key = (
        config.get("models.main.lm_studio_model_key")
        or config.get("models.main.model_name")
        or await _get_loaded_model_key()
    )
    if not model_key:
        logger.debug("[idle] No loaded model key found to unload.")
        return

    if provider == "lm_studio":
        mgmt_url = config.get(
            "external_services.lm_studio.management_url", "http://127.0.0.1:1234"
        ).rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(
                    f"{mgmt_url}/api/v1/models/unload",
                    json={"model": model_key},
                )
                if resp.status_code in (200, 204):
                    logger.info("[idle] Unloaded LLM '%s' (idle timeout).", model_key)
                else:
                    logger.debug("[idle] Model unload response: %s", resp.status_code)
        except Exception as e:
            logger.debug("[idle] Notice during LLM unload: %s", e)
    elif provider == "llama.cpp":
        # llama.cpp doesn't have an explicit unload endpoint natively in the same way,
        # but we log the idle state so it can be handled by an external wrapper if needed.
        logger.info("[idle] LLM '%s' marked as idle (llama.cpp).", model_key)


async def ensure_llm_loaded() -> None:
    """If the model was unloaded, trigger a reload by sending a tiny ping request."""
    provider = config.get("models.provider", "llama.cpp")
    if provider == "ollama":
        return

    global _llm_unloaded
    if not _llm_unloaded:
        return
    base = await _get_lm_studio_base_url()
    model_key = (
        config.get("models.main.lm_studio_model_key")
        or config.get("models.main.model_name")
        or ""
    )
    try:
        logger.info("[idle] Checking LLM model '%s' before inference...", model_key)
        async with httpx.AsyncClient(timeout=20) as client:
            await client.post(
                f"{base}/completions",
                json={"model": model_key, "prompt": "hi", "max_tokens": 1},
            )
        _llm_unloaded = False
        logger.info("[idle] LLM model ready.")
    except Exception as e:
        logger.debug("[idle] LLM reload ping response: %s", e)


# ── Background watcher loop ───────────────────────────────────────────────────


async def idle_watcher_loop() -> None:
    """Background task that polls for idle conditions every 60 seconds."""
    global _llm_unloaded

    llm_idle_minutes = int(config.get("startup.idle_unload_minutes", 15))

    logger.info(
        "[idle] Watcher started — LLM unload after %dm",
        llm_idle_minutes,
    )

    while True:
        await asyncio.sleep(60)
        now = time.monotonic()

        # ── LLM idle unload ──────────────────────────────────────────────
        if llm_idle_minutes > 0 and not _llm_unloaded:
            idle_secs = now - _last_chat_activity
            if idle_secs >= llm_idle_minutes * 60:
                logger.info(
                    "[idle] %.0f min since last chat — unloading LLM.", idle_secs / 60
                )
                await _unload_llm()
                _llm_unloaded = True

        # ── Periodic Checkpointer Vacuum (storage maintenance) ───────────
        global _last_vacuum
        if (now - _last_vacuum) >= 1800 and (now - _last_chat_activity) >= 300:
            _last_vacuum = now
            try:
                from src.agent.core.checkpointer import vacuum_checkpointer

                await vacuum_checkpointer(max_checkpoints_per_thread=10)
            except Exception as e:
                logger.debug("[idle] Checkpointer vacuum notice: %s", e)
