#!/usr/bin/env python3
"""Валидатор контент-пака Fishing Horizons.

Проверяет согласованность всех Data/*.json и i18n/*.json:
  - JSON парсится (с учётом // и /* */ комментариев);
  - каждая рыба из FishDataInfo есть в Stats/Aquarium/Pond/i18n;
  - формат строк Data/Fish (обычные и trap-рыбы);
  - ссылки в FishDataLocation ведут на существующих рыб;
  - паритет ключей переводов en/ru/uk;
  - уникальность SpriteIndex.

Запуск: python3 scripts/validate_content.py [путь к корню пака]
Код выхода: 0 = ок (могут быть warnings), 1 = есть ошибки.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ERRORS: list[str] = []
WARNINGS: list[str] = []

VALID_SEASONS = {"spring", "summer", "fall", "winter"}
VALID_WEATHER = {"sunny", "rainy", "both"}
VALID_BEHAVIOR = {"mixed", "dart", "smooth", "floater", "sinker"}
VANILLA_TRAP_WATER = {"freshwater", "ocean"}


def err(msg: str) -> None:
    ERRORS.append(msg)


def warn(msg: str) -> None:
    WARNINGS.append(msg)


def strip_jsonc(text: str) -> str:
    """Убирает // и /* */ комментарии, не трогая содержимое строк."""
    out: list[str] = []
    i, n = 0, len(text)
    in_str = False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(c)
        i += 1
    # убрать висячие запятые перед } и ]
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def load_jsonc(path: Path) -> dict | None:
    try:
        raw = path.read_text(encoding="utf-8-sig")
        return json.loads(strip_jsonc(raw))
    except FileNotFoundError:
        err(f"{path}: файл не найден")
    except json.JSONDecodeError as e:
        err(f"{path}: не парсится: {e}")
    return None


def entries_of(data: dict, path: str) -> dict[str, object]:
    """Собирает Entries из всех Changes-блоков EditData."""
    merged: dict[str, object] = {}
    for change in data.get("Changes", []):
        for key, value in (change.get("Entries") or {}).items():
            if key in merged:
                warn(f"{path}: дублирующийся ключ Entries '{key}'")
            merged[key] = value
    return merged


def check_stats_line(fish_id: str, line: str) -> None:
    fields = line.split("/")
    if len(fields) < 2:
        err(f"Data/Fish '{fish_id}': слишком мало полей: {line!r}")
        return
    if fields[0] != fish_id:
        warn(f"Data/Fish '{fish_id}': первое поле '{fields[0]}' не совпадает с ID")
    if fields[1] == "trap":
        # Id/trap/chance/junk pairs/water/minSize/maxSize
        if len(fields) != 7:
            err(f"Data/Fish trap '{fish_id}': ожидалось 7 полей, найдено {len(fields)}: {line!r}")
            return
        _, _, chance, _junk, water, min_s, max_s = fields
        if not _is_float(chance):
            err(f"Data/Fish trap '{fish_id}': шанс '{chance}' не число")
        if water not in VANILLA_TRAP_WATER:
            warn(
                f"Data/Fish trap '{fish_id}': тип воды '{water}' не ванильный "
                f"({'/'.join(sorted(VANILLA_TRAP_WATER))}) — нужен CrabPotFishTypes в FishAreas "
                f"локации или поддержка в C#-моде, иначе рыба не ловится ловушкой"
            )
        _check_int_pair(fish_id, min_s, max_s)
        return
    # обычная рыба:
    # Id/difficulty/behavior/minSize/maxSize/times/seasons/weather/junk/depth/spawnMult/depthMult/level/tutorial
    if len(fields) != 14:
        err(f"Data/Fish '{fish_id}': ожидалось 14 полей, найдено {len(fields)}: {line!r}")
        return
    (_, difficulty, behavior, min_s, max_s, times, seasons, weather,
     _junk, _depth, spawn_mult, depth_mult, level, _tutorial) = fields
    if not difficulty.isdigit():
        err(f"Data/Fish '{fish_id}': сложность '{difficulty}' не целое число")
    if behavior not in VALID_BEHAVIOR:
        err(f"Data/Fish '{fish_id}': поведение '{behavior}' не из {sorted(VALID_BEHAVIOR)}")
    _check_int_pair(fish_id, min_s, max_s)
    time_parts = times.split()
    if len(time_parts) % 2 != 0 or not all(p.isdigit() for p in time_parts):
        err(f"Data/Fish '{fish_id}': битые интервалы времени '{times}'")
    else:
        for start, end in zip(time_parts[::2], time_parts[1::2]):
            if not (0 <= int(start) < int(end) <= 3000):
                err(f"Data/Fish '{fish_id}': странный интервал времени {start}-{end}")
    bad_seasons = set(seasons.split()) - VALID_SEASONS
    if bad_seasons:
        err(f"Data/Fish '{fish_id}': неизвестные сезоны {sorted(bad_seasons)}")
    if weather not in VALID_WEATHER:
        err(f"Data/Fish '{fish_id}': погода '{weather}' не из {sorted(VALID_WEATHER)}")
    for name, value in (("spawnMult", spawn_mult), ("depthMult", depth_mult)):
        if not _is_float(value):
            err(f"Data/Fish '{fish_id}': {name} '{value}' не число")
    if not level.isdigit():
        err(f"Data/Fish '{fish_id}': уровень рыбалки '{level}' не целое число")


def _is_float(value: str) -> bool:
    try:
        float(value)
        return True
    except ValueError:
        return False


def _check_int_pair(fish_id: str, min_s: str, max_s: str) -> None:
    if not (min_s.isdigit() and max_s.isdigit()):
        err(f"Data/Fish '{fish_id}': размеры '{min_s}'/'{max_s}' не целые числа")
    elif int(min_s) >= int(max_s):
        err(f"Data/Fish '{fish_id}': minSize {min_s} >= maxSize {max_s}")


I18N_TOKEN = re.compile(r"\{\{\s*i18n\s*:\s*([^}\s]+)\s*\}\}")


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent

    info = load_jsonc(root / "Data" / "FishDataInfo.json")
    stats = load_jsonc(root / "Data" / "FishDataStats.json")
    pond = load_jsonc(root / "Data" / "FishDataPond.json")
    aquarium = load_jsonc(root / "Data" / "FishDataAquarium.json")
    location = load_jsonc(root / "Data" / "FishDataLocation.json")
    load_jsonc(root / "Data" / "FishDataSprite.json")
    load_jsonc(root / "content.json")
    load_jsonc(root / "manifest.json")
    i18n = {
        lang: load_jsonc(root / "i18n" / f"{lang}.json")
        for lang in ("default", "ru", "uk")
    }
    if ERRORS:  # парс-ошибки — дальше нет смысла
        _report()
        return 1

    fish = entries_of(info, "FishDataInfo")
    stats_e = entries_of(stats, "FishDataStats")
    pond_e = entries_of(pond, "FishDataPond")
    aquarium_e = entries_of(aquarium, "FishDataAquarium")

    # --- не-ASCII символы в ID (ловит кириллические двойники латиницы) ---
    def check_ascii(where: str, value: str) -> None:
        bad = [c for c in value if ord(c) > 127 or ord(c) < 32]
        if bad:
            err(f"{where}: '{value}' содержит не-ASCII символы {bad} (кириллица вместо латиницы?)")

    for fish_id in fish:
        check_ascii("FishDataInfo", fish_id)

    # --- покрытие между файлами (Stats/Aquarium — по ключу) ---
    for name, entries in (("FishDataStats", stats_e), ("FishDataAquarium", aquarium_e)):
        for fish_id in fish:
            if fish_id not in entries:
                err(f"{name}: нет записи для '{fish_id}'")
        for fish_id in entries:
            if fish_id not in fish:
                err(f"{name}: '{fish_id}' отсутствует в FishDataInfo")

    # --- пруды: матчинг идёт по RequiredTags (регистронезависимо) ---
    fish_lower = {f.lower(): f for f in fish}
    tag_re = re.compile(r"^id_\(o\)(.+)$", re.I)
    for key, entry in pond_e.items():
        check_ascii("FishDataPond", key)
        if not isinstance(entry, dict):
            err(f"FishDataPond '{key}': значение не объект")
            continue
        tags = entry.get("RequiredTags") or []
        ids = [m.group(1) for t in tags for m in [tag_re.match(str(t))] if m]
        if not ids:
            warn(f"FishDataPond '{key}': нет тега id_(o)... в RequiredTags")
            continue
        for raw in ids:
            check_ascii(f"FishDataPond '{key}' RequiredTags", raw)
            if raw.lower() not in fish_lower:
                err(f"FishDataPond '{key}': тег id_(o){raw} не совпадает ни с одной рыбой из FishDataInfo")
    pond_ids_lower = set()
    for entry in pond_e.values():
        if isinstance(entry, dict):
            for t in entry.get("RequiredTags") or []:
                m = tag_re.match(str(t))
                if m:
                    pond_ids_lower.add(m.group(1).lower())
    for fish_id in fish:
        if fish_id.lower() not in pond_ids_lower:
            warn(f"FishDataPond: нет записи для '{fish_id}'")

    # --- Data/Fish формат ---
    for fish_id, line in stats_e.items():
        if isinstance(line, str):
            check_stats_line(fish_id, line)
        else:
            err(f"FishDataStats '{fish_id}': значение не строка")

    # --- SpriteIndex ---
    seen_sprites: dict[str, str] = {}
    for fish_id, obj in fish.items():
        if not isinstance(obj, dict):
            err(f"FishDataInfo '{fish_id}': значение не объект")
            continue
        sprite = str(obj.get("SpriteIndex", ""))
        if not sprite.isdigit():
            err(f"FishDataInfo '{fish_id}': SpriteIndex '{sprite}' не число")
        elif sprite in seen_sprites:
            err(f"FishDataInfo: SpriteIndex {sprite} у '{fish_id}' и '{seen_sprites[sprite]}'")
        else:
            seen_sprites[sprite] = fish_id
        if obj.get("Name") != fish_id:
            warn(f"FishDataInfo '{fish_id}': Name '{obj.get('Name')}' не совпадает с ключом")

    # --- локации: ссылки на рыб ---
    for change in location.get("Changes", []):
        target = "/".join(change.get("TargetField", []))
        for key, entry in (change.get("Entries") or {}).items():
            if not isinstance(entry, dict):
                continue
            item_id = str(entry.get("ItemId", "")).removeprefix("(O)")
            inner_id = str(entry.get("Id", "")).removeprefix("(O)")
            if item_id and item_id not in fish:
                err(f"FishDataLocation [{target}] '{key}': ItemId '{item_id}' не найден в FishDataInfo")
            if inner_id and inner_id not in fish:
                err(f"FishDataLocation [{target}] '{key}': Id '{inner_id}' не найден в FishDataInfo")
            if key != inner_id:
                warn(f"FishDataLocation [{target}]: ключ '{key}' != Id '{inner_id}' (работает, но неопрятно)")

    # --- i18n ---
    default_keys = set(i18n["default"] or {})
    for fish_id, obj in fish.items():
        if not isinstance(obj, dict):
            continue
        for field in ("DisplayName", "Description"):
            for token in I18N_TOKEN.findall(str(obj.get(field, ""))):
                if token not in default_keys:
                    err(f"i18n: ключ '{token}' ({fish_id}.{field}) отсутствует в default.json")
    for lang in ("ru", "uk"):
        lang_keys = set(i18n[lang] or {})
        for key in sorted(default_keys - lang_keys):
            err(f"i18n/{lang}.json: нет перевода ключа '{key}'")
        for key in sorted(lang_keys - default_keys):
            warn(f"i18n/{lang}.json: лишний ключ '{key}' (нет в default.json)")
    for lang, data in i18n.items():
        for key, value in (data or {}).items():
            if not str(value).strip():
                err(f"i18n/{lang}.json: пустое значение у '{key}'")

    _report()
    return 1 if ERRORS else 0


def _report() -> None:
    for msg in ERRORS:
        print(f"ERROR   {msg}")
    for msg in WARNINGS:
        print(f"WARNING {msg}")
    print(f"\nИтог: {len(ERRORS)} ошибок, {len(WARNINGS)} предупреждений.")


if __name__ == "__main__":
    sys.exit(main())
