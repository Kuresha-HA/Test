# Yasno Monitor для Home Assistant

![Yasno Monitor](https://raw.githubusercontent.com/Kuresha-HA/Yasno_Monitor/main/assets/social_preview.png)

<p align="center">
  <a href="README.md">🇬🇧 English</a> &nbsp;|&nbsp; <strong>🇺🇦 Українська</strong>
</p>

<p align="center">
  <a href="https://github.com/hacs/integration"><img src="https://img.shields.io/badge/HACS-Custom-41BDF5.svg" alt="HACS Custom"></a>
  <a href="https://github.com/Kuresha-HA/Yasno_Monitor/releases"><img src="https://img.shields.io/github/v/release/Kuresha-HA/Yasno_Monitor" alt="Latest Release"></a>
  <a href="https://github.com/Kuresha-HA/Yasno_Monitor/actions/workflows/validate.yml"><img src="https://github.com/Kuresha-HA/Yasno_Monitor/actions/workflows/validate.yml/badge.svg" alt="Validate Integration"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License: MIT"></a>
</p>

**Yasno Monitor** — швидка та надійна інтеграція для **Home Assistant**, яка відстежує графіки відключень електроенергії **Yasno** (Київ, Дніпро та область) напряму через офіційне публічне JSON API (`app.yasno.ua`) — **без HTML-парсингу вебсторінок, без капч і блокувань антиботу**.

---

## Чому саме Yasno Monitor?

| Проблема інших інтеграцій | Як вирішено в Yasno Monitor |
|---|---|
| `ha-yasno-outages` «падає» й вимагає ручного Repair після кожної перенумерації `streetId` / `houseId` у Yasno | **Самолікування адреси (Self-Healing):** зберігаються текстові назви (`місто / вулиця / будинок`). При `404` або плановій перевірці інтеграція сама знаходить нові ID та актуальну чергу |
| При переведенні будинку в іншу чергу (`45.1 → 46.1`) створюються дублікати сутностей `..._2` і ламаються автоматизації | **`unique_id` без номера групи:** кожна сутність має стабільний `entry_id_key`. Зміна черги відбувається «на льоту» без зміни `entity_id`, з подією `yasno_monitor_group_changed` |
| Парсери сайтів кожні ~20 хв провалюються в `unavailable` через WAF/антибот | **Anti-Flicker JSON-кеш:** при тимчасовому збої мережі сенсори не обнуляються — зберігається останній валідний графік, а діагностика `connection` показує `degraded`/`error` |
| Повільне опитування (15 хв) та затримка старого слоту після `XX:00` | Опитування API кожні **5 хв** (`1–60` хв у налаштуваннях) + **локальний таймер `:00`** миттєво оновлює лічильники хвилин та межі слотів |
| Бракує готових сенсорів для дашбордів і Telegram-каналів | Вбудовані `minutes_to_outage`, `minutes_to_connectivity`, `schedule_today` / `tomorrow`, `total_outage_today` / `tomorrow`, `group` та масив `half_hours_48` |

---

## Встановлення через HACS

### Встановлення в 1 клік

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Kuresha-HA&repository=Yasno_Monitor&category=integration)

### Ручне встановлення

1. Відкрийте **HACS → Інтеграції → ⋮ (меню у правому верхньому куті) → Користувацькі репозиторії (Custom repositories)**.
2. Вставте посилання:
   ```text
   https://github.com/Kuresha-HA/Yasno_Monitor
   ```
3. Категорія: **Integration** → натисніть **Додати (Add)**.
4. Знайдіть **Yasno Monitor**, натисніть **Завантажити (Download)** та **перезапустіть Home Assistant**.
5. Перейдіть у **Налаштування → Пристрої та служби → Додати інтеграцію → Yasno Monitor**.

---

## Налаштування та параметри

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=yasno_monitor)

- **Режим «За адресою» (рекомендовано):**
  Оберіть **Регіон → Оператора (ОСР) → Населений пункт (для регіонів із містами, напр. Дніпро) → Пошук і вибір вулиці → Пошук і вибір будинку**.
  Інтеграція запам'ятає текстову адресу й надалі автоматично підтягуватиме нові ID та зміну черги будинку.
- **Режим «За чергою»:**
  Швидке підключення напряму за номером групи (наприклад, `46.1`).
- **Параметри (`Налаштувати`):**
  - **Інтервал опитування графіка (`scan_interval`):** `1–60` хв (за замовчуванням `5` хв).
  - **Інтервал перевірки адреси й черги (`address_check_interval`):** `1–24` год (за замовчуванням `1` год).
  - **Зберігати графік під час екстрених (`preserve_schedule_on_emergency`):** залишати останні планові слоти як орієнтир, доки активні екстрені відключення (за замовчуванням `true`).
  - **Сповіщати про зміну черги (`notify_group_change`):** створювати сповіщення в HA при перенесенні будинку в іншу чергу (за замовчуванням `true`).
- **Переналаштування (Reconfigure):** зміна адреси або режиму роботи будь-коли без втрати історії та `entity_id`.

---

## Сутності (`21` на один запис)

### Сенсори (`sensor.*`)

| Ключ сутності | Опис | Приклад / Примітки |
|---|---|---|
| `electricity` | Поточний стан за графіком | `normal`, `outage`, `emergency`, `no_outages`, `unknown` |
| `group` | Актуальна черга будинку | `46.1` (атрибути: `address`, `street_id`, `house_id`, `previous_group`, `address_auto_heals`) |
| `next_planned_outage` | Наступне планове відключення | ISO timestamp або `unknown` |
| `next_connectivity` | Очікуване повернення світла (зі склеюванням через `00:00`) | ISO timestamp або `unknown` |
| `next_probable_outage` | Наступне можливе відключення («сіра зона») | ISO timestamp або `unknown` |
| `minutes_to_outage` | Хвилин до наступного планового відключення (`min`) | `15` (оновлюється локально щохвилини) |
| `minutes_to_connectivity` | Хвилин до очікуваного включення (`min`) | `150` (оновлюється локально щохвилини) |
| `status_today` | Режим графіка на сьогодні | `schedule_applies`, `no_outages`, `waiting_for_schedule`, `emergency_shutdowns`, `unknown` |
| `status_tomorrow` | Режим графіка на завтра | `waiting_for_schedule`, `schedule_applies`, ... |
| `schedule_today` | Читабельний розклад на сьогодні | `00:00–04:00, 09:00–15:00, 19:00–00:00` (атрибути: `slots`, `slots_count`, `total_outage_hours`, `half_hours_48`) |
| `schedule_tomorrow` | Читабельний розклад на завтра | `Очікуємо графік` або список вікон |
| `total_outage_today` | Сумарно годин без світла сьогодні (`h`) | `15.0` |
| `total_outage_tomorrow` | Сумарно годин без світла завтра (`h`) | `0.0` |
| `schedule_updated_on` | Час оновлення на сервері Yasno (`diagnostic`) | ISO timestamp |
| `connection` | Стан з'єднання з API Yasno (`diagnostic`) | `ok`, `degraded`, `error` (`consecutive_failures`, `last_error`, `last_success`, `address_auto_heals`) |

### Бінарні сенсори, календарі та кнопки

| Платформа | Ключ сутності | Опис |
|---|---|---|
| `binary_sensor` | `power_scheduled` | `on` — за графіком світло є, `off` — планове відключення, `unknown` — графік/слоти відсутні (наприклад, екстрені без слотів) |
| `binary_sensor` | `emergency_outages` | `on`, коли введено екстрені відключення (`EmergencyShutdowns`) |
| `calendar` | `planned_outages` | Календар планових відключень (суміжні слоти через опівніч об'єднані) |
| `calendar` | `probable_outages` | Календар можливих тижневих відключень |
| `button` | `refresh_schedule` | Примусово оновити графік прямо зараз |
| `button` | `recheck_address` | Примусово перевірити адресу та чергу (у режимі «За адресою») |

---

## Приклади автоматизацій

### 1. Сповіщення в Telegram при зміні черги (`yasno_monitor_group_changed`)

```yaml
automation:
  - alias: "Yasno: Змінилась черга будинку"
    trigger:
      - trigger: event
        event_type: yasno_monitor_group_changed
    action:
      - action: notify.telegram
        data:
          message: >-
            🔄 ДТЕК/Yasno змінили чергу для {{ trigger.event.data.address }}:
            {{ trigger.event.data.old_group }} ➡️ {{ trigger.event.data.new_group }}
```

### 2. Попередження за 15 хвилин до планового відключення

```yaml
automation:
  - alias: "Yasno: Попередження за 15 хв"
    trigger:
      - trigger: numeric_state
        entity_id: sensor.my_home_minutes_to_outage
        below: 16
    condition:
      - condition: state
        entity_id: binary_sensor.my_home_emergency_outages
        state: "off"
    action:
      - action: notify.telegram
        data:
          message: >-
            ⚠️ Заплановане відключення через {{ states('sensor.my_home_minutes_to_outage') }} хв
            (очікуване включення о {{ as_timestamp(states('sensor.my_home_next_connectivity')) | timestamp_custom('%H:%M') }}).
```

---

## Діагностика та підтримка

- **Завантажити діагностику:** **Налаштування → Пристрої та служби → Yasno Monitor → ⋮ → Завантажити діагностику** (`consecutive_failures`, `last_error`, `address_auto_heals`, `previous_group`, актуальний знімок).
- **Точний збіг номера будинку:** у режимі за адресою пошук будинку вимагає точного збігу (тому `"16"` ніколи не плутається з `"16А"`).
- **Повідомити про помилку або ідею:** [GitHub Issues](https://github.com/Kuresha-HA/Yasno_Monitor/issues).
