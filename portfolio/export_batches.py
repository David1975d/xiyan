"""Export the four approved batches as static workbench data. Reads SQLite only."""
import argparse
from contextlib import closing
import gzip
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from domain import public_review
from negative import retrospective
from retrospective_groups import rank_against_peers

BATCHES = {
    "cpt": "4037effd7e3b4dc792473f082cdeeeaf",
    "cybers": "dc438371c726433e9d36c5e1157e6ab8",
    "on": "eae4c532996b45779fda323a59d01129",
    "foyes": "56fc0fe0e02e4b30a9c3e677c385dfb9",
}


def pick(source, keys):
    return {key: source[key] for key in keys.split() if key in source}


def export_record(record, identifier):
    review = public_review(record)
    row = pick(review, "main_text followup_text specification execution processing_state processing_label check_kinds summary handling_hint problem_tags")
    row["review_id"] = identifier
    row["reply"] = pick(review["reply"], "text available confirmed stale status")
    analysis = review["display_analysis"]
    row["display_analysis"] = {
        "issues": [pick(issue, "issue_id topic summary evidence stage attitude user_claim progress uncertainty") for issue in analysis["issues"]],
        "actions": [pick(action, "issue_id title detail") for action in analysis["actions"]],
        **{key: [pick(item, "check_id issue_id action evidence kind missing") for item in analysis.get(key, [])]
           for key in ("checks", "followup_checks")},
    }
    row["check_items"] = []
    for item in review["check_items"]:
        visible = pick(item, "check_id issue_id kind missing model_judgment followup_action closed")
        visible["outcome"] = pick(item["outcome"] or {}, "result conclusion")
        row["check_items"].append(visible)
    return row


def export_batch(key, task, report):
    records = task["records"]
    if task["status"] != "completed" or len(records) != 50 or any(r["execution"] != "completed" for r in records):
        raise ValueError(f"{key} does not have 50 completed reviews")
    ids = {r["review_id"]: f"{key}-{i}" for i, r in enumerate(records, 1)}
    categories = []
    for source in report["categories"]:
        category = pick(source, "category_id title mentioned pending_check summary priority")
        category["core_problems"] = [pick(p, "problem mentioned") for p in source["core_problems"]]
        category["action_suggestions"] = [pick(a, "title detail") for a in source["action_suggestions"]]
        category["reviews"] = [
            {**pick(row, "sequence problem_tags summary"), "review_id": ids[row["review_id"]]}
            for row in source["reviews"]
        ]
        if source.get("comparison"):
            category["comparison"] = pick(source["comparison"], "summary")
        categories.append(category)
    return {"id": key, "name": task["name"],
            "records": [export_record(r, ids[r["review_id"]]) for r in records],
            "report": {"analyzed_reviews": len(records), "categories": categories}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        tasks = {}
        for key, identifier in BATCHES.items():
            row = db.execute("SELECT payload FROM tasks WHERE id = ?", (identifier,)).fetchone()
            if not row:
                raise ValueError(f"Missing batch {key}")
            tasks[key] = json.loads(row[0])
    reports = {key: retrospective(task) for key, task in tasks.items()}
    # Derive priorities from the same four batches offered in the portfolio.
    for key, report in reports.items():
        peers = [retrospective(task) for other, task in tasks.items() if other != key]
        rank_against_peers(report, peers)
    output = [export_batch(key, task, reports[key]) for key, task in tasks.items()]
    payload = json.dumps(output, ensure_ascii=False, separators=(",", ":")) + "\n"
    (ROOT / "portfolio" / "batches.json.gz").write_bytes(gzip.compress(payload.encode("utf-8"), mtime=0))


if __name__ == "__main__":
    main()
