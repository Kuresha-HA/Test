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
        "possible_outages": "Possible outage",
        "emergency_shutdowns": "Emergency shutdowns",
        "no_outages": "No outages",
        "no_data": "No data",
        "address_schedule_source": "By address",
        "mode_address_model": "{provider} (By address)",
        "mode_group_model": "{provider} (Queue {group})",
        "group_label": "Queue {group}",
        "cal_planned_summary": "Power outage",
        "cal_planned_desc": "DTEK confirmed outage • {address}",
        "cal_probable_summary": "Possible outage (weekly preset)",
        "cal_probable_desc": "DTEK weekly preset • {address}",
        "notify_group_title": "DTEK Kyiv Monitor: line assignment changed",
        "notify_group_body": (
            "Outage queue for **{address}** was automatically updated: "
            "**{old_group}** ➡️ **{new_group}**.\n\n"
            "All entity IDs and automations continue working without changes."
        ),
    },
    "uk": {
        "waiting_for_schedule": "Очікуємо графік",
        "possible_outages": "Можливе відключення",
        "emergency_shutdowns": "Екстрені відключення",
        "no_outages": "Без відключень",
        "no_data": "Немає даних",
        "address_schedule_source": "За адресою",
        "mode_address_model": "{provider} (За адресою)",
        "mode_group_model": "{provider} (Черга {group})",
        "group_label": "Черга {group}",
        "cal_planned_summary": "Підтверджене відключення світла",
        "cal_planned_desc": "Підтверджене відключення ДТЕК • {address}",
        "cal_probable_summary": "Попередній графік відключення",
        "cal_probable_desc": "Тижневий попередній графік ДТЕК • {address}",
        "notify_group_title": "DTEK Kyiv Monitor: змінено лінію живлення",
        "notify_group_body": (
            "Для адреси **{address}** чергу відключень автоматично оновлено: "
            "**{old_group}** ➡️ **{new_group}**.\n\n"
            "Усі entity_id та автоматизації продовжують працювати без змін."
        ),
    },
    "ru": {
        "waiting_for_schedule": "Ожидается график",
        "possible_outages": "Возможное отключение",
        "emergency_shutdowns": "Экстренные отключения",
        "no_outages": "Без отключений",
        "no_data": "Нет данных",
        "address_schedule_source": "По адресу",
        "mode_address_model": "{provider} (По адресу)",
        "mode_group_model": "{provider} (Очередь {group})",
        "group_label": "Очередь {group}",
        "cal_planned_summary": "Подтверждённое отключение света",
        "cal_planned_desc": "Подтверждённое отключение ДТЭК • {address}",
        "cal_probable_summary": "Предварительный график отключения",
        "cal_probable_desc": "Недельный предварительный график ДТЭК • {address}",
        "notify_group_title": "DTEK Kyiv Monitor: изменилась линия питания",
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
