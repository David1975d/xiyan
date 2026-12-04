"""Local-only workspace using the portfolio's prewritten analysis fixtures."""
import argparse
import json
import os
from pathlib import Path

import uvicorn

from domain import Problem
from negative import SCHEMA
from service import ModelFailure

SAMPLES = Path(__file__).resolve().parents[1] / "portfolio" / "samples.json"


class DemoRunner:
    def __init__(self):
        self.samples = {item["text"]: item for item in json.loads(SAMPLES.read_text(encoding="utf-8"))}

    def prepare_for(self, schema):
        if schema != SCHEMA:
            raise Problem(400, "demo_requires_negative", "请使用新版差评工作台。")
        return {"analysis_schema": SCHEMA, "model": "synthetic-demo",
                "workflow": "complaint-triage-v5", "prompt_sha256": "synthetic-demo-v1"}

    def sample_for(self, record):
        sample = self.samples.get(record["main_text"])
        if sample is None or record.get("followup_text"):
            raise ModelFailure("demo_sample_required", "无密钥模式仅支持 portfolio/samples.csv 的合成样本。")
        return sample

    def analyze(self, review, task):
        sample = self.sample_for(review)
        issue = {"issue_id": "i1", "object": "订单服务" if sample.get("check") else "正装",
                 "summary": sample["topic"], "topic": sample["topic"], "attitude": "negative",
                 "evidence": sample["evidence"], "stage": "main", "user_claim": "",
                 "request": "", "progress": "", "uncertainty": sample.get("check", "")}
        checks = []
        if sample.get("check"):
            checks.append({"check_id": "c1", "issue_id": "i1", "kind": "fact",
                           "evidence": sample["evidence"], "stage": "main",
                           "missing": sample["check"], "action": sample["action"],
                           "impact": "避免把尚未核实的情况写成确定事实"})
        analysis = {"review_id": review["review_id"], "summary": sample["topic"],
                    "handling_hint": sample["action"], "issues": [issue], "checks": checks,
                    "actions": [{"issue_id": "i1", "title": "处理反馈", "detail": sample["action"]}],
                    "reply_recommendation": sample["reply"]}
        return {"analysis": analysis, "returned_model": "synthetic-demo"}

    def generate_replies(self, records):
        return {record["review_id"]: self.sample_for(record)["reply"] for record in records}, None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8462)
    args = parser.parse_args()
    os.environ["REVIEW_DATA_DIR"] = str(Path(__file__).parent / "data" / "portfolio-demo")
    from app import create_app
    uvicorn.run(create_app(runner=DemoRunner()), host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
