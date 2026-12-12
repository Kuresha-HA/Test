"""Runtime localization helpers for Yasno Monitor."""

from __future__ import annotations


def resolve_lang(language: str | None) -> str:
    """Resolve Home Assistant language code to 'ru', 'uk', or 'en'."""
    if not language:
        return "en"
    code = language.split("-", 1)[0].split("_", 1)[0].lower()
    if code == "ru":
        return "ru"
    if code in ("uk", "ua"):
        return "uk"
    return "en"


TEXTS: dict[str, dict[str, str]] = {
    "en": {
        "waiting_for_schedule": "Waiting for schedule",
        "emergency_shutdowns": "Emergency shutdowns",
        "no_outages": "No outages",
        "no_data": "No data",
        "mode_address_model": "{provider} (By address)",
        "mode_group_model": "{provider} (Queue {group})",
        "group_label": "Queue {group}",
        "cal_planned_summary": "Power outage (Queue {group})",
        "cal_planned_desc": "Planned outage • {address}",
        "cal_probable_summary": "Probable outage (Queue {group})",
        "cal_probable_desc": "Weekly probable outage slot • {address}",
        "notify_group_title": "Yasno Monitor: Queue changed",
        "notify_group_body": (
            "Outage queue for **{address}** was automatically updated: "
            "**{old_group}** ➡️ **{new_group}**.\n\n"
            "All entity IDs and automations continue working without changes."
        ),
    },
    "uk": {
        "waiting_for_schedule": "Очікуємо графік",
        "emergency_shutdowns": "Екстрені відключення",
        "no_outages": "Без відключень",
        "no_data": "Немає даних",
        "mode_address_model": "{provider} (За адресою)",
        "mode_group_model": "{provider} (Черга {group})",
        "group_label": "Черга {group}",
        "cal_planned_summary": "Відключення світла (Черга {group})",
        "cal_planned_desc": "Планове відключення • {address}",
        "cal_probable_summary": "Можливе відключення (Черга {group})",
        "cal_probable_desc": "Можливе відключення (сіра зона) • {address}",
        "notify_group_title": "Yasno Monitor: змінилась черга",
        "notify_group_body": (
            "Для адреси **{address}** чергу відключень автоматично оновлено: "
            "**{old_group}** ➡️ **{new_group}**.\n\n"
            "Усі entity_id та автоматизації продовжують працювати без змін."
        ),
    },
    "ru": {
        "waiting_for_schedule": "Ожидается график",
        "emergency_shutdowns": "Экстренные отключения",
        "no_outages": "Без отключений",
        "no_data": "Нет данных",
        "mode_address_model": "{provider} (По адресу)",
        "mode_group_model": "{provider} (Очередь {group})",
        "group_label": "Очередь {group}",
        "cal_planned_summary": "Отключение света (Очередь {group})",
        "cal_planned_desc": "Плановое отключение • {address}",
        "cal_probable_summary": "Возможное отключение (Очередь {group})",
        "cal_probable_desc": "Возможное отключение (серая зона) • {address}",
        "notify_group_title": "Yasno Monitor: изменилась очередь",
        "notify_group_body": (
            "Для адреса **{address}** очередь отключений автоматически обновлена: "
            "**{old_group}** ➡️ **{new_group}**.\n\n"
            "Все entity_id и автоматизации продолжают работать без изменений."
        ),
    },
}


def tr(lang: str, key: str, **kwargs: object) -> str:
    """Look up a localized template string and format placeholders safely."""
    bucket = TEXTS.get(lang) or TEXTS["en"]
    template = bucket.get(key) or TEXTS["en"][key]
    return template.format(**kwargs) if kwargs else template
