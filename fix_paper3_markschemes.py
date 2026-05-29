import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from studybot.db import connect

CSV_PATH = Path(__file__).parent / "questions_repaired.csv"

rows = []
with open(CSV_PATH, newline="", encoding="utf-8") as f:
    for row in csv.DictReader(f):
        if row["paper"].startswith("Paper3-"):
            rows.append((row["markscheme"], int(row["id"])))

if not rows:
    print("No Paper3 rows found in CSV.")
    sys.exit(1)

sample_id = rows[0][1]

with connect() as conn:
    before = conn.execute("SELECT markscheme FROM questions WHERE id = ?", (sample_id,)).fetchone()
    print(f"=== BEFORE (id={sample_id}) ===\n{before['markscheme'][:300]}\n")

    conn.executemany("UPDATE questions SET markscheme = ? WHERE id = ?", rows)
    conn.commit()

    after = conn.execute("SELECT markscheme FROM questions WHERE id = ?", (sample_id,)).fetchone()
    print(f"=== AFTER (id={sample_id}) ===\n{after['markscheme'][:300]}\n")

print(f"Updated {len(rows)} Paper 3 markschemes.")
