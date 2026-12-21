"""Offline, no-inference model comparison and curated dataset export."""
import argparse
import os
import json
from pathlib import Path

from .offline import read_model, compare, prepare, ComparisonGate, TrainingDataset
from .budget import Profile
from ..evaluation.contracts import Dataset, Answers, Gates


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    c=sub.add_parser("compare")
    for arg in ("dataset","corpus","gates","baseline-answers","candidate-answers","baseline-profile","candidate-profile","thresholds"):
        c.add_argument("--"+arg,required=True,type=Path)
    c.add_argument("--report",type=Path)
    d=sub.add_parser("prepare")
    d.add_argument("--dataset",type=Path,required=True)
    d.add_argument("--destination",type=Path,required=True)
    d.add_argument("--validation-percent",type=int,default=25)
    d.add_argument("--seed",type=int,default=42)
    d.add_argument("--curation-confirmed",action="store_true",required=True)
    a=p.parse_args(argv)
    try:
        if a.command=="prepare":
            result=prepare(read_model(a.dataset,TrainingDataset),a.destination,validation_percent=a.validation_percent,seed=a.seed)
            print(json.dumps(result,indent=2))
            return 0
        result=compare(read_model(a.dataset,Dataset),a.corpus,read_model(a.gates,Gates),
                      read_model(a.baseline_answers,Answers),read_model(a.candidate_answers,Answers),
                      read_model(a.baseline_profile,Profile),read_model(a.candidate_profile,Profile),
                      read_model(a.thresholds,ComparisonGate))
        out=json.dumps(result,indent=2,allow_nan=False)+"\n"
        if a.report:
            fd=os.open(a.report,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,"w") as f:
                f.write(out)
        else:
            print(out,end="")
        return 0 if result["passed"] else 1
    except Exception:
        print("LLMOps input, configuration or execution failed.")
        return 2


if __name__=="__main__":
    raise SystemExit(main())
