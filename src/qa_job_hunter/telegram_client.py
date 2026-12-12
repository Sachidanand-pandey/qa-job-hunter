"""Async Telegram Bot API client built on httpx."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class TelegramMessage:
    """Prepared Telegram message text with optional inline keyboard buttons."""

    text: str
    inline_keyboard: list[list[dict[str, Any]]] | None = None


class TelegramBotClient:
    """Lightweight client for Telegram Bot API messages, documents, and polling."""

    def __init__(self, bot_token: str) -> None:
        self.bot_token = bot_token.strip()
        self.base_url = f"https://api.telegram.org/bot{self.bot_token}"

    async def _post(
        self,
        client: httpx.AsyncClient,
        method: str,
        *,
        json_data: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        url = f"{self.base_url}/{method}"
        for attempt in range(3):
            response = await client.post(
                url,
                json=json_data,
                data=data,
                files=files,
                timeout=timeout,
            )
            if response.status_code == 429 and attempt < 2:
                retry_after = 3
                try:
                    retry_after = int(response.json().get("parameters", {}).get("retry_after", 3))
                except (ValueError, TypeError):
                    pass
                await asyncio.sleep(min(retry_after, 15))
                continue
            response.raise_for_status()
            payload = response.json()
            if not payload.get("ok"):
                raise RuntimeError(f"Telegram API error on {method}: {payload}")
            return payload
        raise RuntimeError(f"Telegram API {method} failed after retries")

    async def get_me(self, client: httpx.AsyncClient) -> dict[str, Any]:
        """Verify bot token and fetch bot identity."""
        return (await self._post(client, "getMe")).get("result", {})

    async def set_my_commands(
        self,
        client: httpx.AsyncClient,
        commands: list[tuple[str, str]],
    ) -> None:
        """Register interactive slash commands in the Telegram chat menu."""
        payload = [{"command": cmd, "description": desc} for cmd, desc in commands]
        await self._post(client, "setMyCommands", json_data={"commands": payload})

    async def send_message(
        self,
        client: httpx.AsyncClient,
        chat_id: str | int,
        text: str,
        *,
        parse_mode: str = "HTML",
        disable_web_page_preview: bool = True,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Send a single message to a Telegram chat or channel."""
        payload: dict[str, Any] = {
            "chat_id": str(chat_id),
            "text": text,
            "parse_mode": parse_mode,
            "disable_web_page_preview": disable_web_page_preview,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return await self._post(
            client,
            "sendMessage",
            json_data=payload,
        )

    async def send_messages(
        self,
        client: httpx.AsyncClient,
        chat_id: str | int,
        messages: list[str],
    ) -> None:
        """Send sequential digest messages with gentle pacing."""
        for idx, msg in enumerate(messages):
            await self.send_message(client, chat_id, msg)
            if idx < len(messages) - 1:
                await asyncio.sleep(0.35)

    async def send_payloads(
        self,
        client: httpx.AsyncClient,
        chat_id: str | int,
        payloads: list[TelegramMessage],
    ) -> None:
        """Send sequential TelegramMessage objects including inline keyboard buttons."""
        for idx, item in enumerate(payloads):
            markup = {"inline_keyboard": item.inline_keyboard} if item.inline_keyboard else None
            await self.send_message(client, chat_id, item.text, reply_markup=markup)
            if idx < len(payloads) - 1:
                await asyncio.sleep(0.35)

    async def send_document(
        self,
        client: httpx.AsyncClient,
        chat_id: str | int,
        file_path: Path,
        caption: str = "",
    ) -> dict[str, Any]:
        """Upload a local Excel or CSV report file directly into Telegram."""
        if not file_path.exists():
            raise FileNotFoundError(f"Report file not found: {file_path}")
        content = file_path.read_bytes()
        data = {"chat_id": str(chat_id)}
        if caption:
            data["caption"] = caption[:1024]
        files = {"document": (file_path.name, content)}
        return await self._post(client, "sendDocument", data=data, files=files, timeout=60.0)

    async def get_updates(
        self,
        client: httpx.AsyncClient,
        *,
        offset: int | None = None,
        timeout_seconds: int = 25,
    ) -> list[dict[str, Any]]:
        """Long-poll Telegram for incoming bot messages."""
        payload: dict[str, Any] = {
            "timeout": timeout_seconds,
            "allowed_updates": ["message"],
        }
        if offset is not None:
            payload["offset"] = offset
        res = await self._post(
            client,
            "getUpdates",
            json_data=payload,
            timeout=float(timeout_seconds + 10),
        )
        return list(res.get("result", []))
