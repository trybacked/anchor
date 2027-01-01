"""Turn Defog's public benchmark into four organizations. Questions are not edited.

    git clone https://github.com/defog-ai/sql-eval
    git clone https://github.com/defog-ai/defog-data
    python tools/import_defog.py sql-eval defog-data organizations

Each company's handbook is made of Defog's own definitions, verbatim: the glossary
of the database plus the instructions that accompany its 16 questions.
"""

from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

TODAY = "2026-12-31"

COMPANIES = {
    "broker": ("Broker", "Finance"),
    "car_dealership": ("Car dealership", "Automotive retail"),
    "derm_treatment": ("Dermatology clinic", "Healthcare"),
    "ewallet": ("E-wallet", "Payments"),
}

# Questions whose wording rests on a term that only the company can define.
DEFINITIONS = {
    "broker": [4, 5, 6, 12, 13, 14, 15],
    "car_dealership": [4, 5, 6, 12, 13, 14, 15],
    "derm_treatment": [4, 5, 7, 12, 13, 14, 15],
    "ewallet": [4, 5, 9, 12, 13, 14, 15],
}

# Decided before any agent ran, by checking the reference SQL against the company's
# own words. A question is left out when two careful readings give different results.
EXCLUDED: dict[tuple[str, int], str] = {
    (
        "derm_treatment",
        9,
    ): "Three drugs share first place, so the single expected row is arbitrary.",
    ("ewallet", 7): "No rows in the period: any query that returns nothing would pass.",
    (
        "ewallet",
        13,
    ): "The definition gives an average of user averages, the reference one over rows.",
    ("ewallet", 14): "The reference counts payments received by users as if by merchants.",
}

# Further readings that the company's words allow just as well.
ALSO_ACCEPTED: dict[tuple[str, int], list[str]] = {
    ("derm_treatment", 1): [
        "SELECT AVG(weight_kg) FROM patients WHERE patient_id IN (SELECT patient_id FROM"
        " treatments JOIN drugs USING (drug_id) WHERE drug_name = 'Drugalin')"
    ],
    ("derm_treatment", 5): [
        "SELECT d.doc_id, d.specialty, COUNT(DISTINCT t.drug_id), DENSE_RANK() OVER (PARTITION BY"
        " d.specialty ORDER BY COUNT(DISTINCT t.drug_id) DESC) FROM doctors d LEFT JOIN treatments"
        " t ON d.doc_id = t.doc_id GROUP BY d.doc_id, d.specialty"
    ],
    ("ewallet", 0): [
        "SELECT u.uid, COUNT(t.txid) FROM consumer_div.users u LEFT JOIN"
        " consumer_div.wallet_transactions_daily t ON u.uid = t.sender_id AND t.sender_type = 0"
        " GROUP BY u.uid"
    ],
}

# Results by week or month, where periods without data may be listed or left out.
EMPTY_PERIODS = {
    ("broker", 6),
    ("broker", 8),
    ("derm_treatment", 7),
    ("derm_treatment", 8),
    ("ewallet", 6),
    ("ewallet", 9),
}


def variants(query: str) -> list[str]:
    """Split alternatives, and expand Defog's ``{a, b}`` (either column will do)."""
    result = []
    for statement in filter(None, (part.strip() for part in query.split(";"))):
        choice = re.search(r"\{([^{}]+)\}", statement)
        if not choice:
            result.append(statement)
            continue
        options = [option.strip() for option in choice[1].split(",")]
        for picked in [*options, ", ".join(options)]:
            expanded = statement.replace(choice[0], picked).replace("{}", picked)
            result.append(expanded)
    return result


def handbook(name: str, glossary: str, instructions: list[str]) -> str:
    seen: list[str] = []
    for text in instructions:
        cleaned = " ".join(text.split())
        if cleaned not in seen:
            seen.append(cleaned)
    lines = [f"# {name}: data handbook", "", "## Glossary and data notes", "", glossary.strip()]
    lines += ["", "## Definitions and reporting instructions", ""]
    lines += [f"- {text}" for text in seen]
    return "\n".join(lines) + "\n"


def main(evaluation: Path, data: Path, target: Path) -> None:
    with open(
        evaluation / "data" / "instruct_advanced_postgres.csv", encoding="utf-8", newline=""
    ) as f:
        rows = list(csv.DictReader(f))
    for company, (name, sector) in COMPANIES.items():
        own = [row for row in rows if row["db_name"] == company]
        source = data / "defog_data" / company
        metadata = json.loads((source / f"{company}.json").read_text(encoding="utf-8"))
        script = (source / f"{company}.sql").read_text(encoding="utf-8")
        first_row = re.search(r"^\s*INSERT INTO", script, re.MULTILINE | re.IGNORECASE)
        assert first_row, company
        comments = []
        for table, columns in metadata["table_metadata"].items():
            for column in columns:
                if text := column["column_description"].strip():
                    quoted = text.replace("'", "''")
                    comments.append(
                        f"COMMENT ON COLUMN {table}.{column['column_name']} IS '{quoted}';"
                    )
        schema = script[: first_row.start()].rstrip() + "\n\n" + "\n".join(comments) + "\n"
        questions: list[dict[str, str]] = []
        answers: dict[str, dict[str, object]] = {}
        for index, row in enumerate(own):
            if (company, index) in EXCLUDED:
                continue
            key = f"q{index + 1:02d}"
            questions.append(
                {
                    "id": key,
                    "text": " ".join(row["question"].split()),
                    "category": "definition" if index in DEFINITIONS[company] else "generic",
                    "answer_with": "sql",
                }
            )
            answers[key] = {
                "kind": "sql",
                "sql": variants(row["query"]) + ALSO_ACCEPTED.get((company, index), []),
                "source": " ".join(row["instructions"].split()),
            }
            if (company, index) in EMPTY_PERIODS:
                answers[key]["empty_periods"] = "optional"
        folder = target / company
        for part in ("documents", "questions", "answers"):
            (folder / part).mkdir(parents=True, exist_ok=True)
        contents = {
            "organization.json": {
                "name": name,
                "sector": sector,
                "origin": "defog-ai/sql-eval and defog-ai/defog-data, Apache-2.0",
                "today": TODAY,
                "excluded": {
                    f"q{index + 1:02d}": reason
                    for (owner, index), reason in EXCLUDED.items()
                    if owner == company
                },
            },
            "questions/first.json": questions,
            "answers/first.json": answers,
        }
        for filename, content in contents.items():
            (folder / filename).write_text(
                json.dumps(content, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
            )
        (folder / "schema.sql").write_text(schema, encoding="utf-8")
        (folder / "data.sql").write_text(script[first_row.start() :], encoding="utf-8")
        (folder / "documents" / "handbook.md").write_text(
            handbook(name, metadata["glossary"], [row["instructions"] for row in own]),
            encoding="utf-8",
        )
        print(company, len(questions), "questions")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]))
