"""Telegram teslim katmanı: mesaj gönderme + komut dinleme (long polling)."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

import httpx

log = logging.getLogger("quantum.telegram")
MAX_LEN = 4000


def chunks(text: str, limit: int = MAX_LEN) -> list[str]:
    if len(text) <= limit:
        return [text]
    out, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > limit:
            out.append(cur)
            cur = ""
        cur += line + "\n"
    if cur.strip():
        out.append(cur)
    return out


class Telegram:
    def __init__(self, token: str, chat_id: str, dry_run: bool = False):
        self.token = token
        self.chat_id = str(chat_id)
        self.dry_run = dry_run
        self.enabled = bool(token and chat_id) and not dry_run
        self._client = httpx.AsyncClient(timeout=40)
        self._offset = 0

    @property
    def base(self) -> str:
        return f"https://api.telegram.org/bot{self.token}"

    async def send(self, text: str, chat_id: str | None = None) -> bool:
        if not self.enabled:
            log.info("[%s] telegram mesajı:\n%s", "DRY_RUN" if self.dry_run else "telegram kapalı", text[:1500])
            return False
        ok = True
        for part in chunks(text):
            for attempt in range(3):
                try:
                    r = await self._client.post(f"{self.base}/sendMessage", json={
                        "chat_id": chat_id or self.chat_id, "text": part, "parse_mode": "HTML",
                        "disable_web_page_preview": True})
                    if r.status_code == 429:
                        await asyncio.sleep(float(r.json().get("parameters", {}).get("retry_after", 3)))
                        continue
                    if r.status_code == 400:  # HTML hatası → düz metin dene
                        r = await self._client.post(f"{self.base}/sendMessage", json={
                            "chat_id": chat_id or self.chat_id, "text": part})
                    ok = ok and r.is_success
                    break
                except httpx.HTTPError as e:
                    log.warning("telegram gönderim hatası: %s", e)
                    await asyncio.sleep(2 * (attempt + 1))
            else:
                ok = False
        return ok

    async def poll(self, handler: Callable[[str, list[str]], Awaitable[str | None]]) -> None:
        """Sadece TELEGRAM_CHAT_ID'den gelen komutlara yanıt verir."""
        if not self.enabled:
            return
        while True:
            try:
                r = await self._client.get(f"{self.base}/getUpdates",
                                           params={"timeout": 30, "offset": self._offset})
                data = r.json()
                for upd in data.get("result", []):
                    self._offset = upd["update_id"] + 1
                    msg = upd.get("message") or upd.get("edited_message") or {}
                    chat = str(msg.get("chat", {}).get("id", ""))
                    text = (msg.get("text") or "").strip()
                    if chat != self.chat_id or not text.startswith("/"):
                        continue
                    parts = text.split()
                    cmd = parts[0].split("@")[0][1:].lower()
                    try:
                        reply = await handler(cmd, parts[1:])
                    except Exception as e:  # noqa: BLE001
                        log.exception("komut hatası")
                        reply = f"⚠️ Komut işlenemedi: {e}"
                    if reply:
                        await self.send(reply)
            except (httpx.HTTPError, ValueError) as e:
                log.warning("telegram poll hatası: %s", e)
                await asyncio.sleep(5)

    async def close(self) -> None:
        await self._client.aclose()
