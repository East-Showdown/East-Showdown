"""Small transcriptions of verified HOI4 decision branches, versioned by scenario."""

from decimal import Decimal
import math

from catalog import BUILD, CATALOG, Q


class ScenarioError(ValueError):
    """The supplied scenario does not use the lab's supported input format."""


def fixed(value):
    return int(Decimal(str(value)) * Q)


def decimal_text(value):
    return f"{value / Q:.5f}".rstrip("0").rstrip(".").replace(".", ",")


def step(rule, status, outcome, detail):
    return {"rule": rule, "status": status, "outcome": outcome, "detail": detail}


def report(primary, steps, *, metrics=()):
    return {
        "status": primary["status"], "title": primary["outcome"],
        "detail": primary["detail"], "steps": steps, "metrics": list(metrics),
    }


def supply_floor(x):
    rule = "FR-02"
    fields = ("supply", "supply_factor", "enemy_candidate", "enemy_factor", "before_floor")
    if any(x[key] is None for key in fields):
        return step(rule, "unknown", "Поправка к потолку неизвестна",
                    "Заполните расчёт снабжения и входы поправки на противника, чтобы проверить эту ветку.")
    supply_q = fixed(x["supply"]) * fixed(x["supply_factor"]) // Q
    supply = (supply_q + Q // 2) // Q
    cap_if_guarded = max(5, supply)
    enemy_floor = (x["enemy_candidate"] * fixed(x["enemy_factor"]) + Q - 1) // Q
    raise_to = min(enemy_floor, 2 * supply)
    cap = max(x["before_floor"], raise_to)
    return step(rule, "engine", f"Потолок после поправки: {cap}",
                f"Оценка снабжения даёт {supply} див. Ранний порог при условии ветки: max(5, {supply}) = {cap_if_guarded}.\n"
                f"Поправка: min({enemy_floor}, 2 × {supply}) = {raise_to}. Прежний потолок {x['before_floor']}, после поправки {cap}. "
                "Это промежуточный потолок. Потребность выше берётся из отдельного этапа движка.")


def donor_reduction(x):
    rule = "FR-03"
    fields = ("receiver_target", "receiver_assigned", "unmet_ratio", "donor_target",
              "donor_min", "donor_assigned", "keep_ratio")
    if x["eligible"] is False:
        return step(rule, "engine", "Снятие у этого донора пропущено", "Условия отбора пары не выполнены.")
    if any(x[key] is None for key in fields):
        return step(rule, "unknown", "Лимит перераспределения неизвестен",
                    "Нужны цели, текущее назначение, минимум донора и оба коэффициента.")
    missing = max(0, x["receiver_target"] - x["receiver_assigned"])
    request = missing * fixed(x["unmet_ratio"]) // Q
    protected = min(x["donor_target"], x["donor_min"]) * fixed(x["keep_ratio"]) // Q
    excess = max(0, x["donor_assigned"] - protected)
    amount = min(request, excess)
    detail = (f"Дефицит: {missing}. Лимит запроса: {request}. "
              f"Донор сохраняет {protected}, остаётся до {excess} див. для снятия.")
    if not amount:
        return step(rule, "engine", "Лимит снятия: 0 див.", detail)
    if x["eligible"] is None:
        return step(rule, "unknown", "Неизвестно, допускает ли ветка снятие",
                    f"{detail} При выполненных условиях отбора расчёт даёт {amount} див.")
    return step(rule, "engine", f"Снять с донора в расчёте: {amount} див.",
                f"{detail} Следующим этапам остаётся выбрать и назначить конкретные дивизии.")


def request_multiplier(x):
    rule = "FR-05"
    counts = ("base_min", "base_desired", "base_max")
    if any(x[key] is None for key in (*counts, "sampled")):
        return step(rule, "unknown", "Поправка стратегии неизвестна",
                    "Нужны промежуточные минимум, желаемое, максимум и размер выборки движка.")
    samples = x["sampled"]
    if samples == 0:
        mean = 0
        description = "Выборка пуста. Поправка к множителю равна нулю."
    else:
        if any(x[key] is None for key in ("matched", "request_value", "other_sum")):
            return step(rule, "unknown", "Поправка стратегии неизвестна",
                        "Укажите число совпадений, значение стратегии и сумму остальных вкладов.")
        if x["matched"] > samples:
            return step(rule, "unknown", "Число совпадений превышает выборку",
                        "Для одной стратегии совпавших позиций не может быть больше проверенных.")
        total = x["matched"] * x["request_value"] + x["other_sum"]
        mean = abs(total) // samples
        if total < 0:
            mean = -mean
        description = f"Сумма {total} по {samples} позициям даёт {mean} после усечения к нулю."
    factor = max(0, 100 + mean)
    minimum, desired, maximum = ((x[key] * factor + 50) // 100 for key in counts)
    return step(rule, "engine", f"Мин. {minimum} · жел. {desired} · макс. {maximum}",
                f"{description} Множитель: {factor}/100. Полученные числа идут на следующие этапы расчёта потребности.")


def fronts(x):
    metrics = []
    for key, label in (("receiver", "Получатель"), ("donor", "Донор")):
        current = x[f"{key}_assigned"]
        target = x[f"{key}_target"]
        if current is not None and target is not None:
            metrics.append({"label": f"{label} · назначено из цели {target}", "value": current, "scale": target})
    donor = donor_reduction(x)
    return report(donor, [supply_floor(x), request_multiplier(x), donor], metrics=metrics)


def transfer_score_components(x):
    rule = "FR-08"
    weight = x["entrenchment_weight"]
    scores = []
    lines = []
    for key, ordinal in (("first", 1), ("second", 2)):
        distance = x[f"{key}_distance"]
        if distance is not None:
            clipped = min(10_000 * Q, max(Q, fixed(distance)))
            factor = 150_000 - clipped // 10_000
            lines.append(f"Дистанция {ordinal}: из {decimal_text(clipped)} получается множитель {decimal_text(factor)}.")
        before, signal = x[f"{key}_before_entrenchment"], x[f"{key}_entrenchment"]
        if before is None or signal is None or weight is None:
            lines.append(f"Дивизия {ordinal}. Нужны оценка до поправки, показатель окопанности и его вес.")
            continue
        penalty = max(0, fixed(signal)) * fixed(weight) // Q // 10
        multiplier = max(Q // 5, Q - penalty)
        after = fixed(before) * multiplier // Q
        shown = decimal_text(after)
        scores.append(shown)
        lines.append(f"Дивизия {ordinal}. {decimal_text(fixed(before))} × {decimal_text(multiplier)} = {shown}. "
                     f"Снижение множителя на {decimal_text(penalty)}, нижняя граница 0,2.")
    lines.append("Поправка к окопанности действует при переходе с известного фронта. Для сравнения в очереди используются введённые итоговые оценки.")
    if len(scores) != 2:
        return step(rule, "unknown", "Поправка известна не для всех кандидатов", "\n".join(lines))
    return step(rule, "engine", f"После окопанности: {scores[0]} и {scores[1]}", "\n".join(lines))


def source_release(x, key, ordinal):
    linked = x[f"{key}_has_source"]
    count, minimum = x[f"{key}_source_count"], x[f"{key}_source_min"]
    label = f"Дивизия {ordinal}"
    if x[f"{key}_score"] == -1:
        return False, f"{label}: оценщик вернул служебный балл −1. Запись исключается из очереди."
    if linked is False:
        return True, f"{label} свободна от фронта-источника."
    if linked is None:
        return None, f"{label}: наличие источника неизвестно."
    if minimum is not None and minimum <= 0:
        return True, f"{label}: положительный минимум источника не задан."
    if count is None or minimum is None:
        return None, f"{label}: нужны счётчик и защищённый минимум источника."
    if count > minimum:
        return True, f"{label}: {count} > {minimum}, источник допускает снятие."
    return False, f"{label}: {count} ≤ {minimum}, источник удерживает дивизию."


def transfer_candidate(x, key, ordinal):
    used = x[f"{key}_used"]
    if used:
        return False, f"Дивизия {ordinal} уже использована в этом проходе."
    eligible, explanation = source_release(x, key, ordinal)
    if eligible and used is None:
        return None, f"{explanation} Неизвестно, успели ли назначить её раньше в этом проходе."
    return eligible, explanation


def transfer_choice(x):
    rule = "FR-07"
    if any(x[field] is None for field in ("assigned", "target", "adjustment")):
        return step(rule, "unknown", "Неизвестно, есть ли свободное место",
                    "Нужны текущее число назначений, цель и поправка к цели в проходе.")
    capacity = x["target"] + x["adjustment"]
    capacity_note = f"Назначено {x['assigned']} при пределе {capacity}."
    if x["assigned"] >= capacity:
        return step(rule, "engine", "Фронт не принимает следующую дивизию", capacity_note)

    sources = {"first": transfer_candidate(x, "first", 1), "second": transfer_candidate(x, "second", 2)}
    details = "\n".join((capacity_note, *(result[1] for result in sources.values())))
    contenders = [key for key, result in sources.items() if result[0] is not False]
    if not contenders:
        return step(rule, "engine", "Обе записи пропущены", details)

    if len(contenders) == 1:
        first = contenders[0]
        if x[f"{first}_score"] is None:
            return step(rule, "unknown", "Нужен балл оставшегося кандидата",
                        f"{details}\nБез него неизвестно, будет ли запись отброшена до сортировки.")
        selection_note = "Из пары осталась одна запись с возможным допуском."
    else:
        score_one, score_two = x["first_score"], x["second_score"]
        if score_one is None or score_two is None:
            return step(rule, "unknown", "Неизвестно, какую запись проверят первой",
                        f"{details}\nОстались две записи с возможным допуском. Нужны обе итоговые оценки.")
        if score_one == score_two:
            if x["later"] is None:
                return step(rule, "unknown", "Равные итоговые оценки",
                            f"{details}\nОбратный обход начинает с записи, добавленной позже. Укажите порядок добавления.")
            first = x["later"]
            selection_note = "Оценки равны. Обратный обход начинает с записи, добавленной позже."
        else:
            first = "first" if score_one > score_two else "second"
            selection_note = f"Итоговые оценки {decimal_text(fixed(score_one))} и {decimal_text(fixed(score_two))}. Сначала проверяется большая."

    ordinal = 1 if first == "first" else 2
    if sources[first][0] is None:
        return step(rule, "unknown", f"Нужен результат допуска дивизии {ordinal}",
                    f"{details}\n{selection_note} Без результата этой проверки выбор неизвестен.")
    return step(rule, "engine", f"Из пары проходит дивизия {ordinal}", f"{details}\n{selection_note}")


def armor_multiplier(x):
    rule = "FR-09"
    total, matched, value, previous = (x[key] for key in ("armor_total", "armor_matched", "armor_value", "armor_cached"))
    if total is None or (total and (matched is None or value is None)):
        return step(rule, "unknown", "Множитель для бронедивизий неизвестен",
                    "Укажите размер выборки, число совпадений и сумму активных значений.")
    if not total:
        computed = Q
    elif matched > total:
        return step(rule, "unknown", "В выборке не может быть столько совпадений",
                    "Число совпавших позиций должно быть не больше общего числа позиций.")
    else:
        factor = max(0, Q + value * (Q // 100))
        computed = (factor * matched + Q * (total - matched)) // total
    description = f"Пересчитанный множитель {decimal_text(computed)}."
    if previous is None:
        return step(rule, "unknown", "Нужен прежний множитель",
                    f"{description} Движок сравнивает его с текущим кэшем.")
    old = fixed(previous)
    change = abs(computed - old)
    updated = change >= Q // 10
    effective = computed if updated else old
    reason = "Кэш обновляется" if updated else "Остаётся прежнее значение"
    return step(rule, "engine", f"Множитель в кэше: {decimal_text(effective)}",
                f"{description} Изменение {decimal_text(change)} {'≥' if updated else '<'} 0,1. {reason}. "
                "Множитель участвует в расчёте для подходящей роли шаблона.")


def transfer(x):
    selected = transfer_choice(x)
    return report(selected, [transfer_score_components(x), armor_multiplier(x), selected])


def select_execute(x):
    if x["execute"] != "ordered":
        return x["execute"], None
    chosen = "default"
    priority = -(2 ** 31)
    trace = []
    for prefix, ordinal in (("first", 1), ("second", 2)):
        value, candidate = x[f"{prefix}_execute"], x[f"{prefix}_priority"]
        if value == "ignore":
            trace.append(f"Запись {ordinal} не входит в выборку.")
        elif candidate is not None and candidate < priority:
            trace.append(f"Запись {ordinal} пропущена: {candidate} < {priority}.")
        elif value is None or candidate is None:
            return None, step("SC-03", "unknown", "Не удалось выбрать поле стратегии",
                              f"Запись {ordinal} может повлиять на порядок. Укажите её приоритет и значение или исключите её.")
        else:
            priority = candidate
            if value != "default":
                chosen = value
                trace.append(f"Запись {ordinal} принята, приоритет {candidate}, поле {chosen}.")
            else:
                trace.append(f"Запись {ordinal} принята, приоритет {candidate}, поле опущено. Предыдущее значение сохраняется.")
    title = "Исполнение оставлено ИИ" if chosen == "default" else f"Итоговое поле исполнения: {chosen}"
    return chosen, step("SC-03", "engine", title, "\n".join(trace))


def local_attacks(x):
    rule = "SC-02"
    if x["manual"] is None:
        return step(rule, "unknown", "Решение локального фильтра неизвестно",
                    "Проверьте, есть ли совпавшая запись с manual_attack = no.")
    if x["manual"] == "no":
        return step(rule, "engine", "Совпавший запрет · локальный проход пропущен",
                    "Группа исключена из отдельного выбора локальных атак в этой ветке.")
    return step(rule, "engine", "Локальный фильтр пропускает группу",
                "Совпавшего запрета нет. Условия выбора цели и приказа проверяются дальше.")


def execution_gate(x, override):
    rule = "OP-01"
    start = "Поставить запуск в очередь"
    stop = "Поставить остановку в очередь"
    keep = "Команда не поставлена в очередь"
    unknown = "Решение в этом узле неизвестно"
    if x["reached"] is None:
        return step(rule, "unknown", unknown, "Укажите, дошёл ли приказ до этого узла.")
    if not x["reached"]:
        return step(rule, "engine", "Узел пропущен", "Этот узел не отдаёт команду. Состояние плана зависит от других веток.")
    if x["active"] is None:
        return step(rule, "unknown", unknown, "Для активного и остановленного плана работают разные условия.")
    if x["active"]:
        if override == "no":
            return step(rule, "engine", stop, "Для активного плана применилось явное execute_order = no.")
        if override == "yes":
            return step(rule, "engine", keep, "Явное yes блокирует команду остановки.")
        if override == "default" and x["stop_gate"] is True:
            return step(rule, "engine", stop, "Условия обычной остановки выполнены.")
        if override == "default" and x["stop_gate"] is False:
            return step(rule, "engine", keep, "Условия обычной остановки не выполнены.")
        return step(rule, "unknown", unknown, "Нужны условия остановки и применившееся поле execute_order.")
    if override == "yes":
        return step(rule, "engine", start, "Для остановленного плана применилось явное execute_order = yes.")
    if override == "no":
        return step(rule, "engine", keep, "Для остановленного плана применилось execute_order = no.")
    if override is None:
        return step(rule, "unknown", unknown, "Неизвестно, переопределяет ли стратегия решение для плана.")
    score_pass = None
    if x["score"] is not None and x["effective_threshold"] is not None:
        score, threshold = fixed(x["score"]), fixed(x["effective_threshold"])
        score_pass = score >= threshold
        comparison = f"Оценка {decimal_text(score)} {'≥' if score_pass else '<'} порога {decimal_text(threshold)}."
    else:
        comparison = "Оценка или итоговый порог неизвестны."
    special = x["special_gate"]
    if x["normal_allow"] is False:
        return step(rule, "engine", keep, f"{comparison} Общие условия запуска не выполнены.")
    if score_pass is False and special is False:
        return step(rule, "engine", keep, f"{comparison} Условие исключения для rush_weak тоже не выполнено.")
    if x["normal_allow"] is True and (score_pass is True or special is True):
        reason = "прошла оценка" if score_pass is True else "прошла проверка особого режима"
        return step(rule, "engine", start, f"{comparison} Общие условия выполнены и {reason}.")
    return step(rule, "unknown", unknown, f"{comparison} Для этой ветки не хватает результатов предыдущих проверок.")


def ordinary_plan(x):
    override, selection = select_execute(x)
    primary = execution_gate(x, override)
    fields = local_attacks(x)
    steps = [selection, primary, fields] if selection else [primary, fields]
    return report(primary, steps)


def forced_exit(x):
    rule = "OP-06"
    if x["combat_entry"] is False:
        return False, step(rule, "engine", "Проверка выхода пропущена",
                           "Дивизия вне этой ветки обновления сухопутного боя.")
    if any(x[key] is None for key in ("combat_entry", "age_hours", "min_combat_hours")):
        return None, step(rule, "unknown", "Неизвестно, дошёл ли бой до проверки выхода",
                          "Нужны применимость ветки, возраст боя и COMBAT_MINIMUM_TIME.")
    age, minimum = x["age_hours"], x["min_combat_hours"]
    if age < minimum:
        return False, step(rule, "engine", "Минимальная длительность боя ещё не достигнута",
                           f"{age} ч < {minimum} ч. Эта проверка принудительного выхода пока не выводит дивизию.")

    strength, org = x["fighting_strength"], x["org_points"]
    failed = []
    if strength is not None and fixed(strength) < Q // 10:
        failed.append(f"боевая сила {decimal_text(fixed(strength))} < 0,10")
    if org is not None and fixed(org) < Q:
        failed.append(f"организация {decimal_text(fixed(org))} < 1 пункта")
    if failed:
        return True, step(rule, "engine", "Дивизия выводится из боя",
                          f"{age} ч ≥ {minimum} ч. Не пройдена проверка готовности: {', '.join(failed)}.")
    if strength is None or org is None:
        return None, step(rule, "unknown", "Не хватает показателей готовности",
                          f"{age} ч ≥ {minimum} ч. Для вывода нужны боевая сила и текущая организация в пунктах.")
    return False, step(rule, "engine", "Дивизия проходит проверку готовности",
                       f"{age} ч ≥ {minimum} ч. Боевая сила ≥ 0,10 и организация ≥ 1 пункта. "
                       "Принудительного выхода по этой причине нет.")


def exit_route(x):
    rule = "OP-07"
    route, strength, minimum = x["route"], x["route_strength"], x["death_threshold"]
    if strength is not None and minimum is not None and fixed(strength) < fixed(minimum):
        return step(rule, "engine", "Дивизия передаётся в обработчик уничтожения",
                    f"Сила обработчика {decimal_text(fixed(strength))} ниже порога {decimal_text(fixed(minimum))}.")
    if route == "fail":
        return step(rule, "engine", "Дивизия передаётся в обработчик уничтожения",
                    "Обработчик не получил пригодную цель или путь.")
    if route is None or strength is None or minimum is None:
        return step(rule, "unknown", "Не определён исход после выхода",
                    "Нужны результат поиска пути и отдельная проверка силы после отделения от боя.")
    if route == "stay":
        return step(rule, "engine", "Дивизия выходит в той же провинции",
                    "Провинция не враждебна. Обработчик не выставляет флаг движения в отходе.")
    return step(rule, "engine", "Дивизия уходит по маршруту",
                "Путь ведёт в другую провинцию, проверка силы пройдена. Обработчик выставляет флаг отхода.")


def cancel_attack(x):
    rule = "OP-08"
    if x["cancel_entry"] is False:
        return step(rule, "engine", "Ветка отмены атаки пропущена",
                    "Предыдущие проверки не допустили дивизию к этому проходу.")
    keys = ("cancel_entry", "age_hours", "cancel_age", "attacker_score", "defender_score", "disadvantage_ratio")
    if any(x[key] is None for key in keys):
        return step(rule, "unknown", "Допуск к отмене атаки неизвестен",
                    "Нужны допуск к проходу, время боя, оценки сторон и пороги этой ветки.")
    attack_limit = fixed(x["attacker_score"]) * fixed(x["disadvantage_ratio"]) // Q
    defence = fixed(x["defender_score"])
    age, minimum = x["age_hours"], x["cancel_age"]
    stronger, too_long = defence > attack_limit, age > minimum
    detail = (f"Оценка обороны {decimal_text(defence)} {'>' if stronger else '≤'} "
              f"порога {decimal_text(attack_limit)}. Время {age} ч {'>' if too_long else '≤'} {minimum} ч.")
    if stronger and too_long:
        return step(rule, "engine", "Атака подходит под отмену движения",
                    f"{detail} При пройденном допуске локальный проход ставит CCancelMovementCommand в очередь.")
    return step(rule, "engine", "Проверка отмены не пройдена", f"{detail} Здесь оба условия строго выше порогов.")


def withdrawal(x):
    forced, readiness = forced_exit(x)
    steps = [readiness]
    if forced:
        steps.append(exit_route(x))
    steps.append(cancel_attack(x))
    return report(readiness, steps)


def fallback_gate(x):
    rule = "OP-09"
    checks = []
    if x["country_size"] is not None and x["min_country_size"] is not None:
        if x["country_size"] < x["min_country_size"]:
            return False, step(rule, "engine", "Страна не проходит порог тылового рубежа",
                               f"{x['country_size']} < {x['min_country_size']} по PLAN_MIN_SIZE_FOR_FALLBACK.")
        checks.append(f"Размер страны {x['country_size']} ≥ {x['min_country_size']}.")
    if x["span"] is not None and x["pocket"] is not None:
        limit = 2 * x["pocket"]
        if x["span"] <= limit:
            return False, step(rule, "engine", "Участки не проходят проверку размера",
                               f"Сумма размеров {x['span']} ≤ 2 × MICRO_POCKET_SIZE ({limit}).")
        checks.append(f"Сумма размеров {x['span']} > {limit}.")
    if x["balance"] is not None:
        if fixed(x["balance"]) >= 75_000:
            return False, step(rule, "engine", "Показатель фронта не допускает рубеж",
                               "В этой ветке нужен показатель строго ниже 0,75.")
        checks.append(f"Показатель фронта {decimal_text(fixed(x['balance']))} < 0,75.")
    if x["other_front_checks"] is False:
        return False, step(rule, "engine", "Фронт не прошёл остальные проверки",
                           "Переназначение на рубеж в этой ветке пропускается.")
    if len(checks) < 3 or x["other_front_checks"] is None:
        return None, step(rule, "unknown", "Допуск рубежа неизвестен",
                          "Нужны оба размера, показатель фронта и результат остальных проверок OP-09.")
    return True, step(rule, "engine", "Фронт допускает тыловой рубеж", "\n".join(checks))


def fallback_transfer(x, gate):
    rule = "OP-10"
    if gate is False or x["orders_ready"] is False:
        return step(rule, "engine", "Переход по этой ветке пропущен",
                    "Для проверки нужны допущенный фронт, существующий рубеж и текущий фронтовой приказ.")
    if gate is None or x["orders_ready"] is None or any(x[key] is None for key in ("total", "weak", "strong", "losing_factor")):
        return step(rule, "unknown", "Переход на рубеж неизвестен",
                    "Нужны допуск рубежа, текущее состояние приказов и состав группы.")
    if x["weak"] + x["strong"] > x["total"]:
        return step(rule, "unknown", "Состав группы противоречив",
                    "Сильные и слабые считаются отдельно. Их сумма не может превышать число дивизий.")
    weak, strong = (x[key] * Q // x["total"] for key in ("weak", "strong"))
    adjusted = weak * fixed(x["losing_factor"]) // Q
    passed = adjusted > strong
    detail = (f"Доля слабых {decimal_text(weak)}, доля сильных {decimal_text(strong)}. "
              f"После FALLBACK_LOSING_FACTOR получилось {decimal_text(adjusted)} {'>' if passed else '≤'} {decimal_text(strong)}.")
    if passed:
        return step(rule, "engine", "Снять фронтовой приказ и распределить по рубежу",
                    f"{detail} Проверка ставит удаление приказа в очередь и переходит к назначению.")
    return step(rule, "engine", "Проверка удерживает фронтовой приказ", detail)


def fallback(x):
    allowed, gate = fallback_gate(x)
    outcome = fallback_transfer(x, allowed)
    keys = ("org_ratio", "equipment_ratio", "org_strong", "equipment_strong", "org_weak", "equipment_weak")
    if all(x[key] is not None for key in keys):
        org, strength, org_strong, str_strong, org_weak, str_weak = (fixed(x[key]) for key in keys)
        category = "сильная" if org >= org_strong or strength >= str_strong else (
            "слабая" if org <= org_weak or strength <= str_weak else "промежуточная"
        )
        outcome["detail"] += (f"\nДивизия из примера классификации — {category}. "
                              "Этот пример показывает категорию отдельно от введённых счётчиков всей группы.")
    return report(outcome, [gate, outcome])


def aifc_activation(x):
    rule = "FC-01"
    if x["eligible"] is None:
        return step(rule, "unknown", "Неизвестно, дошёл ли ИИ до проверки",
                    "Укажите, существует ли группа с первым приказом и дивизиями.")
    if not x["eligible"]:
        return step(rule, "engine", "Обновление пропущено",
                    "Условие входа не выполнено. Движок оставляет прежний флаг и счётчик как есть.")
    conditions = []
    evidence = []
    for field, limit_field, label in (("org", "org_limit", "Организация"), ("position", "position_limit", "В позиции")):
        if x[field] is None or x[limit_field] is None:
            conditions.append(None)
            evidence.append(f"{label}: нет входа или порога.")
        else:
            value, limit = fixed(x[field]), fixed(x[limit_field])
            passed = value > limit
            conditions.append(passed)
            sign = ">" if passed else "≤"
            evidence.append(f"{label}: {decimal_text(value)} {sign} {decimal_text(limit)}.")
    detail = "\n".join(evidence)
    if all(conditions):
        return step(rule, "engine", "AIFC активен · счётчик 0",
                    f"{detail}\nОбе величины строго больше порогов. Флаг включён, счётчик сброшен.")
    if False not in conditions:
        return step(rule, "unknown", "Успех проверки не установлен", detail)
    if x["failures"] is None or x["delay"] is None:
        return step(rule, "unknown", "Проверка не прошла · состояние неизвестно",
                    f"{detail}\nНужны предыдущий счётчик и порог остановки.")
    count = x["failures"] + 1
    if count > x["delay"]:
        return step(rule, "engine", f"AIFC выключен · счётчик {count}",
                    f"{detail}\n{count} > {x['delay']}. Флаг сброшен.")
    if x["was_active"] is None:
        return step(rule, "unknown", f"Счётчик {count} · нужен прежний флаг",
                    f"{detail}\n{count} ≤ {x['delay']}. Состояние флага сохраняется.")
    state = "активен" if x["was_active"] else "выключен"
    return step(rule, "engine", f"AIFC {state} · счётчик {count}",
                f"{detail}\n{count} ≤ {x['delay']}. Состояние флага сохраняется.")


def aifc_budget(x):
    rule = "FC-02"
    if any(x[key] is None for key in ("extra", "strategy", "base", "cap")):
        return step(rule, "unknown", "Лимит дивизий для AIFC неизвестен",
                    "Нужны число дивизий сверх минимума, базовая доля, эффективная поправка и потолок.")
    ratio = max(0, fixed(x["base"]) + x["strategy"] * (Q // 100))
    preliminary = min(x["extra"], x["extra"] * ratio // Q)
    budget = min(x["cap"], preliminary) if preliminary > 1 else 0
    return step(rule, "engine", f"Запрос AIFC: {budget} див.",
                f"Доля {decimal_text(ratio)}, сверх минимума {x['extra']} див., расчёт даёт {preliminary}. "
                f"Запросы до одной дивизии отбрасываются. Положительный потолок: {x['cap']}.")


def concentration(x):
    activation = aifc_activation(x)
    return report(activation, [aifc_budget(x), activation])


def priority_share(x):
    units, size, low, high = (x[k] for k in ("participants", "positions", "min_share", "max_share"))
    if None in (units, size, low, high):
        return step("PO-00", "unknown", "Доля неизвестна", "Нужны численность, число позиций и обе доли.")
    density = units * Q // size
    # The middle interval rises from MIN to MAX in build 1.20.2.
    if density <= 2 * Q:
        share = fixed(high)
    elif density > 3 * Q:
        share = fixed(low)
    else:
        span = fixed(high) - fixed(low)
        share = fixed(low) + (1 if span >= 0 else -1) * ((density - 2 * Q) * abs(span) // Q)
    return step("PO-00", "engine", f"Доля по приоритету — {decimal_text(share * 100)}%",
                f"Плотность {units} / {size} = {decimal_text(density)}. При порогах 2 и 3 "
                f"до округления распределяется {decimal_text(units * share)}. "
                "Это отдельный расчёт. Для получения потребностей двух провинций нужны веса всей линии.")


def position(x):
    # First pick after forming the candidate pool. No departing units,
    # temporary exclusions or provisional transfers in this example.
    scores = []
    for prefix in ("one", "two"):
        priority, need, here, incoming = (x[f"{prefix}_{k}"] for k in ("priority", "need", "here", "incoming"))
        if None in (priority, need, here, incoming):
            missing = step("PO-01", "unknown", "Цель неизвестна", "Заполните обе провинции.")
            return report(missing, [missing, priority_share(x)])
        count = here + incoming
        deficit = need - count
        if deficit <= 0:
            score = fixed(priority) // (10 - deficit)
        else:
            score = fixed(priority) * (10 if count == 0 else deficit)
        scores.append((deficit >= 2, score, count, need))
    winner = max(range(2), key=lambda i: scores[i][:2])
    urgent, _, count, need = scores[winner]
    stage = "Сначала рассматривается дефицит от двух." if urgent else "Обе позиции доступны во втором проходе."
    target = step("PO-01", "engine", f"Выбрана провинция {winner + 1}",
                  f"{stage} Баллы 1 и 2 — {decimal_text(scores[0][1])} и {decimal_text(scores[1][1])}. "
                  f"На месте и в пути {count} из {need}. При равенстве в одном проходе остаётся первая.")
    if x["source_need"] is None or x["source_count"] is None:
        donor = step("PO-02", "unknown", "Источник неизвестен", "Нужны численность и потребность у источника.")
        return report(target, [target, donor, priority_share(x)])
    after = (x["source_count"] - 1) * Q // x["source_need"]
    current = count * Q // need
    permitted = after > current
    donor = step("PO-02", "engine", "Снятие допустимо" if permitted else "Снятие заблокировано",
                 f"После снятия у источника {decimal_text(after)}, у цели {decimal_text(current)}. "
                 "У источника должно остаться строго больше в долях потребности.")
    steps = [target, donor]
    if permitted:
        if x["distance"] is None or x["weight"] is None:
            steps.append(step("PO-03", "unknown", "Допуск по расстоянию неизвестен", "Нужны дистанция и вес режима."))
        else:
            distance = min(fixed(x["distance"]), 1000 * Q)
            score = 10000 * Q - (distance * 10 * fixed(x["weight"])) // Q
            steps.append(step("PO-03", "engine", "Кандидат допущен к оценке" if score >= 0 else "Кандидат слишком далеко",
                              f"При коэффициенте 10 результат {decimal_text(score)}. Отсечение строго ниже нуля. "
                              "Итоговое назначение зависит от доступности пути, других оценок и конкурентов."))
    return report(target, [*steps, priority_share(x)])


def stickiness(x):
    if None in (x["score"], x["marker"], x["target"]) or (x["marker"] and x["factor"] is None):
        result = step("PO-04", "unknown", "Поправка неизвестна",
                      "Нужны балл, ID кандидата, метка и для ненулевой метки множитель.")
    else:
        score = fixed(x["score"])
        if not x["marker"]:
            detail = "Метка пуста. Множитель пропускается."
        elif x["target"] == x["marker"]:
            score = score * fixed(x["factor"]) // Q
            detail = "Метка совпала с целью. Балл умножается на коэффициент."
        else:
            score = score * Q // fixed(x["factor"])
            detail = "Метка указывает на другую провинцию. Балл делится на коэффициент."
        result = step("PO-04", "engine", f"Балл после поправки — {decimal_text(score)}",
                      detail + " Для назначения нужны сравнение с другими частями и проверка маршрута.")
    return report(result, [result])


def template_change(x):
    if x["share"] is None or x["size"] is None:
        cap = step("TP-01", "unknown", "Лимит неизвестен", "Введите размер выборки и долю.")
    else:
        n = max(1, (x["size"] * fixed(x["share"]) + Q // 2) // Q)
        cap = step("TP-01", "engine", f"Лимит за проход — {n}",
                   "Движок округляет произведение числа дивизий и доли. Минимум равен единице. "
                   "Если ни одна пара шаблонов не подходит, переводов может быть ноль.")
    if None in (x["shortfall"], x["days"], x["quadruple"]):
        check = step("TP-02", "unknown", "Допуск пары неизвестен", "Заполните параметры дефицита.")
    else:
        threshold = x["days"] * (4 if x["quadruple"] else 1)
        skip = x["shortfall"] > threshold
        check = step("TP-02", "engine", "Пара отклонена" if skip else "Проверка дефицита пройдена",
                     f"Дней дефицита {x['shortfall']}, предел {threshold}. "
                     "Проверка пропускает равенство. Для выдачи команды нужны и другие условия.")
    return report(cap, [cap, check])


def cohesion(x):
    rule = "OP-04"
    if any(value is None for value in x.values()):
        outcome = step(rule, "unknown", "Режим сплочённости неизвестен",
                       "Введите размер участка, число дивизий и обе настройки.")
        return report(outcome, [outcome])
    length_ok = x["span"] >= x["min_span"]
    threshold_q = x["span"] * fixed(x["units_per_tile"])
    units_ok = x["units"] * Q > threshold_q
    mode = "Стандартная сплочённость" if length_ok and units_ok else "Свободная сплочённость"
    outcome = step(rule, "engine", mode,
                   f"Размер {x['span']} {'≥' if length_ok else '<'} {x['min_span']}. "
                   f"Дивизий {x['units']} {'>' if units_ok else '≤'} {decimal_text(threshold_q)}. "
                   "Проверка выбирает режим группы. Движение и окопанность измеряются отдельно.")
    return report(outcome, [outcome])


EVALUATORS = {
    "position": position,
    "stickiness": stickiness, "template": template_change,
    "fronts": fronts, "transfer": transfer, "offensive": ordinary_plan, "withdrawal": withdrawal,
    "fallback": fallback, "concentration": concentration, "cohesion": cohesion,
}


def scenario_values(kind, side, raw):
    if not isinstance(raw, dict):
        raise ScenarioError(f"Вариант {side.upper()} должен содержать поля сценария.")
    fields = {field["id"]: field for group in CATALOG["scenarios"][kind]["groups"] for field in group["fields"]}
    unexpected = raw.keys() - fields.keys()
    if unexpected:
        raise ScenarioError(f"Вариант {side.upper()} содержит неизвестные поля: {', '.join(sorted(unexpected))}.")
    values = {}
    for key, field in fields.items():
        value = raw.get(key)
        if value is not None:
            label = f"{side.upper()} · {field['label']}"
            match field["type"]:
                case "boolean":
                    if type(value) is not bool:
                        raise ScenarioError(f"{label}. Ожидается да или нет.")
                case "choice":
                    if not isinstance(value, str) or value not in field["options"]:
                        raise ScenarioError(f"{label}. Неизвестное значение.")
                case "integer" | "number":
                    types = (int,) if field["type"] == "integer" else (int, float)
                    if type(value) not in types or (isinstance(value, float) and not math.isfinite(value)):
                        raise ScenarioError(f"{label}. Ожидается число в допустимом формате.")
                    if not field["min"] <= value <= field["max"]:
                        raise ScenarioError(f"{label}. Допустимо от {field['min']} до {field['max']}.")
                    if field["type"] == "number" and Decimal(str(value)) * Q != fixed(value):
                        raise ScenarioError(f"{label}. Допустимо до пяти знаков после запятой.")
        values[key] = value
    return values


def evaluate(payload):
    if not isinstance(payload, dict) or type(payload.get("schema_version")) is not int or payload["schema_version"] != CATALOG["schema_version"]:
        raise ScenarioError("Сохранение должно иметь формат сценария AI Lab версии 1.")
    kind = payload.get("kind")
    if not isinstance(kind, str) or kind not in EVALUATORS:
        raise ScenarioError("Неизвестный тип сценария.")
    build = CATALOG["scenarios"][kind].get("build", BUILD)
    if payload.get("build_sha256") != build["sha256"]:
        raise ScenarioError(f"Этот сценарий относится к другой сборке. Поддерживается {build['version']}.")
    run = EVALUATORS[kind]
    return {side: run(scenario_values(kind, side, payload.get(side))) for side in ("a", "b")}
