from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from pathlib import Path


def validate_selected_columns(
    csv_path: Path,
    requested_columns: list[str],
) -> list[str]:
    """校验调用方指定的 CSV 列，并保留请求中的列顺序。"""

    if not requested_columns:
        raise ValueError("At least one columns query parameter is required.")
    if any(not column.strip() for column in requested_columns):
        raise ValueError("CSV column names cannot be empty.")

    duplicates = _find_duplicates(requested_columns)
    if duplicates:
        raise ValueError(f"Duplicate CSV columns: {', '.join(duplicates)}.")

    with csv_path.open("r", encoding="utf-8", newline="") as file:
        reader = csv.reader(file)
        available_columns = next(reader, None)

    if not available_columns:
        raise ValueError("Result CSV is empty or has no header.")

    available_set = set(available_columns)
    unknown_columns = [
        column for column in requested_columns if column not in available_set
    ]
    if unknown_columns:
        raise ValueError(
            "Unknown CSV columns: "
            f"{', '.join(unknown_columns)}. "
            "Use exact column names from the full CSV header."
        )

    return list(requested_columns)


def iter_selected_csv(
    csv_path: Path,
    selected_columns: list[str],
) -> Iterator[str]:
    """逐行生成选列后的 CSV，避免把整个结果文件一次性读入内存。"""

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")

    def render_row(values: list[str]) -> str:
        buffer.seek(0)
        buffer.truncate(0)
        writer.writerow(values)
        return buffer.getvalue()

    yield render_row(selected_columns)
    with csv_path.open("r", encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file)
        for row in reader:
            yield render_row([row[column] for column in selected_columns])


def _find_duplicates(values: list[str]) -> list[str]:
    seen: set[str] = set()
    duplicates: list[str] = []
    for value in values:
        if value in seen and value not in duplicates:
            duplicates.append(value)
        seen.add(value)
    return duplicates
