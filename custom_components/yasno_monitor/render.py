"""Schedule image renderer for Yasno Monitor (PNG via Pillow)."""

from __future__ import annotations

from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

# Valid half-hour states
STATE_ON = "on"
STATE_OFF = "off"
STATE_POSSIBLE = "possible"
STATE_EMERGENCY = "emergency"

_VALID_STATES = {STATE_ON, STATE_OFF, STATE_POSSIBLE, STATE_EMERGENCY}

# Colors matching the Yasno mobile app look with crisp high-contrast Telegram readability
_BG_CARD = (255, 255, 255, 255)         # #FFFFFF
_BORDER_CARD = (229, 231, 235, 255)     # #E5E7EB
_BORDER_SPLIT = (203, 213, 225, 255)    # #CBD5E1
_TEXT_PRIMARY = (17, 24, 39, 255)       # #111827
_TEXT_LEGEND = (17, 24, 39, 255)        # #111827

_PILL_BAR_BG = (243, 244, 246, 255)     # #F3F4F6
_BADGE_BG = (239, 246, 255, 255)        # #EFF6FF
_BADGE_BORDER = (191, 219, 254, 255)    # #BFDBFE
_BADGE_TEXT = (29, 78, 216, 255)        # #1D4ED8

_EMERG_BG = (254, 226, 226, 255)        # #FEE2E2
_EMERG_BORDER = (252, 165, 165, 255)    # #FCA5A5
_EMERG_TEXT = (185, 28, 28, 255)        # #B91C1C
_EMERG_FILL = (220, 38, 38, 255)        # #DC2626

# Red-tinted palette when emergency shutdowns interrupt a known schedule
_EMERG_ON_FILL = (255, 228, 230, 255)       # #FFE4E6
_EMERG_ON_BORDER = (253, 164, 175, 255)     # #FDA4AF
_EMERG_ON_TEXT = (136, 19, 55, 255)         # #881337
_EMERG_ON_BOLT = (225, 29, 72, 255)         # #E11D48

_EMERG_OFF_FILL = (153, 27, 27, 255)        # #991B1B
_EMERG_OFF_BORDER = (127, 29, 29, 255)      # #7F1D1D

_EMERG_POSS_FILL = (252, 165, 165, 255)     # #FCA5A5
_EMERG_POSS_BORDER = (239, 68, 68, 255)     # #EF4444
_EMERG_POSS_ICON = (127, 29, 29, 255)       # #7F1D1D

_NAVY_FILL = (27, 42, 74, 255)          # #1B2A4A
_GRAY_FILL = (229, 231, 235, 255)       # #E5E7EB
_GRAY_BORDER = (209, 213, 219, 255)     # #D1D5DB
_GRAY_TEXT = (55, 65, 81, 255)          # #374151
_GRAY_ICON = (107, 114, 128, 255)       # #6B7280
_YELLOW_BOLT = (245, 158, 11, 255)      # #F59E0B
_CURRENT_RING = (249, 115, 22, 255)    # #F97316

_TILE_STYLE_NORMAL: dict[str, dict[str, Any]] = {
    STATE_ON: {
        "fill": (255, 255, 255, 255),
        "border": (209, 213, 219, 255),
        "text": _TEXT_PRIMARY,
        "bolt": _YELLOW_BOLT,
        "slashed": False,
    },
    STATE_OFF: {
        "fill": _NAVY_FILL,
        "border": _NAVY_FILL,
        "text": (255, 255, 255, 255),
        "bolt": (255, 255, 255, 255),
        "slashed": True,
    },
    STATE_POSSIBLE: {
        "fill": _GRAY_FILL,
        "border": _GRAY_BORDER,
        "text": _GRAY_TEXT,
        "bolt": _GRAY_ICON,
        "slashed": True,
    },
    STATE_EMERGENCY: {
        "fill": _EMERG_FILL,
        "border": _EMERG_TEXT,
        "text": (255, 255, 255, 255),
        "bolt": (255, 255, 255, 255),
        "slashed": True,
    },
}

_TILE_STYLE_EMERGENCY: dict[str, dict[str, Any]] = {
    STATE_ON: {
        "fill": _EMERG_ON_FILL,
        "border": _EMERG_ON_BORDER,
        "text": _EMERG_ON_TEXT,
        "bolt": _EMERG_ON_BOLT,
        "slashed": False,
    },
    STATE_OFF: {
        "fill": _EMERG_OFF_FILL,
        "border": _EMERG_OFF_BORDER,
        "text": (255, 255, 255, 255),
        "bolt": (255, 255, 255, 255),
        "slashed": True,
    },
    STATE_POSSIBLE: {
        "fill": _EMERG_POSS_FILL,
        "border": _EMERG_POSS_BORDER,
        "text": _EMERG_POSS_ICON,
        "bolt": _EMERG_POSS_ICON,
        "slashed": True,
    },
    STATE_EMERGENCY: {
        "fill": _EMERG_FILL,
        "border": _EMERG_TEXT,
        "text": (255, 255, 255, 255),
        "bolt": (255, 255, 255, 255),
        "slashed": True,
    },
}

_RENDER_STRINGS: dict[str, dict[str, Any]] = {
    "uk": {
        "header": "Графік • {day}, {date}",
        "queue": "Черга {group}",
        "today": "Сьогодні",
        "tomorrow": "Завтра",
        "emergency_banner": "Екстрені відключення — графік не діє",
        "weekdays": ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"],
        "legend_current": "поточний час",
        "legend_on": "є світло",
        "legend_off": "немає світла",
        "legend_possible": "можливе відключення",
        "legend_emerg_on": "було б світло",
        "legend_emerg_off": "не було б світла",
        "legend_emerg_possible": "сіра зона",
        "legend_emergency": "екстрене відключення",
        "footer_no_outages": "Без планових відключень",
        "footer_waiting": "Очікується графік",
        "footer_emergency_plain": "Екстрені відключення — час невідомий",
        "footer_emergency_preserved": "Графік не діє! {slots}",
        "footer_emergency_preserved_no_slots": "Графік не діє — показаний останній",
        "footer_hours": "{hours} год",
    },
    "ru": {
        "header": "График • {day}, {date}",
        "queue": "Очередь {group}",
        "today": "Сегодня",
        "tomorrow": "Завтра",
        "emergency_banner": "Экстренные отключения — график не действует",
        "weekdays": ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"],
        "legend_current": "текущий час",
        "legend_on": "есть свет",
        "legend_off": "нет света",
        "legend_possible": "возможное отключение",
        "legend_emerg_on": "был бы свет",
        "legend_emerg_off": "не было бы света",
        "legend_emerg_possible": "серая зона",
        "legend_emergency": "экстренное отключение",
        "footer_no_outages": "Без плановых отключений",
        "footer_waiting": "Ожидается график",
        "footer_emergency_plain": "Экстренные отключения — время неизвестно",
        "footer_emergency_preserved": "График не действует! {slots}",
        "footer_emergency_preserved_no_slots": "График не действует — показан последний",
        "footer_hours": "{hours} ч",
    },
    "en": {
        "header": "Schedule • {day}, {date}",
        "queue": "Queue {group}",
        "today": "Today",
        "tomorrow": "Tomorrow",
        "emergency_banner": "Emergency shutdowns — schedule suspended",
        "weekdays": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        "legend_current": "current hour",
        "legend_on": "power on",
        "legend_off": "power off",
        "legend_possible": "possible outage",
        "legend_emerg_on": "would have power",
        "legend_emerg_off": "would be off",
        "legend_emerg_possible": "gray zone",
        "legend_emergency": "emergency shutdown",
        "footer_no_outages": "No scheduled outages",
        "footer_waiting": "Waiting for schedule",
        "footer_emergency_plain": "Emergency shutdowns — restoration unknown",
        "footer_emergency_preserved": "Suspended! {slots}",
        "footer_emergency_preserved_no_slots": "Schedule suspended — showing last",
        "footer_hours": "{hours} h",
    },
}


def _find_font_path(bold: bool) -> str | None:
    """Locate a Cyrillic-capable TrueType font across HA Linux/Alpine and Windows."""
    here = Path(__file__).resolve().parent
    local_candidates = (
        [here / "fonts" / "DejaVuSans-Bold.ttf", here / "fonts" / "Roboto-Bold.ttf"]
        if bold
        else [here / "fonts" / "DejaVuSans.ttf", here / "fonts" / "Roboto-Regular.ttf"]
    )
    system_candidates = (
        [
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
            Path("/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"),
            Path("/usr/share/fonts/ttf-dejavu/DejaVuSans-Bold.ttf"),
            Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
            Path("/usr/share/fonts/noto/NotoSans-Bold.ttf"),
            Path("C:/Windows/Fonts/segoeuib.ttf"),
            Path("C:/Windows/Fonts/arialbd.ttf"),
        ]
        if bold
        else [
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/ttf-dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
            Path("/usr/share/fonts/noto/NotoSans-Regular.ttf"),
            Path("C:/Windows/Fonts/segoeui.ttf"),
            Path("C:/Windows/Fonts/arial.ttf"),
        ]
    )
    for path in [*local_candidates, *system_candidates]:
        if path.is_file():
            return str(path)
    return None


def _load_font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load a scalable TrueType font with fallback to Pillow's built-in font."""
    path = _find_font_path(bold)
    if path is not None:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            pass
    return ImageFont.load_default()


def _text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> tuple[int, int]:
    """Measure rendered text width and height cleanly."""
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0], bbox[3] - bbox[1]


def _fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    sizes: tuple[int, ...],
    *,
    bold: bool = True,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Pick the largest font size from sizes that fits within max_width."""
    for sz in sizes:
        font = _load_font(sz, bold=bold)
        tw, _ = _text_size(draw, text, font)
        if tw <= max_width:
            return font
    return _load_font(sizes[-1], bold=bold)


def _draw_bolt(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    size: float,
    color: tuple[int, int, int, int],
    *,
    slashed: bool = False,
    slash_bg: tuple[int, int, int, int] | None = None,
) -> None:
    """Draw a crisp vector lightning bolt (optionally with a diagonal slash)."""
    pts_norm = [
        (0.10, -0.50),
        (-0.36, 0.06),
        (-0.04, 0.06),
        (-0.14, 0.50),
        (0.36, -0.06),
        (0.04, -0.06),
    ]
    pts = [(cx + px * size, cy + py * size) for px, py in pts_norm]
    draw.polygon(pts, fill=color)

    if slashed:
        half = size * 0.46
        if slash_bg is not None:
            draw.line(
                [(cx - half, cy - half), (cx + half, cy + half)],
                fill=slash_bg,
                width=max(5, round(size * 0.22)),
            )
        draw.line(
            [(cx - half, cy - half), (cx + half, cy + half)],
            fill=color,
            width=max(3, round(size * 0.12)),
        )


def _rounded_mask(width: int, height: int, radius: int) -> Image.Image:
    """Create a 2x-supersampled antialiased rounded rectangle alpha mask."""
    scale = 2
    mask = Image.new("L", (width * scale, height * scale), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle(
        [0, 0, width * scale - 1, height * scale - 1],
        radius=radius * scale,
        fill=255,
    )
    return mask.resize((width, height), Image.Resampling.LANCZOS)


def _draw_split_tile(
    canvas: Image.Image,
    x: int,
    y: int,
    width: int,
    height: int,
    radius: int,
    left_state: str,
    right_state: str,
    label: str,
    font: ImageFont.ImageFont,
    palette: dict[str, dict[str, Any]],
    border_color: tuple[int, int, int, int],
) -> None:
    """Render a 50/50 split half-hour tile with contrasting left/right text."""
    left_style = palette.get(left_state, palette[STATE_ON])
    right_style = palette.get(right_state, palette[STATE_ON])

    tile = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    tdraw = ImageDraw.Draw(tile)
    half_w = width // 2
    tdraw.rectangle([0, 0, half_w, height], fill=left_style["fill"])
    tdraw.rectangle([half_w, 0, width, height], fill=right_style["fill"])

    mask = _rounded_mask(width, height, radius)
    rounded = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    rounded.paste(tile, (0, 0), mask)

    left_txt_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    right_txt_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ldraw = ImageDraw.Draw(left_txt_layer)
    rdraw = ImageDraw.Draw(right_txt_layer)
    ldraw.text((width / 2, height / 2), label, font=font, fill=left_style["text"], anchor="mm")
    rdraw.text((width / 2, height / 2), label, font=font, fill=right_style["text"], anchor="mm")

    left_crop = left_txt_layer.crop((0, 0, half_w, height))
    right_crop = right_txt_layer.crop((half_w, 0, width, height))
    rounded.alpha_composite(left_crop, (0, 0))
    rounded.alpha_composite(right_crop, (half_w, 0))

    bdraw = ImageDraw.Draw(rounded)
    bdraw.rounded_rectangle(
        [0, 0, width - 1, height - 1],
        radius=radius,
        outline=border_color,
        width=2,
    )
    canvas.alpha_composite(rounded, (x, y))


def _resolve_slots(
    half_hours_48: list[str] | None, is_emergency: bool
) -> tuple[list[str], bool]:
    """Return normalized 48 half-hour states and whether emergency used a preserved schedule."""
    has_preserved = bool(half_hours_48 and len(half_hours_48) >= 48)
    if is_emergency and not has_preserved:
        return [STATE_EMERGENCY] * 48, False

    padded = list(half_hours_48 or [])
    if len(padded) < 48:
        padded.extend([STATE_ON] * (48 - len(padded)))
    normalized = [s if s in _VALID_STATES else STATE_ON for s in padded[:48]]
    return normalized, bool(is_emergency and has_preserved)


def _draw_legend_item(
    draw: ImageDraw.ImageDraw,
    dot_cx: int,
    row_y: int,
    txt_x: int,
    label: str,
    font: ImageFont.ImageFont,
    *,
    fill: tuple[int, int, int, int] | None = None,
    outline: tuple[int, int, int, int] | None = None,
    outline_width: int = 2,
    text_color: tuple[int, int, int, int] = _TEXT_LEGEND,
) -> None:
    """Draw a single aligned legend dot + text label."""
    dot_r = 14
    cy = row_y + 18
    draw.ellipse(
        [dot_cx - dot_r, cy - dot_r, dot_cx + dot_r, cy + dot_r],
        fill=fill,
        outline=outline,
        width=outline_width if outline is not None else 0,
    )
    draw.text((txt_x, cy), label, font=font, fill=text_color, anchor="lm")


def render_schedule_png(
    *,
    half_hours_48: list[str],
    day_date: date,
    group: str,
    is_today: bool = True,
    is_emergency: bool = False,
    current_hour: int | None = None,
    updated_text: str | None = None,
    slots_text: str | None = None,
    total_outage_hours: float | None = None,
    lang: str = "uk",
) -> bytes:
    """Render a full-width Telegram-friendly 24-hour outage schedule grid as PNG bytes."""
    strings = _RENDER_STRINGS.get(lang, _RENDER_STRINGS["uk"])
    slots, has_preserved_emergency = _resolve_slots(half_hours_48, is_emergency)
    palette = _TILE_STYLE_EMERGENCY if is_emergency else _TILE_STYLE_NORMAL
    split_border = _EMERG_ON_BORDER if is_emergency else _BORDER_SPLIT

    width, height = 740, 972
    img = Image.new("RGBA", (width, height), _BG_CARD)
    draw = ImageDraw.Draw(img)

    # Large, bold typography for instant in-chat mobile readability
    f_badge = _load_font(31, bold=True)
    f_day = _load_font(28 if not is_emergency else 26, bold=False)
    f_day_active = _load_font(28 if not is_emergency else 26, bold=True)
    f_tile = _load_font(38, bold=True)
    f_tile_split = _load_font(40, bold=True)
    f_legend = _load_font(29, bold=True)

    cx = 14
    cx2 = width - 14
    cw = cx2 - cx  # 712 px

    # Header: Queue badge + Title/Date
    queue_label = strings["queue"].format(group=group)
    qw, _ = _text_size(draw, queue_label, f_badge)
    badge_w = qw + 28
    badge_h = 50
    badge_x = cx2 - badge_w
    badge_y = 14
    draw.rounded_rectangle(
        [badge_x, badge_y, cx2, badge_y + badge_h],
        radius=25,
        fill=_EMERG_BG if is_emergency else _BADGE_BG,
        outline=_EMERG_BORDER if is_emergency else _BADGE_BORDER,
        width=2,
    )
    draw.text(
        (badge_x + badge_w / 2, badge_y + badge_h / 2),
        queue_label,
        font=f_badge,
        fill=_EMERG_TEXT if is_emergency else _BADGE_TEXT,
        anchor="mm",
    )

    day_prefix = strings["today"] if is_today else strings["tomorrow"]
    header_left = strings["header"].format(day=day_prefix, date=day_date.strftime("%d.%m"))
    f_header = _fit_font(draw, header_left, badge_x - cx - 12, (40, 36, 32, 28), bold=True)
    draw.text((cx, 39), header_left, font=f_header, fill=_TEXT_PRIMARY, anchor="lm")

    # Emergency banner
    bar_y = 74
    bar_h = 50
    if is_emergency:
        banner_y = 70
        banner_h = 48
        draw.rounded_rectangle(
            [cx, banner_y, cx2, banner_y + banner_h],
            radius=14,
            fill=_EMERG_BG,
            outline=_EMERG_BORDER,
            width=2,
        )
        f_banner = _fit_font(draw, strings["emergency_banner"], cw - 20, (28, 25, 22), bold=True)
        draw.text(
            (cx + cw / 2, banner_y + banner_h / 2),
            strings["emergency_banner"],
            font=f_banner,
            fill=_EMERG_TEXT,
            anchor="mm",
        )
        bar_y = 126
        bar_h = 46

    # Weekday bar
    draw.rounded_rectangle([cx, bar_y, cx2, bar_y + bar_h], radius=bar_h // 2, fill=_PILL_BAR_BG)
    weekdays: list[str] = strings["weekdays"]
    active_wd = day_date.weekday()
    seg_w = (cw - 10) / 7.0
    for idx, wd_label in enumerate(weekdays):
        sx = cx + 5 + idx * seg_w
        if idx == active_wd:
            pill_fill = _EMERG_FILL if is_emergency else _BG_CARD
            txt_fill = (255, 255, 255, 255) if is_emergency else _TEXT_PRIMARY
            draw.rounded_rectangle(
                [sx + 2, bar_y + 4, sx + seg_w - 2, bar_y + bar_h - 4],
                radius=(bar_h - 8) // 2,
                fill=pill_fill,
                outline=None if is_emergency else _BORDER_CARD,
                width=0 if is_emergency else 2,
            )
            draw.text(
                (sx + seg_w / 2, bar_y + bar_h / 2),
                wd_label,
                font=f_day_active,
                fill=txt_fill,
                anchor="mm",
            )
        else:
            draw.text(
                (sx + seg_w / 2, bar_y + bar_h / 2),
                wd_label,
                font=f_day,
                fill=_TEXT_LEGEND,
                anchor="mm",
            )

    # Squarer 4x6 Hour Grid (170x100 normal, 170x92 emergency — tiles untouched)
    grid_y = 184 if is_emergency else 136
    cols = 4
    rows = 6
    gap_x = 10
    gap_y = 10
    tile_w = (cw - (cols - 1) * gap_x) // cols  # 170 px
    tile_h = 92 if is_emergency else 100
    tile_radius = 16

    for hour in range(24):
        row = hour // cols
        col = hour % cols
        tx = cx + col * (tile_w + gap_x)
        ty = grid_y + row * (tile_h + gap_y)
        label = f"{hour:02d}:00"
        left_st = slots[2 * hour]
        right_st = slots[2 * hour + 1]

        if left_st != right_st:
            _draw_split_tile(
                img,
                tx,
                ty,
                tile_w,
                tile_h,
                tile_radius,
                left_st,
                right_st,
                label,
                f_tile_split,
                palette,
                split_border,
            )
        else:
            st = palette.get(left_st, palette[STATE_ON])
            draw.rounded_rectangle(
                [tx, ty, tx + tile_w, ty + tile_h],
                radius=tile_radius,
                fill=st["fill"],
                outline=st["border"],
                width=2,
            )
            tw, _ = _text_size(draw, label, f_tile)
            icon_w = 28
            inner_gap = 6
            total_w = icon_w + inner_gap + tw
            start_x = tx + (tile_w - total_w) / 2
            cy = ty + tile_h / 2

            _draw_bolt(
                draw,
                start_x + icon_w / 2,
                cy,
                28,
                st["bolt"],
                slashed=st["slashed"],
                slash_bg=st["fill"] if st["slashed"] else None,
            )

            draw.text(
                (start_x + icon_w + inner_gap, cy),
                label,
                font=f_tile,
                fill=st["text"],
                anchor="lm",
            )

        if is_today and current_hour is not None and hour == current_hour:
            draw.rounded_rectangle(
                [tx, ty, tx + tile_w, ty + tile_h],
                radius=tile_radius,
                outline=_BG_CARD,
                width=3,
            )
            draw.rounded_rectangle(
                [tx - 5, ty - 5, tx + tile_w + 5, ty + tile_h + 5],
                radius=tile_radius + 4,
                outline=_CURRENT_RING,
                width=6,
            )

    # Divider above 2x2 legend
    div_y = 798
    draw.line([(cx, div_y), (cx2, div_y)], fill=_BORDER_CARD, width=2)

    leg_y1 = 810
    leg_y2 = 854
    c1_dot, c1_txt = 28, 52
    c2_dot, c2_txt = 300, 324

    _draw_legend_item(
        draw,
        c1_dot,
        leg_y1,
        c1_txt,
        strings["legend_current"],
        f_legend,
        outline=_CURRENT_RING,
        outline_width=4,
    )

    if is_emergency and has_preserved_emergency:
        _draw_legend_item(
            draw,
            c1_dot,
            leg_y2,
            c1_txt,
            strings["legend_emerg_on"],
            f_legend,
            fill=_EMERG_ON_FILL,
            outline=_EMERG_ON_BORDER,
        )
        _draw_legend_item(
            draw,
            c2_dot,
            leg_y1,
            c2_txt,
            strings["legend_emerg_off"],
            f_legend,
            fill=_EMERG_OFF_FILL,
        )
        _draw_legend_item(
            draw,
            c2_dot,
            leg_y2,
            c2_txt,
            strings["legend_emerg_possible"],
            f_legend,
            fill=_EMERG_POSS_FILL,
            outline=_EMERG_POSS_BORDER,
        )
    elif is_emergency:
        _draw_legend_item(
            draw,
            c2_dot,
            leg_y1,
            c2_txt,
            strings["legend_emergency"],
            f_legend,
            fill=_EMERG_FILL,
            text_color=_EMERG_TEXT,
        )
    else:
        _draw_legend_item(
            draw,
            c1_dot,
            leg_y2,
            c1_txt,
            strings["legend_on"],
            f_legend,
            fill=_BG_CARD,
            outline=_BORDER_SPLIT,
        )
        _draw_legend_item(
            draw,
            c2_dot,
            leg_y1,
            c2_txt,
            strings["legend_off"],
            f_legend,
            fill=_NAVY_FILL,
        )
        _draw_legend_item(
            draw,
            c2_dot,
            leg_y2,
            c2_txt,
            strings["legend_possible"],
            f_legend,
            fill=_GRAY_FILL,
            outline=_GRAY_BORDER,
        )

    # Large bold Footer Pill
    footer_y = 902
    footer_h = 54
    has_slots = bool(
        slots_text and slots_text not in {strings["footer_waiting"], strings["footer_no_outages"]}
    )

    if is_emergency and has_preserved_emergency:
        footer_str = (
            strings["footer_emergency_preserved"].format(slots=slots_text)
            if has_slots
            else strings["footer_emergency_preserved_no_slots"]
        )
        pill_bg, pill_border, pill_txt = _EMERG_BG, _EMERG_BORDER, _EMERG_TEXT
    elif is_emergency:
        footer_str = strings["footer_emergency_plain"]
        pill_bg, pill_border, pill_txt = _EMERG_BG, _EMERG_BORDER, _EMERG_TEXT
    else:
        parts: list[str] = []
        if has_slots and slots_text:
            parts.append(slots_text)
        elif total_outage_hours == 0:
            parts.append(strings["footer_no_outages"])
        else:
            parts.append(slots_text or strings["footer_waiting"])
        if total_outage_hours is not None:
            parts.append(strings["footer_hours"].format(hours=f"{total_outage_hours:g}"))
        footer_str = "  •  ".join(parts)
        pill_bg, pill_border, pill_txt = _PILL_BAR_BG, _BORDER_CARD, _TEXT_PRIMARY

    draw.rounded_rectangle(
        [cx, footer_y, cx2, footer_y + footer_h],
        radius=14,
        fill=pill_bg,
        outline=pill_border,
        width=2 if is_emergency else 1,
    )
    f_footer = _fit_font(draw, footer_str, cw - 24, (29, 26, 23, 20), bold=True)
    draw.text(
        (cx + cw / 2, footer_y + footer_h / 2),
        footer_str,
        font=f_footer,
        fill=pill_txt,
        anchor="mm",
    )

    buf = BytesIO()
    img.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()
