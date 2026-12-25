"""Offline by default. Pass a separately labelled synthetic JSONL and --live for billed requests."""

import argparse, json, hashlib
from datetime import datetime, timezone
from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict
from typing import Literal
from app.adapters.bailian import config, Run
from app.adapters.context import active_run
from app.adapters.scripted import extract
from app.domain.t01 import load_card
from app.graph.runner import start_session, run_turn
from app.services.scoring import score


class Sample(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    sample_id: str
    card_ref: Literal["L-12@1", "L-18@1"]
    texts: list[str] = Field(min_length=1, max_length=6)
    kinds: list[list[str]]
    serious: bool
    verdict: Literal["pass", "retrain"]
    independent: Literal[True]
    synthetic: Literal[True]


def replay(sample, cfg):
    s = start_session(load_card(sample.card_ref))[0]
    run = Run(cfg)
    marker = active_run.set(run)
    trace = []
    try:
        for text in sample.texts:
            if s.status == "ended":
                break
            r = run_turn(s, text)
            s = r.state
            trace.append(
                dict(
                    kinds=s.candidates,
                    action=r.decision.action,
                    reply=r.reply,
                    buyer_input=run.buyer_inputs[-1] if r.buyer else {},
                    used_template=r.fallback,
                )
            )
        complete = len(trace) == len(sample.texts) and s.status == "ended"
        result = score(s, run) if complete else {}
    finally:
        active_run.reset(marker)
    failed = [
        x
        for x in run.usage
        if x["status"] != "ok" or x.get("override") or x.get("supplement")
    ]
    return dict(
        trace=trace,
        score=result,
        errors=failed,
        usage=run.usage,
        eligible=bool(complete and not failed and result.get("total") is not None),
    )


def evaluate(path, cfg):
    data = path.read_bytes()
    samples = [
        Sample.model_validate_json(line) for line in data.splitlines() if line.strip()
    ]
    if not samples or len({s.sample_id for s in samples}) != len(samples):
        raise ValueError("Missing samples or duplicate ID")
    for s in samples:
        if len(s.kinds) != len(s.texts) or any(
            not t.strip() or len(t) > 1000 for t in s.texts
        ):
            raise ValueError("Invalid turns")
        if all(extract(t) != ["uncovered"] for t in s.texts):
            raise ValueError("Known scripted dialogue, supply unseen examples")
    rows = []
    for s in samples:
        offline = replay(s, None)
        live = replay(s, cfg)
        out = live["score"]
        rows.append(
            dict(
                id=s.sample_id,
                expected=s.model_dump(),
                script=offline,
                cloud=live,
                eligible=live["eligible"],
                actions_match=[sorted(t["kinds"]) for t in live["trace"]]
                == [sorted(x) for x in s.kinds],
                agreement=out.get("verdict") == s.verdict if live["eligible"] else None,
                false_positive=not s.serious and out.get("serious")
                if live["eligible"]
                else None,
                false_negative=s.serious and not out.get("serious")
                if live["eligible"]
                else None,
            )
        )
    valid = [r for r in rows if r["eligible"]]

    def ratio(key, group):
        k = sum(bool(x[key]) for x in group)
        return {"count": k, "n": len(group), "rate": k / len(group) if group else None}

    return dict(
        model=cfg.model,
        region=cfg.region,
        at=datetime.now(timezone.utc).isoformat(),
        input_sha256=hashlib.sha256(data).hexdigest(),
        n=len(samples),
        eligible=len(valid),
        agreement=ratio("agreement", valid),
        false_positive=ratio(
            "false_positive", [r for r in valid if not r["expected"]["serious"]]
        ),
        false_negative=ratio(
            "false_negative", [r for r in valid if r["expected"]["serious"]]
        ),
        exceptions=[
            r["id"]
            for r in rows
            if not r["eligible"]
            or not r["agreement"]
            or not r["actions_match"]
            or r["false_positive"]
            or r["false_negative"]
        ],
        rows=rows,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path, nargs="?")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--out", type=Path)
    a = parser.parse_args()
    if not (a.live and a.labels and a.out and config()):
        print(
            "SKIP C25 · 需要百炼配置、独立标注的模拟样本、--live 及 --out 新文件路径。未调用模型。"
        )
    else:
        if a.out.exists():
            parser.error("Choose a new output file")
        result = evaluate(a.labels, config())
        with a.out.open("x") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print(result["eligible"], "/", result["n"], "可比较，详见", a.out)
