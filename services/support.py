"""Содержимое экрана поддержки из настроек базы."""

from __future__ import annotations

from dataclasses import dataclass

from database.repo import Repo
from utils import i18n
from utils.support import DEFAULT_CONTACT, contact_url, normalize_contact


@dataclass(frozen=True)
class SupportInfo:
    text: str
    contact: str
    url: str
    show_button: bool


async def get_support(repo: Repo, lang: str | None) -> SupportInfo:
    custom = (await repo.get_setting("support_text", "") or "").strip()
    text = custom or i18n.t(lang, "support_default_text")
    raw_contact = (await repo.get_setting("support_contact", DEFAULT_CONTACT) or "").strip()
    contact = normalize_contact(raw_contact) or DEFAULT_CONTACT
    show_button = await repo.get_bool_setting("support_show_button", True)
    return SupportInfo(text=text, contact=contact, url=contact_url(contact), show_button=show_button)
