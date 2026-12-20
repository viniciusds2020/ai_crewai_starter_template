"""Run goldens and quality gates; exit 0=pass, 1=regression, 2=invalid run."""
import argparse
import json
from pathlib import Path
import sys
from pydantic import ValidationError
from .contracts import Dataset, Answers, Gates, Rates
from .runner import evaluate
from ..settings import ConfigurationError

DEFAULT = Path(__file__).resolve().parents[2]/"examples"/"evaluation"


def load(path, contract):
    if path.stat().st_size > 4_000_000:
        raise ValueError("Evaluation input too large.")
    return contract.model_validate_json(path.read_bytes())


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset",type=Path,default=DEFAULT/"goldens.json")
    parser.add_argument("--corpus",type=Path,default=DEFAULT/"corpus")
    parser.add_argument("--gates",type=Path,default=DEFAULT/"gates.json")
    parser.add_argument("--answers",type=Path)
    parser.add_argument("--rates",type=Path)
    parser.add_argument("--judge",choices=["none","crewai"],default="none")
    parser.add_argument("--allow-external",action="store_true")
    parser.add_argument("--report",type=Path)
    args=parser.parse_args(argv)
    try:
        report=evaluate(load(args.dataset,Dataset),args.corpus,load(args.gates,Gates),
                        answers=load(args.answers,Answers) if args.answers else None,
                        rates=load(args.rates,Rates) if args.rates else None,
                        judge=args.judge=="crewai",allow_external=args.allow_external)
        output=json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+"\n"
        if args.report:
            with args.report.open("x",encoding="utf-8") as file:
                file.write(output)
        else:
            print(output,end="")
        print(f"Quality gates: {'PASS' if report['passed'] else 'FAIL'}",file=sys.stderr)
        return 0 if report["passed"] else 1
    except (ConfigurationError,ValidationError,ValueError,OSError):
        print("Evaluation configuration or input failed. Check dataset, corpus, gates, answers and local settings.",file=sys.stderr)
        return 2
    except Exception:
        print("Evaluation execution failed; check dependencies and provider settings.",file=sys.stderr)
        return 2


if __name__=="__main__":
    raise SystemExit(main())
