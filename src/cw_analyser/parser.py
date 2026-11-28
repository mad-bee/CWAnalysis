from __future__ import annotations

import csv
from pathlib import Path

from .models import Issue, ParseResult
from .morse import MORSE

MAX_RECORDED_ISSUES = 1000


def parse_csv(path: Path, delimiter: str = ",") -> ParseResult:
    values = {char: [[] for _ in pattern] for char, pattern in MORSE.items()}
    spaces = {char: [[] for _ in pattern] for char, pattern in MORSE.items()}
    issues: list[Issue] = []
    counts: dict[str, int] = {}
    accepted = rejected = duplicates_filtered = 0
    alternating_mark_space = False
    pending_record: tuple[str, tuple[float, ...], tuple[float | None, ...]] | None = None
    pending_count = 0

    def flush_pending() -> None:
        nonlocal accepted, duplicates_filtered, pending_record, pending_count
        if pending_record is None:
            return
        char, timings, parsed_spaces = pending_record
        if pending_count == 1:
            for position, timing in enumerate(timings):
                values[char][position].append(timing)
            for position, spacing in enumerate(parsed_spaces):
                if spacing is not None:
                    spaces[char][position].append(spacing)
            accepted += 1
        else:
            duplicates_filtered += pending_count
        pending_record = None
        pending_count = 0

    def reject(line: int, reason: str, row: list[str]) -> None:
        nonlocal rejected
        flush_pending()
        rejected += 1
        counts[reason] = counts.get(reason, 0) + 1
        if len(issues) < MAX_RECORDED_ISSUES:
            issues.append(Issue(line, reason, delimiter.join(row)[:300], str(path)))

    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter=delimiter)
        for line, row in enumerate(reader, start=1):
            if not row or not any(cell.strip() for cell in row):
                reject(line, "empty record", row)
                continue
            char = row[0].strip().upper()
            if line == 1 and char in {"CHARACTER", "CHAR", "LETTER"}:
                headings = [cell.strip().lower() for cell in row[1:]]
                alternating_mark_space = bool(headings) and headings[0].startswith("mark")
                continue
            if char not in MORSE:
                reject(line, "unknown character", row)
                continue
            expected = len(MORSE[char])
            cells = [cell.strip() for cell in row[1:]]
            if alternating_mark_space:
                # Recorder exports use mark1,space1,mark2,space2,... .
                spacing_cells = cells[1 : expected * 2 : 2]
                cells = cells[0 : expected * 2 : 2]
            if len(cells) != expected or any(cell == "" for cell in cells):
                reject(line, "wrong element count", row)
                continue
            try:
                timings = [float(cell) for cell in cells]
            except ValueError:
                reject(line, "invalid number", row)
                continue
            if any(not _finite_positive(value) for value in timings):
                reject(line, "non-positive or non-finite timing", row)
                continue
            parsed_spaces: list[float | None] = []
            if alternating_mark_space:
                for cell in spacing_cells:
                    try:
                        spacing = float(cell)
                    except ValueError:
                        spacing = None
                    parsed_spaces.append(spacing if spacing is not None and _finite_positive(spacing) else None)
                record = (char, tuple(timings), tuple(parsed_spaces))
                if record == pending_record:
                    pending_count += 1
                else:
                    flush_pending()
                    pending_record = record
                    pending_count = 1
                continue
            for position, timing in enumerate(timings):
                values[char][position].append(timing)
            accepted += 1

    flush_pending()

    return ParseResult(values, accepted, rejected, issues, counts, spaces, duplicates_filtered)


def parse_csvs(paths: list[Path], delimiter: str = ",") -> ParseResult:
    """Parse and merge multiple CSV recordings into one result."""
    combined_values = {char: [[] for _ in pattern] for char, pattern in MORSE.items()}
    combined_spaces = {char: [[] for _ in pattern] for char, pattern in MORSE.items()}
    combined_issues: list[Issue] = []
    combined_counts: dict[str, int] = {}
    accepted = rejected = duplicates_filtered = 0

    for path in paths:
        parsed = parse_csv(path, delimiter)
        for char, columns in parsed.values.items():
            for position, timings in enumerate(columns):
                combined_values[char][position].extend(timings)
        for char, columns in parsed.spaces.items():
            for position, timings in enumerate(columns):
                combined_spaces[char][position].extend(timings)
        accepted += parsed.accepted
        rejected += parsed.rejected
        duplicates_filtered += parsed.duplicates_filtered
        remaining = MAX_RECORDED_ISSUES - len(combined_issues)
        if remaining > 0:
            combined_issues.extend(parsed.issues[:remaining])
        for reason, count in parsed.issue_counts.items():
            combined_counts[reason] = combined_counts.get(reason, 0) + count

    return ParseResult(combined_values, accepted, rejected, combined_issues, combined_counts,
                       combined_spaces, duplicates_filtered)


def _finite_positive(value: float) -> bool:
    return value > 0 and value != float("inf") and value != float("-inf") and value == value
