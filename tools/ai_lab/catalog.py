"""The build identity, form definitions, and handbook anchors for AI Lab."""

Q = 100_000
BUILD = {
    "version": "1.20.1.0.0fd1",
    "sha256": "b6eac19f0ebf966a2bf2025c0fd1baa187468e4078ad15bcfbb712a26f65e432",
}
POSITION_BUILD = {
    "version": "1.20.2.0.25c1",
    "sha256": "7c0be4eabf7dff4b9f0196850587325668f383180ae27a6d50623ce307683ecf",
}


def quantity(key, label, help="", *, min=0, max=10_000, integer=False):
    return {
        "id": key, "label": label, "help": help, "min": min, "max": max,
        "type": "integer" if integer else "number", "step": 1 if integer else 1 / Q,
    }


def yes_no(key, label, help=""):
    return {"id": key, "label": label, "help": help, "type": "boolean"}


def choice(key, label, options, help=""):
    return {"id": key, "label": label, "help": help, "type": "choice", "options": options}


FRONT_EXAMPLE = {
    "receiver_target": 14, "receiver_assigned": 6, "donor_target": 10,
    "donor_min": 8, "donor_assigned": 10, "eligible": True,
    "unmet_ratio": 0.5, "keep_ratio": 1,
    "supply": 2.5, "supply_factor": 1, "enemy_factor": 1.2, "enemy_candidate": 10,
    "before_floor": 5,
    "base_min": 4, "base_desired": 8, "base_max": 10,
    "sampled": 12, "matched": 12, "request_value": 50, "other_sum": 0,
}
PLAN_EXAMPLE = {
    "reached": True, "active": False, "execute": "default", "manual": "yes",
    "normal_allow": True, "score": -0.25, "effective_threshold": 0,
    "special_gate": False, "stop_gate": False,
    "first_priority": 10, "first_execute": "no", "second_priority": 20, "second_execute": "yes",
}
RECORD_OPTIONS = {"yes": "Да", "no": "Нет", "default": "Поле опущено", "ignore": "Запись вне выборки"}
FORCE_EXAMPLE = {
    "eligible": True, "org": 0.2, "position": 0.34, "org_limit": 0.2,
    "position_limit": 0.3, "was_active": True, "failures": 5, "delay": 5,
    "extra": 20, "base": 0.15, "strategy": 0, "cap": 24,
}
TRANSFER_EXAMPLE = {
    "assigned": 12, "target": 13, "adjustment": 0, "later": "second",
    "first_score": 80, "first_used": False, "first_has_source": True, "first_source_count": 10, "first_source_min": 8,
    "second_score": 100, "second_used": False, "second_has_source": True, "second_source_count": 9, "second_source_min": 8,
    "entrenchment_weight": 4, "first_before_entrenchment": 100, "first_entrenchment": 0.5,
    "second_before_entrenchment": 100, "second_entrenchment": 0, "first_distance": 3000, "second_distance": 1000,
    "armor_total": 10, "armor_matched": 6, "armor_value": 50, "armor_cached": 1,
}
WITHDRAWAL_EXAMPLE = {
    "combat_entry": True, "age_hours": 49, "min_combat_hours": 4, "fighting_strength": 0.1, "org_points": 1,
    "route": "move", "route_strength": 0.1, "death_threshold": 0.001,
    "cancel_entry": True, "attacker_score": 10, "defender_score": 16,
    "disadvantage_ratio": 1.5, "cancel_age": 48,
}
COHESION_EXAMPLE = {"span": 30, "units": 61, "min_span": 2000, "units_per_tile": 2}
POSITION_EXAMPLE = {
    "one_priority": 5, "one_need": 2, "one_here": 1, "one_incoming": 0,
    "two_priority": 4, "two_need": 2, "two_here": 0, "two_incoming": 1,
    "source_need": 2, "source_count": 2, "distance": 35, "weight": 10,
    "participants": 101, "positions": 50, "min_share": 0.7, "max_share": 1,
}
FALLBACK_EXAMPLE = {
    "country_size": 150, "min_country_size": 50, "span": 12, "pocket": 4, "balance": 0.7,
    "other_front_checks": True, "orders_ready": True,
    "total": 10, "weak": 6, "strong": 2, "losing_factor": 1,
    "org_ratio": 0.25, "equipment_ratio": 0.5, "org_strong": 0.75, "equipment_strong": 0.7,
    "org_weak": 0.25, "equipment_weak": 0.3,
}


CATALOG = {
    "schema_version": 1,
    "build": BUILD,
    "rules": {
        "PO-00": {"title": "Распределение по приоритету", "document": "positions.md"},
        "PO-01": {"title": "Сравнение провинций", "document": "positions.md"},
        "PO-02": {"title": "Можно ли снять дивизию", "document": "positions.md"},
        "PO-03": {"title": "Ограничение по расстоянию", "document": "positions.md"},
        "PO-04": {"title": "Метка провинции у дивизии", "document": "positions.md"},
        "TP-01": {"title": "Лимит перевода дивизий", "document": "template-selection.md"},
        "TP-02": {"title": "Проверка срока дефицита", "document": "template-selection.md"},
        "FR-02": {"title": "Снабжение и поправка к потолку", "document": "fronts.md"},
        "FR-03": {"title": "Высвобождение дивизий с фронта", "document": "fronts.md"},
        "FR-05": {"title": "Скриптовые запросы фронтов и театров", "document": "fronts.md"},
        "FR-07": {"title": "Очередь кандидатов на назначение", "document": "fronts.md"},
        "FR-08": {"title": "Расстояние и окопанность в оценке", "document": "fronts.md"},
        "FR-09": {"title": "Множитель для бронедивизий", "document": "fronts.md"},
        "OP-01": {"title": "Исполнение обычного плана", "document": "offensive.md"},
        "OP-04": {"title": "Сплочённость приказов на фронте", "document": "offensive.md"},
        "OP-06": {"title": "Принудительный выход дивизии из боя", "document": "offensive.md"},
        "OP-07": {"title": "Завершение выхода и маршрут", "document": "offensive.md"},
        "OP-08": {"title": "Отмена невыгодной атаки", "document": "offensive.md"},
        "OP-09": {"title": "Допуск тылового рубежа", "document": "offensive.md"},
        "OP-10": {"title": "Переход с фронта на тыловой рубеж", "document": "offensive.md"},
        "SC-02": {"title": "Поля front_control", "document": "modding.md"},
        "SC-03": {"title": "Конфликт настроек исполнения", "document": "modding.md"},
        "FC-01": {"title": "Состояние приказа AIFC", "document": "offensive.md"},
        "FC-02": {"title": "Лимит дивизий для AIFC", "document": "offensive.md"},
    },
    "scenarios": {
        "fronts": {
            "name": "Распределение",
            "title": "Два фронта претендуют на дивизии",
            "help": "Задайте состояние фронта-получателя и донора из ветки с обороной района. Отдельные шаги показывают, как снабжение и стратегия меняют потребность.",
            "example": {"a": FRONT_EXAMPLE, "b": {**FRONT_EXAMPLE, "keep_ratio": 0.5}},
            "groups": [
                {"title": "Фронт, который просит подкрепление", "fields": [
                    quantity("receiver_target", "Цель распределения", "Промежуточная цель из распределителя театра.", integer=True),
                    quantity("receiver_assigned", "Уже назначено", integer=True),
                ]},
                {"title": "Фронт, с которого можно снять дивизии", "fields": [
                    quantity("donor_target", "Цель распределения", integer=True),
                    quantity("donor_min", "Минимум фронта", integer=True),
                    quantity("donor_assigned", "Уже назначено", integer=True),
                    yes_no("eligible", "Все условия отбора этой пары выполнены", "Передавайте результат проверок приоритета и доступности из FR-03."),
                ]},
                {"title": "Настройки распределителя", "fields": [
                    quantity("unmet_ratio", "Доля непокрытой потребности", "Доля, которую можно запросить у других фронтов.", max=1),
                    quantity("keep_ratio", "Доля минимума, которую сохранить", max=1),
                ]},
                {"title": "Поправка снабжения к потолку фронта", "advanced": True, "fields": [
                    quantity("supply", "Оценка доступного снабжения"),
                    quantity("supply_factor", "Дивизий на единицу снабжения", max=100),
                    quantity("before_floor", "Потолок перед поправкой на противника", integer=True),
                    quantity("enemy_candidate", "Промежуточный счётчик противника", "Это поле функции, его соответствие числу дивизий на карте ещё проверяется.", integer=True),
                    quantity("enemy_factor", "Коэффициент поправки", max=100),
                ]},
                {"title": "Поправка front_unit_request", "advanced": True, "fields": [
                    quantity("base_min", "Минимум до поправки", integer=True),
                    quantity("base_desired", "Желаемое до поправки", integer=True),
                    quantity("base_max", "Максимум до поправки", integer=True),
                    quantity("sampled", "Позиций в выборке движка", integer=True),
                    quantity("matched", "Из них совпало с целью стратегии", integer=True),
                    quantity("request_value", "Значение стратегии", "Одно значение front_unit_request для каждой совпавшей позиции.",
                             integer=True, min=-2000, max=2000),
                    quantity("other_sum", "Остальная сумма поправок", "Общая добавка от других записей и контекста до усреднения.",
                             integer=True, min=-100_000, max=100_000),
                ]},
            ],
        },
        "position": {
            "name": "Позиция дивизии",
            "title": "Куда отправить дивизию с соседнего участка",
            "build": POSITION_BUILD,
            "help": "Две допустимые провинции в порядке обхода. В B к пустой позиции перестало идти подкрепление. Проверяем одну дивизию из третьей провинции до сравнения с другими кандидатами.",
            "example": {"a": POSITION_EXAMPLE, "b": {**POSITION_EXAMPLE, "two_incoming": 0}},
            "groups": [
                *[{"title": title, "fields": [
                    quantity(f"{prefix}_priority", "Итоговый приоритет", "После поправок и удвоения для минимума 1."),
                    quantity(f"{prefix}_need", "Требуется дивизий", min=1, integer=True),
                    quantity(f"{prefix}_here", "Уже на месте", integer=True),
                    quantity(f"{prefix}_incoming", "В пути сюда", integer=True),
                ]} for prefix, title in (("one", "Провинция 1"), ("two", "Провинция 2"))],
                {"title": "Дивизия из другой провинции", "fields": [
                    quantity("source_need", "Требуется у источника", min=1, integer=True),
                    quantity("source_count", "На месте и в пути до снятия", min=1, integer=True),
                    quantity("distance", "Расстояние до выбранной цели", "Внутренние единицы карты, по прямой."),
                    quantity("weight", "Вес сплочённости", "Свободная 1, стандартная 40, в варианте D стандартная 10.", min=0.00001, max=1000),
                ]},
                {"title": "Отдельная проверка плотности всей линии", "advanced": True, "fields": [
                    quantity("participants", "Учитываемые участники", "Сравните 100 и 101 при 50 позициях.", integer=True),
                    quantity("positions", "Позиции после фильтрации", min=1, integer=True),
                    quantity("min_share", "PLAN_PROVINCE_PRIO_DISTRIBUTION_MIN", "В базе 0,7. В тесте K — 1.", max=1),
                    quantity("max_share", "PLAN_PROVINCE_PRIO_DISTRIBUTION_MAX", "В базе 1. В тесте L — 0,7.", max=1),
                ]},
            ],
        },
        "stickiness": {
            "name": "Метка позиции",
            "title": "Когда действует PLAN_STICKINESS_FACTOR",
            "build": POSITION_BUILD,
            "help": "Отдельный этап оценки после дистанции и местности. Метка может прийти от команды движения или отмены. Обычное расположение дивизии не сообщает значение метки.",
            "example": {
                "a": {"score": 80, "target": 101, "marker": 0, "factor": 100},
                "b": {"score": 80, "target": 101, "marker": 101, "factor": 100},
            },
            "groups": [
                {"title": "Оценка одной позиции", "fields": [
                    quantity("score", "Балл перед проверкой метки", max=100000),
                    quantity("target", "ID провинции-кандидата", integer=True, min=1, max=65535),
                    quantity("marker", "Метка в поле дивизии +0x2b4",
                             "Ноль означает отсутствие метки. Оставьте поле пустым, если значение неизвестно.",
                             integer=True, max=65535),
                    quantity("factor", "PLAN_STICKINESS_FACTOR", "Стандартное значение 100.", min=0.00001, max=1000),
                ]},
            ],
        },
        "template": {
            "name": "Смена шаблонов",
            "title": "Сколько действующих дивизий ИИ может перевести за один проход",
            "build": POSITION_BUILD,
            "help": "Пример A использует прежние настройки мода. В B доля равна нулю и включён дополнительный фильтр. Лимит прохода остаётся равным единице, но вторая проверка отклоняет кандидата. Очередь обучения работает отдельно.",
            "example": {
                "a": {"size": 550, "share": 0.03, "shortfall": 0, "days": 50, "quadruple": False},
                "b": {"size": 550, "share": 0, "shortfall": 0, "days": -1, "quadruple": False},
            },
            "groups": [
                {"title": "Лимит прохода", "fields": [
                    quantity("size", "Число дивизий, используемое в расчёте", integer=True, min=1, max=100000),
                    quantity("share", "UPGRADE_PERCENTAGE_OF_FORCES", "Ноль оставляет минимум одного кандидата.", max=1),
                ]},
                {"title": "Фильтр конкретной пары шаблонов", "fields": [
                    quantity("shortfall", "Расчётный максимум дней дефицита", integer=True, max=1000000),
                    quantity("days", "UPGRADES_DEFICIT_LIMIT_DAYS", "В 1.20.2 отрицательный предел отклоняет даже пару без дефицита. Для проверки одного только нуля задайте 50.", integer=True, min=-1),
                    yes_no("quadruple", "Применяется ветка с четырёхкратным пределом",
                           "Внутренняя проверка движка. Если условие неизвестно, оставьте значение пустым."),
                ]},
            ],
        },
        "cohesion": {
            "name": "Сплочённость",
            "title": "Какой режим сплочённости получит фронт",
            "help": "Сравните две настройки на одном участке. Введите размер участка и число дивизий из выборки движка для проверенной ветки OP-04.",
            "example": {"a": COHESION_EXAMPLE, "b": {**COHESION_EXAMPLE, "min_span": 20}},
            "groups": [
                {"title": "Входы проверки", "fields": [
                    quantity("span", "Размер участка", integer=True),
                    quantity("units", "Дивизий в выборке", "Число назначенных всей стране не подходит для этой проверки.", integer=True),
                    quantity("min_span", "Минимальный размер участка", "MIN_FRONT_SIZE_TO_CONSIDER_STANDARD_COHESION", integer=True),
                    quantity("units_per_tile", "Дивизий на провинцию", "MIN_AI_UNITS_PER_TILE_FOR_STANDARD_COHESION", max=100),
                ]},
            ],
        },
        "transfer": {
            "name": "Выбор дивизии",
            "title": "Две дивизии для одного фронта",
            "help": "Сравните две записи для одного фронта. Введите итоговые оценки и состояние источников на момент прохода. Более ранние проверки сбора кандидатов описаны в FR-07.",
            "example": {"a": TRANSFER_EXAMPLE, "b": {**TRANSFER_EXAMPLE, "second_source_count": 8}},
            "groups": [
                {"title": "Потребность фронта назначения", "fields": [
                    quantity("assigned", "Уже назначено на момент проверки", integer=True),
                    quantity("target", "Цель распределения", integer=True),
                    quantity("adjustment", "Добавка к цели в проходе", "Целая поправка FR-07 из записи назначения.", min=-10_000, integer=True),
                ]},
                {"title": "Дивизия 1", "fields": [
                    quantity("first_score", "Итоговая оценка для фронта", "Служебное значение −1 этой ветки исключает запись.", min=-1_000_000, max=1_000_000),
                    yes_no("first_used", "Уже назначена в этом проходе"),
                    yes_no("first_has_source", "Есть фронт-источник"),
                    quantity("first_source_count", "Текущий счётчик источника", "Для кандидата с фронтом-источником.", integer=True),
                    quantity("first_source_min", "Порог снятия у источника", "Цель источника, рассчитанная распределителем в FR-07.", min=-10_000, integer=True),
                ]},
                {"title": "Дивизия 2", "fields": [
                    quantity("second_score", "Итоговая оценка для фронта", "Служебное значение −1 этой ветки исключает запись.", min=-1_000_000, max=1_000_000),
                    yes_no("second_used", "Уже назначена в этом проходе"),
                    yes_no("second_has_source", "Есть фронт-источник"),
                    quantity("second_source_count", "Текущий счётчик источника", "Для кандидата с фронтом-источником.", integer=True),
                    quantity("second_source_min", "Порог снятия у источника", "Цель источника, рассчитанная распределителем в FR-07.", min=-10_000, integer=True),
                ]},
                {"title": "При равных оценках", "advanced": True, "fields": [
                    choice("later", "Кого внесли позже", {"first": "Дивизию 1", "second": "Дивизию 2"}),
                ]},
                {"title": "Расстояние и окопанность", "advanced": True, "fields": [
                    quantity("first_distance", "Расчётная дистанция 1", "Внутренняя взвешенная величина перед ограничением, из FR-08.", max=100_000),
                    quantity("second_distance", "Расчётная дистанция 2", "Внутренняя взвешенная величина перед ограничением, из FR-08.", max=100_000),
                    quantity("entrenchment_weight", "ENTRENCHMENT_WEIGHT", "В базе 2, в East-Showdown 4.", max=100),
                    quantity("first_before_entrenchment", "Оценка 1 до поправки", max=1_000_000),
                    quantity("first_entrenchment", "Показатель окопанности 1", "Эффективный вход ветки FR-08, доля до применения веса.", min=-10, max=10),
                    quantity("second_before_entrenchment", "Оценка 2 до поправки", max=1_000_000),
                    quantity("second_entrenchment", "Показатель окопанности 2", "Эффективный вход ветки FR-08, доля до применения веса.", min=-10, max=10),
                ]},
                {"title": "Множитель front_armor_score", "advanced": True, "fields": [
                    quantity("armor_total", "Позиций в выборке фронта", integer=True),
                    quantity("armor_matched", "Из них относится к цели стратегии", "Остальные позиции в этом примере нейтральны.", integer=True),
                    quantity("armor_value", "Сумма активных значений для цели", min=-2000, max=2000, integer=True),
                    quantity("armor_cached", "Текущий множитель в кэше", max=100),
                ]},
            ],
        },
        "offensive": {
            "name": "Обычный план",
            "title": "Запустится ли обычный план",
            "help": "Модель начинает с конечной проверки исполнения приказа. Вводите уже рассчитанные оценки и применившиеся поля стратегии.",
            "example": {"a": PLAN_EXAMPLE, "b": {**PLAN_EXAMPLE, "execute": "yes"}},
            "groups": [
                {"title": "Состояние приказа", "fields": [
                    yes_no("reached", "Выполняется конечная проверка OP-01"),
                    yes_no("active", "План уже исполняется"),
                ]},
                {"title": "Применившаяся стратегия front_control", "fields": [
                    choice("execute", "Исполнение плана", {"default": "По решению ИИ", "yes": "Да", "no": "Нет", "ordered": "Из двух записей"}),
                    choice("manual", "Совпавший запрет локальной атаки", {"yes": "Запрета нет", "no": "Есть запрет"},
                           "Учитывается наличие совпавшей записи с manual_attack = no."),
                ]},
                {"title": "Результаты предыдущих проверок", "fields": [
                    yes_no("normal_allow", "Условия обычного запуска пройдены"),
                    quantity("score", "Оценка плана", min=-1000, max=1000),
                    quantity("effective_threshold", "Итоговый порог", "После поправок к базовому PLAN_VALUE_TO_EXECUTE.", min=-1000, max=1000),
                    yes_no("special_gate", "Условие rush_weak выполнено", "Результат отдельной проверки режима rush_weak и показателя ниже 1 из OP-01."),
                    yes_no("stop_gate", "Проверка требует остановки", "Применяется к уже запущенному плану."),
                ]},
                {"title": "Две стратегии в порядке обхода", "advanced": True, "fields": [
                    quantity("first_priority", "Приоритет первой", min=-(2 ** 31), max=2 ** 31 - 1, integer=True),
                    choice("first_execute", "Исполнение в первой", RECORD_OPTIONS, "Записи должны пройти проверку целей и типа приказа."),
                    quantity("second_priority", "Приоритет второй", min=-(2 ** 31), max=2 ** 31 - 1, integer=True),
                    choice("second_execute", "Исполнение во второй", RECORD_OPTIONS, "Порядок указан таким, каким его видит движок."),
                ]},
            ],
        },
        "withdrawal": {
            "name": "Выход из боя",
            "title": "Принудительный выход и отмена атаки",
            "help": "Сверху показана проверка готовности отдельной дивизии. Ниже отдельно проверяется, может ли локальный ИИ отменить атаку по оценке сторон.",
            "example": {"a": WITHDRAWAL_EXAMPLE, "b": {**WITHDRAWAL_EXAMPLE, "org_points": 0.99}},
            "groups": [
                {"title": "Состояние сухопутного боя", "fields": [
                    yes_no("combat_entry", "Дивизия в проверяемой ветке обновления боя"),
                    quantity("age_hours", "Бой длится, часов", integer=True, max=100_000),
                    quantity("min_combat_hours", "COMBAT_MINIMUM_TIME, часов", "В базовой игре 4.", integer=True),
                    quantity("org_points", "Текущая организация, пункты", "Абсолютное значение, например 0,99.", max=1000),
                    quantity("fighting_strength", "Боевая сила, доля", "Нормированный показатель проверки готовности, порог 0,10.", max=1),
                ]},
                {"title": "Результат поиска маршрута", "fields": [
                    choice("route", "Маршрут выхода", {"move": "Подтверждён путь в другую провинцию", "stay": "Остаётся в невраждебной провинции", "fail": "Нет подходящей цели или пути"},
                           "Результат поиска маршрута после выхода из боя."),
                    quantity("route_strength", "Сила для проверки сохранения дивизии", "Отдельный показатель из обработчика выхода.", max=1),
                    quantity("death_threshold", "FIGHTING_STRENGTH_DEATH_THRESHOLD", "В базе 0,001. Применяется к обычной сухопутной дивизии.", max=1),
                ]},
                {"title": "Локальная отмена атаки ИИ", "advanced": True, "fields": [
                    yes_no("cancel_entry", "Пройдены предыдущие проверки этой ветки"),
                    quantity("attacker_score", "Внутренняя оценка атакующих", max=1_000_000),
                    quantity("defender_score", "Внутренняя оценка обороняющихся", max=1_000_000),
                    quantity("disadvantage_ratio", "Множитель перевеса обороны", "Базовые значения 1,5 для обычного боя и 3,5 для вторжения.", max=100),
                    quantity("cancel_age", "Порог длительности для отмены, часов", "В базе 48 для обычного боя и 720 для вторжения.", integer=True),
                ]},
            ],
        },
        "fallback": {
            "name": "Тыловой рубеж",
            "title": "Переназначение на линию отхода",
            "help": "Здесь проверяется переход с действующего фронтового приказа на уже созданный тыловой рубеж.",
            "example": {"a": FALLBACK_EXAMPLE, "b": {**FALLBACK_EXAMPLE, "losing_factor": 0}},
            "groups": [
                {"title": "Допуск тылового рубежа", "fields": [
                    quantity("country_size", "Счётчик размера страны", "Поле +0x434 страны, которое проверяет OP-09.", integer=True, max=1_000_000),
                    quantity("min_country_size", "PLAN_MIN_SIZE_FOR_FALLBACK", "В базе 50, в East-Showdown 5000.", integer=True, max=1_000_000),
                    quantity("span", "Сумма размеров участков", "Сумма счётчиков +0x3c из проверяемого списка.", integer=True, max=1_000_000),
                    quantity("pocket", "MICRO_POCKET_SIZE", "В базе 4, в East-Showdown 1.", integer=True),
                    quantity("balance", "Показатель фронта из 0x1410edb30", "Сравнивается с 0,75 в OP-09.", max=100_000),
                    yes_no("other_front_checks", "Остальные проверки допустили рубеж", "Учитываются проверяемые связи и, в соответствующей ветке, доля пустых позиций."),
                ]},
                {"title": "Состав группы и приказ", "fields": [
                    yes_no("orders_ready", "Есть рубеж и действующий приказ фронта"),
                    quantity("total", "Всего дивизий в группе", min=1, integer=True),
                    quantity("strong", "Из них сильные", integer=True),
                    quantity("weak", "Из них слабые", integer=True),
                    quantity("losing_factor", "FALLBACK_LOSING_FACTOR", "В базе 1, в East-Showdown 0.", max=100),
                ]},
                {"title": "Классификация одной дивизии", "advanced": True, "fields": [
                    quantity("org_ratio", "Доля организации", max=1),
                    quantity("equipment_ratio", "Доля оснащения", max=1),
                    quantity("org_strong", "ORG_UNIT_STRONG", max=1),
                    quantity("equipment_strong", "STR_UNIT_STRONG", max=1),
                    quantity("org_weak", "ORG_UNIT_WEAK", max=1),
                    quantity("equipment_weak", "STR_UNIT_WEAK", max=1),
                ]},
            ],
        },
        "concentration": {
            "name": "Концентрация сил",
            "title": "Приказ концентрированного наступления",
            "help": "Одна проверка AIFC с известными входами. Доли вводятся от 0 до 1. Модель показывает изменение флага и отдельный расчёт числа дивизий.",
            "example": {"a": FORCE_EXAMPLE, "b": {**FORCE_EXAMPLE, "org": 0.20001, "strategy": 20}},
            "groups": [
                {"title": "Текущее состояние AIFC", "fields": [
                    yes_no("eligible", "Есть группа, первый приказ и дивизии"),
                    quantity("org", "Средняя доля организации", "На входе проверки AIFC, в шагах 0,00001.", max=1),
                    quantity("position", "Доля дивизий в позиции", "На входе проверки AIFC, в шагах 0,00001.", max=1),
                    yes_no("was_active", "Приказ уже был активен"),
                    quantity("failures", "Предыдущие неудачные проверки", integer=True, max=1_000_000),
                ]},
                {"title": "Пороги активации и остановки", "fields": [
                    quantity("org_limit", "Порог организации", max=1),
                    quantity("position_limit", "Порог положения", max=1),
                    quantity("delay", "Порог счётчика неудач", integer=True, max=1_000_000),
                ]},
                {"title": "Выделение дивизий", "advanced": True, "fields": [
                    quantity("extra", "Дивизии сверх минимума", integer=True),
                    quantity("base", "Базовая доля для AIFC", max=1),
                    quantity("strategy", "Эффективная поправка, п. п.", "Значение force_concentration_factor, возвращённое движком для типа 99.", integer=True, min=-1000, max=1000),
                    quantity("cap", "Положительный потолок дивизий", "CORPS_COMMANDER_DIVISIONS_CAP, только положительные значения.", integer=True, min=1),
                ]},
            ],
        },
    },
}
