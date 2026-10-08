"""Файловые операции без зависимости от графического интерфейса."""

from dataclasses import dataclass
from pathlib import Path
import hashlib
import os
import re
import shutil


def parse_numbers(text: str) -> tuple[str, ...]:
    # Строки остаются строками: ведущие нули имеют значение.
    return tuple(dict.fromkeys(re.findall(r"[0-9]+", text)))


def is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def validate_roots(source: Path, target: Path) -> tuple[Path, Path]:
    source, target = source.resolve(strict=True), target.resolve(strict=True)
    if not source.is_dir() or not target.is_dir():
        raise ValueError("Источник и назначение должны быть существующими папками.")
    if source == target or source in target.parents or target in source.parents:
        raise ValueError("Выберите разные папки, не вложенные друг в друга.")
    return source, target


@dataclass(frozen=True)
class Match:
    path: Path
    numbers: tuple[str, ...]
    conflict: bool
    identity: tuple[int, int, int, int]


def identity(path: Path) -> tuple[int, int, int, int]:
    stat = path.stat(follow_symlinks=False)
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def scan(source: Path, target: Path, numbers: tuple[str, ...], kind: str = "all") -> list[Match]:
    source, target = validate_roots(source, target)
    if not numbers:
        raise ValueError("Введите хотя бы одно число.")
    found = []
    for path in sorted(source.iterdir(), key=lambda p: p.name.casefold()):
        if is_link(path) or not (path.is_file() or path.is_dir()):
            continue
        if kind == "files" and not path.is_file():
            continue
        if kind == "folders" and not path.is_dir():
            continue
        hits = tuple(n for n in numbers if n in path.name)
        if hits:
            found.append(Match(path, hits, os.path.lexists(target / path.name), identity(path)))
    return found


def manifest(path: Path) -> dict[str, str]:
    """Хеши содержимого, включая пустые папки; ссылки не разыменовываются."""
    result = {}

    def visit(current: Path, key: str) -> None:
        if is_link(current):
            raise ValueError(f"Ссылки и junction не поддерживаются: {current}")
        if current.is_dir():
            result[key] = "directory"
            for child in sorted(current.iterdir()):
                visit(child, key + "/" + child.name)
        elif current.is_file():
            with current.open("rb") as stream:
                result[key] = hashlib.file_digest(stream, "sha256").hexdigest()
        else:
            raise ValueError(f"Неподдерживаемый объект: {current}")

    visit(path, ".")
    return result


def copy_exclusive(source: Path, target: Path) -> None:
    if is_link(source):
        raise ValueError(f"Ссылка пропущена: {source}")
    if source.is_dir():
        target.mkdir()  # Без exist_ok: существующие каталоги не объединяем.
        for child in source.iterdir():
            copy_exclusive(child, target / child.name)
        shutil.copystat(source, target)
    else:
        with source.open("rb") as reader, target.open("xb") as writer:
            shutil.copyfileobj(reader, writer)
        shutil.copystat(source, target)


def transfer(item: Match, source: Path, target: Path, move: bool = False) -> str:
    source, target = validate_roots(source, target)
    path = item.path
    if path.parent != source or is_link(path) or identity(path) != item.identity:
        raise ValueError("Источник изменился после поиска. Выполните поиск заново.")
    destination = target / path.name
    if os.path.lexists(destination):
        return "Пропущено: имя уже занято"
    before = manifest(path)
    try:
        copy_exclusive(path, destination)
        if manifest(destination) != before or manifest(path) != before:
            raise ValueError("Содержимое изменилось или копия не прошла проверку SHA-256")
    except Exception as error:
        raise RuntimeError(
            f"{error}. Источник сохранён; проверьте возможную неполную копию: {destination}"
        ) from error
    if move:
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        except OSError as error:
            raise RuntimeError(f"Копия проверена, но источник удалён не полностью: {error}") from error
    return "Перемещено и проверено" if move else "Скопировано и проверено"
