import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("history", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    history = json.loads(args.history.read_text(encoding="utf-8"))
    lines = ["# Кандидаты на разбор нестабильности", ""]

    # История Allure содержит последние запуски по одному идентификатору теста.
    # Переход «сбой → успех» требует разбора, поскольку его причиной может быть и исправление.
    for test_id, entry in sorted(history.items()):
        runs = [item for item in entry["items"] if item["status"] in {"passed", "failed", "broken"}]
        for newer, older in zip(runs, runs[1:]):
            if newer["status"] == "passed" and older["status"] in {"failed", "broken"}:
                lines.append(
                    f"- `{test_id}` — {older['status']} → passed. "
                    f"Детали последнего запуска: `{newer['uid']}`."
                )
                break

    if len(lines) == 2:
        lines.append("Переходов от сбоя к успеху в доступной истории нет.")
    args.report.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
