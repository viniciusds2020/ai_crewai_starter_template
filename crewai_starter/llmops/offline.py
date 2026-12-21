"""Offline recorded comparison and intentionally curated SFT data preparation."""
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import tempfile
from typing import Annotated, Literal
import unicodedata
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .budget import Profile
from ..evaluation.contracts import Dataset, Answers, Gates, Rates
from ..evaluation.runner import evaluate
from ..evaluation.metrics import percentile
from ..governance.policy import enabled
from ..settings import ConfigurationError

MAX_BYTES=4_000_000
ID=Annotated[str,Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


def local_only():
    if enabled():
        raise ConfigurationError("Offline tools require a separate local trust domain.")


def read_model(path, model):
    path=Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("Invalid input.")
    with path.open("rb") as f:
        raw=f.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError("Input exceeds size limit.")
    return model.model_validate_json(raw)


class ComparisonGate(BaseModel):
    model_config=ConfigDict(extra="forbid",frozen=True)
    min_answer_pass_rate: float=Field(default=1,ge=0,le=1,allow_inf_nan=False)
    max_quality_drop: float=Field(default=0,ge=0,le=1,allow_inf_nan=False)
    max_candidate_cost_ratio: float=Field(default=1,gt=0,le=10,allow_inf_nan=False)
    max_candidate_latency_ratio: float=Field(default=1.5,gt=0,le=10,allow_inf_nan=False)


def compare(dataset: Dataset, corpus: Path, gates: Gates, baseline: Answers, candidate: Answers,
            baseline_profile: Profile, candidate_profile: Profile, thresholds: ComparisonGate):
    local_only()
    # Existing deterministic citation, evidence, abstention and domain gates.
    # No answer generation or judge calls: the records are supplied by operator.
    gates=gates.model_copy(update={"require_answers":True})
    reports=[evaluate(dataset,corpus,gates,answers=a,rates=Rates(
        input_usd_per_million=p.input_micro_usd_per_mtok/1e6,
        output_usd_per_million=p.output_micro_usd_per_mtok/1e6))
        for a,p in ((baseline,baseline_profile),(candidate,candidate_profile))]
    if reports[0]["dataset_sha256"]!=reports[1]["dataset_sha256"] or reports[0]["corpus_sha256"]!=reports[1]["corpus_sha256"]:
        raise ValueError("Benchmark evidence changed.")
    summaries=[]
    for report,answers,profile in zip(reports,(baseline,candidate),(baseline_profile,candidate_profile)):
        records=answers.records
        if any(a.prompt_tokens is None or a.completion_tokens is None or a.latency_ms is None or a.latency_ms<=0 for a in records):
            raise ValueError("All recorded cases need token counts and positive latency.")
        summaries.append({"route":profile.route,"artifact_revision":profile.artifact_revision,
                          "profile_sha256":profile.fingerprint,"answer_sha256":report["answers_sha256"],
                          "quality_passed":report["passed"],"answer_pass_rate":report["overall"]["answer_pass_rate"],
                          "recorded_p95_ms":percentile([a.latency_ms for a in records],.95),
                          "estimated_micro_usd":sum(profile.estimate(a.prompt_tokens,a.completion_tokens) for a in records)})
    old,new=summaries
    failures=[]
    if not old["quality_passed"]:
        failures.append("baseline_quality")
    if not new["quality_passed"] or new["answer_pass_rate"]<thresholds.min_answer_pass_rate:
        failures.append("candidate_quality")
    if old["answer_pass_rate"]-new["answer_pass_rate"]>thresholds.max_quality_drop:
        failures.append("quality_regression")
    if new["estimated_micro_usd"]>old["estimated_micro_usd"]*thresholds.max_candidate_cost_ratio:
        failures.append("estimated_cost")
    if new["recorded_p95_ms"]>old["recorded_p95_ms"]*thresholds.max_candidate_latency_ratio:
        failures.append("recorded_latency")
    return {"schema_version":1,"dataset_sha256":reports[0]["dataset_sha256"],"corpus_sha256":reports[0]["corpus_sha256"],
            "cases":len(dataset.cases),"baseline":old,"candidate":new,"thresholds":thresholds.model_dump(),
            "failures":failures,"passed":not failures,"mode":"offline_recorded_comparison"}


class TrainingRecord(BaseModel):
    model_config=ConfigDict(extra="forbid",frozen=True,str_strip_whitespace=True)
    id: ID
    group: ID
    provenance: Literal["synthetic","public_licensed"]
    approved_for_training: bool=Field(strict=True)
    license: str=Field(min_length=1,max_length=120)
    instruction: str=Field(min_length=1,max_length=4000)
    answer: str=Field(min_length=1,max_length=8000)


class TrainingDataset(BaseModel):
    model_config=ConfigDict(extra="forbid",frozen=True)
    version: Literal[1]=1
    records: list[TrainingRecord]=Field(min_length=4,max_length=1000)

    @model_validator(mode="after")
    def validate_records(self):
        if len({r.id for r in self.records})!=len(self.records) or len({r.group for r in self.records})<2:
            raise ValueError("Unique IDs and multiple groups required.")
        normalized=lambda s:" ".join(unicodedata.normalize("NFKC",s).casefold().split())
        keys=[normalized(r.instruction) for r in self.records]
        if len(set(keys))!=len(keys):
            raise ValueError("Duplicate instruction.")
        # Conservative guard only: never claim this is complete PII/DLP.
        for r in self.records:
            if not r.approved_for_training:
                raise ValueError("Explicit training approval required.")
            combined=r.instruction+"\n"+r.answer
            if re.search(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b|-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:sk-|ghp_|gho_|AIza)[A-Za-z0-9_-]{12,}|\b\d{3}\.\d{3}\.\d{3}-\d{2}\b",combined):
                raise ValueError("Potential sensitive material; inspect curated dataset.")
        return self


def prepare(dataset: TrainingDataset, destination: Path, *, validation_percent=25, seed=42):
    local_only()
    if not 10<=validation_percent<=50 or not 0<=seed<=2**31-1:
        raise ValueError("Invalid split settings.")
    dest=Path(destination).absolute()
    from ..ops import private
    private(dest.parent,directory=True)
    if dest.exists() or dest.is_symlink():
        raise ValueError("Output directory exists.")
    groups=sorted({r.group for r in dataset.records},key=lambda v:(sha256(f"{seed}:{v}".encode()).hexdigest(),v))
    n=max(1,min(len(groups)-1,(len(groups)*validation_percent+50)//100))
    validation=set(groups[:n])
    stage=Path(tempfile.mkdtemp(prefix=".training-",dir=dest.parent))
    try:
        manifest={"schema_version":1,"source_sha256":sha256(dataset.model_dump_json().encode()).hexdigest(),
                  "seed":seed,"requested_validation_percent":validation_percent,"files":{}}
        for name,is_val in [("train.jsonl",False),("validation.jsonl",True)]:
            records=[r for r in sorted(dataset.records,key=lambda r:r.id) if (r.group in validation)==is_val]
            output=stage/name
            output.touch(mode=0o600,exist_ok=False)
            with output.open("w",encoding="utf-8") as f:
                for r in records:
                    f.write(json.dumps({"messages":[{"role":"user","content":r.instruction},
                      {"role":"assistant","content":r.answer}]},ensure_ascii=False)+"\n")
            manifest["files"][name]={"records":len(records),"groups":len({r.group for r in records}),
                                      "sha256":sha256(output.read_bytes()).hexdigest()}
        m=stage/"manifest.json";m.touch(mode=0o600,exist_ok=False)
        m.write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
        if dest.exists() or dest.is_symlink():
            raise ValueError("Output directory exists.")
        stage.rename(dest)
        return manifest
    finally:
        if stage.exists():
            shutil.rmtree(stage)
