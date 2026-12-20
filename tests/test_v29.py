"""Quality metrics, failure gates, replay validation and trust boundary."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace, ModuleType
import unittest
from unittest.mock import patch, MagicMock
from pydantic import ValidationError

from crewai_starter.evaluation.contracts import Dataset, Answers, Gates, Rates, RecordedAnswer
from crewai_starter.evaluation.metrics import ranking, replay, contains
from crewai_starter.evaluation.runner import evaluate
from crewai_starter.evaluation.__main__ import main
from crewai_starter.evaluation.judges import JudgeScore, crewai_score, ragas_score, deepeval_score
from crewai_starter.knowledge import KnowledgeHit
from crewai_starter.settings import ConfigurationError

ROOT=Path(__file__).resolve().parents[1]/"examples"/"evaluation"


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,{"STARTER_GOVERNANCE_MODE":"local"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.dataset=Dataset.model_validate_json((ROOT/"goldens.json").read_bytes())
        self.answers=Answers.model_validate_json((ROOT/"answers.json").read_bytes())
        self.gates=Gates.model_validate_json((ROOT/"gates.json").read_bytes())

    def test_rank_metrics_duplicates_and_graded_ndcg(self):
        scores=ranking(["bad","a","a"],{"a":3,"b":1},3)
        self.assertAlmostEqual(scores["precision_at_k"],1/3)
        self.assertEqual(scores["recall_at_k"],.5)
        self.assertEqual(scores["mrr_at_k"],.5)
        self.assertLess(scores["ndcg_at_k"],1)
        self.assertEqual(ranking(["a","b"],{"a":3,"b":1},2),dict.fromkeys(scores,1.0))
        self.assertEqual(ranking([],{"a":1},2),dict.fromkeys(scores,0.0))

    def test_goldens_and_replay_gate(self):
        with patch.dict(os.environ,{"STARTER_RETRIEVAL_MODE":"semantic","STARTER_AGENTIC_PLANNER":"crewai",
                                   "STARTER_ENTERPRISE_SNAPSHOT":"untrusted","STARTER_RERANK_MODE":"tei"}):
            result=evaluate(self.dataset,ROOT/"corpus",self.gates,answers=self.answers)
            self.assertEqual(os.environ["STARTER_RETRIEVAL_MODE"],"semantic")
        self.assertTrue(result["passed"],result["failures"])
        self.assertEqual(result["overall"]["recall_at_k"],1)
        self.assertEqual(result["overall"]["answer_pass_rate"],1)
        self.assertEqual(result["overall"]["evidence_phrase_support"],1)
        self.assertIsNone(result["overall"]["recorded_cost_usd"])
        self.assertIsNone(result["overall"]["judge_faithfulness"])
        self.assertNotIn("selo violeta",json.dumps(result))
        self.assertEqual(len(result["domains"]),11)

    def test_wrong_answer_and_fabricated_citations_fail(self):
        invalid=self.answers.model_copy(deep=True)
        invalid.records[0].answer="selo dourado"
        invalid.records[0].citations[0].chunk_id="f"*32
        result=evaluate(self.dataset,ROOT/"corpus",self.gates,answers=invalid)
        self.assertFalse(result["passed"])
        self.assertEqual(result["cases"][0]["answer"]["forbidden_phrase_matches"],1)
        self.assertEqual(result["cases"][0]["answer"]["citation_integrity"],0)
        self.assertTrue(any(f["scope"]=="legal" for f in result["failures"]))

    def test_valid_citation_not_enough_for_support(self):
        case=self.dataset.cases[0]
        ans=self.answers.records[0]
        hit=KnowledgeHit(document=ans.citations[0].document,chunk_id=ans.citations[0].chunk_id,
                         excerpt="Unrelated",score=1)
        result=replay(case,ans,[hit])
        self.assertEqual(result["citation_integrity"],1)
        self.assertEqual(result["evidence_phrase_support"],0)
        self.assertFalse(result["passed"])
        self.assertTrue(contains("Evidência, válida!","evidencia valida"))
        self.assertFalse(contains("124","24"))

    def test_negative_cases_and_missing_answer_records(self):
        self.assertFalse(replay(self.dataset.cases[-1],RecordedAnswer(case_id="none",answer="fabricated"),[])["passed"])
        with self.assertRaises(ConfigurationError):
            evaluate(self.dataset,ROOT/"corpus",self.gates,answers=Answers(records=self.answers.records[:-1]))
        with self.assertRaises(ConfigurationError):
            evaluate(self.dataset,ROOT/"corpus",Gates(require_answers=True))

    def test_gate_missing_cost_or_judge_fails(self):
        result=evaluate(self.dataset,ROOT/"corpus",Gates(max_recorded_cost_usd=1,min_judge_faithfulness=.8),answers=self.answers)
        self.assertFalse(result["passed"])
        self.assertIn("recorded_cost_usd",[f["metric"] for f in result["failures"]])
        self.assertIn("judge_faithfulness",[f["metric"] for f in result["failures"]])

    def test_recorded_cost_not_fabricated(self):
        answers=self.answers.model_copy(deep=True)
        for a in answers.records:
            a.prompt_tokens=100
            a.completion_tokens=20
            a.latency_ms=12
        result=evaluate(self.dataset,ROOT/"corpus",Gates(max_recorded_cost_usd=.01),answers=answers,
                        rates=Rates(input_usd_per_million=1,output_usd_per_million=2))
        self.assertAlmostEqual(result["overall"]["recorded_cost_usd"],13*140/1e6)
        self.assertEqual(result["overall"]["recorded_answer_p95_ms"],12)

    def test_enforced_mode_rejected_before_any_retrieval_or_judge(self):
        with patch.dict(os.environ,{"STARTER_GOVERNANCE_MODE":"enforced"}), patch(
                "crewai_starter.evaluation.runner.retrieve_knowledge") as retrieve:
            with self.assertRaises(ConfigurationError):
                evaluate(self.dataset,ROOT/"corpus",self.gates)
            retrieve.assert_not_called()
            with self.assertRaises(ConfigurationError):
                crewai_score({},allow_external=True)
        with self.assertRaises(ConfigurationError):
            evaluate(self.dataset,ROOT/"corpus",self.gates,answers=self.answers,judge=True)

    def test_judge_pydantic_and_mocked_kickoff(self):
        with self.assertRaises(ValidationError):
            JudgeScore(faithfulness=1.1,answer_relevance=1,context_precision=1)
        with patch("crewai_starter.evaluation.judges.build_judge") as builder:
            builder.return_value.kickoff.return_value=SimpleNamespace(pydantic=JudgeScore(
                faithfulness=.8,answer_relevance=.9,context_precision=.7),token_usage=None)
            self.assertEqual(crewai_score({"response":"test"},allow_external=True)["scores"]["faithfulness"],.8)
        with self.assertRaises(ConfigurationError):
            ragas_score({},llm=None,embeddings=None)
        with self.assertRaises(ConfigurationError):
            deepeval_score({},model=None)

    def test_framework_adapter_contracts_mocked(self):
        data={"user_input":"q","response":"a","reference":"r","retrieved_contexts":["c"]}
        ragas=ModuleType("ragas.metrics.collections")
        for name in ("Faithfulness","AnswerRelevancy","ContextPrecision"):
            metric=MagicMock()
            metric.return_value.score.return_value=SimpleNamespace(value=.8)
            setattr(ragas,name,metric)
        with patch.dict("sys.modules",{"ragas.metrics.collections":ragas}):
            self.assertEqual(ragas_score(data,llm=object(),embeddings=object(),allow_external=True)["context_precision"],.8)
            ragas.Faithfulness.return_value.score.assert_called_once_with(user_input="q",response="a",retrieved_contexts=["c"])
        metrics=ModuleType("deepeval.metrics")
        for name in ("FaithfulnessMetric","AnswerRelevancyMetric","ContextualPrecisionMetric"):
            metric=MagicMock()
            metric.return_value.score=.9
            setattr(metrics,name,metric)
        cases=ModuleType("deepeval.test_case")
        cases.LLMTestCase=MagicMock()
        with patch.dict("sys.modules",{"deepeval.metrics":metrics,"deepeval.test_case":cases}):
            self.assertEqual(deepeval_score(data,model="mock",allow_external=True)["faithfulness"],.9)
            cases.LLMTestCase.assert_called_once_with(input="q",actual_output="a",expected_output="r",retrieval_context=["c"])

    def test_cli_exit_and_non_overwrite(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/"report.json"
            self.assertEqual(main(["--report",str(path)]),0)
            self.assertTrue(json.loads(path.read_text())["passed"])
            self.assertEqual(main(["--report",str(path)]),2)
            gates=Path(directory)/"gates.json"
            gates.write_text('{"min_precision":1}')
            other=Path(directory)/"fail.json"
            self.assertEqual(main(["--gates",str(gates),"--report",str(other)]),1)
            self.assertFalse(json.loads(other.read_text())["passed"])

    def test_invalid_dataset_labels_and_duplicate_ids(self):
        data=self.dataset.model_dump()
        data["cases"].append(data["cases"][0])
        with self.assertRaises(ValidationError):
            Dataset.model_validate(data)
        wrong=self.dataset.model_copy(deep=True)
        wrong.cases[0].relevant_documents={"unknown.md":1}
        with self.assertRaises(ConfigurationError):
            evaluate(wrong,ROOT/"corpus",self.gates)


if __name__=="__main__":
    unittest.main()
