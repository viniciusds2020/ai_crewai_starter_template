"""Multi-domain chunking, traceable retrieval and safe structured snapshots."""
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
from pydantic import ValidationError

from crewai_starter.chunking import build_chunks
from crewai_starter.knowledge import retrieve_knowledge
from crewai_starter.schemas import Article
from crewai_starter.settings import ConfigurationError
from crewai_starter import flow, service


class DomainTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = patch.dict(os.environ, {"STARTER_STATE_DIR": "", "STARTER_RETRIEVAL_MODE": "bm25"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def write(self, name, content):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding="utf-8")
        return file

    def test_legal_hierarchy_and_exact_article(self):
        self.write("legal/law.md", "# Lei fictícia\nCAPÍTULO I — regras\nArt. 5º autorização\n§ 1º documento\nArt. 50. autorização autorização autorização")
        chunks = build_chunks(self.root)
        self.assertTrue(any("CAPÍTULO I" in c.section and "Art. 5º" in c.section and "§ 1º" in c.section for c in chunks))
        results = retrieve_knowledge("Art. 5º autorização", self.root, profile="legal")
        self.assertIn("Art. 5º", results[0].section)
        self.assertNotIn("Art. 50", results[0].section)

    def test_technical_section_and_profile_filter(self):
        self.write("technical/manual.md", "# Manual\n## 2. Erro E104\nReinicie o serviço de teste.")
        self.write("legal/law.md", "Art. 1º Erro E104")
        hits = retrieve_knowledge("E104", self.root, profile="technical")
        self.assertEqual(len(hits), 1)
        self.assertIn("Erro E104", hits[0].section)
        self.assertEqual(hits[0].profile, "technical")
        self.assertEqual(retrieve_knowledge("E104", self.root, profile="petition"), [])

    def test_petition_sections(self):
        self.write("petition/model.txt", "DOS FATOS\n[descrever]\nDO DIREITO\n[fundamentar]\nDOS PEDIDOS\n[requerer]")
        chunks = build_chunks(self.root)
        self.assertEqual([c.section for c in chunks], ["DOS FATOS", "DO DIREITO", "DOS PEDIDOS"])

    def test_structured_csv_jsonl_and_sqlite(self):
        self.write("structured/data.csv", "sku,qty\nA104,12\nB2,3\n")
        self.write("structured/data.jsonl", json.dumps({"sku": "Z99", "qty": 4}))
        dbpath = self.root / "structured" / "db.sqlite"
        with sqlite3.connect(dbpath) as db:
            db.execute("CREATE TABLE inventory (sku TEXT, qty INTEGER)")
            db.execute("INSERT INTO inventory VALUES ('C88', 9)")
            db.execute("CREATE VIEW ignored AS SELECT * FROM inventory")
        before = dbpath.read_bytes()
        chunks = build_chunks(self.root)
        self.assertEqual(len(chunks), 4)
        self.assertEqual(dbpath.read_bytes(), before)
        hit = retrieve_knowledge("C88", self.root, profile="structured")[0]
        self.assertIn("inventory", hit.locator)
        self.assertIn('"qty": 9', hit.excerpt)

    def test_social_platforms_kept_separate_and_atomic(self):
        for platform in ("linkedin", "instagram", "facebook", "x"):
            self.write(f"{platform}/posts.jsonl", json.dumps({"text": "IA #agentes", "id": platform}) + "\n" + json.dumps({"text": "outro post", "id": "2"}))
        chunks = build_chunks(self.root)
        self.assertEqual(len(chunks), 8)
        self.assertEqual({c.profile for c in chunks}, {"linkedin", "instagram", "facebook", "x"})
        hits = retrieve_knowledge("agentes", self.root, profile="instagram")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].profile, "instagram")

    def test_overview_covers_separated_sections_without_query_match(self):
        self.write("long_document/report.md", "\n".join(f"## Section {i}\nContent {i}" for i in range(12)))
        hits = retrieve_knowledge("unrelated", self.root, profile="long_document", strategy="overview", limit=4)
        self.assertEqual(len(hits), 4)
        self.assertIn("Section 0", hits[0].section)
        self.assertIn("Section 11", hits[-1].section)
        self.assertTrue(all(h.score == 0 for h in hits))

    def test_extractive_summary_covers_sections_and_uses_original_text(self):
        self.write("long_document/report.md", "\n".join(
            f"## Section {i}\nOriginal section {i} states a distinct substantive finding." for i in range(12)))
        chunks = {c.chunk_id: c for c in build_chunks(self.root)}
        hits = retrieve_knowledge("summary", self.root, profile="long_document", strategy="summary", limit=20)
        self.assertEqual(len(hits), 12)
        self.assertTrue(all(hit.excerpt in chunks[hit.chunk_id].excerpt for hit in hits))
        self.assertTrue(all(len(hit.excerpt) <= 500 for hit in hits))

    def test_docx_styles_and_table(self):
        path = self.root / "technical" / "manual.docx"
        path.parent.mkdir()
        doc = Document()
        doc.add_heading("Installation", 1)
        doc.add_paragraph("Configure E222.")
        doc.add_table(rows=1, cols=2).rows[0].cells[0].text = "Table data"
        doc.save(path)
        hit = retrieve_knowledge("E222", self.root, profile="technical")[0]
        self.assertIn("Installation", hit.section)
        self.assertIn("Table data", hit.excerpt)

    def test_pdf_real_text_and_page_locator(self):
        path = self.root / "legal" / "law.pdf"
        path.parent.mkdir()
        writer = PdfWriter()
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 50 700 Td (Art. 5. authorization) Tj ET")
        page[NameObject("/Contents")] = writer._add_object(stream)
        writer.write(path)
        hit = retrieve_knowledge("authorization", self.root, profile="legal")[0]
        self.assertIn("page 1", hit.locator)
        self.assertIn("authorization", hit.excerpt)

    def test_hybrid_finds_semantic_and_exact(self):
        self.write("technical/manual.md", "## E104\nnetwork timeout")
        self.write("technical/other.md", "automobile")
        with patch.dict(os.environ, {"STARTER_RETRIEVAL_MODE": "hybrid"}), patch("crewai_starter.embeddings.OllamaEmbeddings.encode") as encode:
            encode.side_effect = lambda texts: [[0.0, 1.0] if "network" in t else [1.0, 0.0] for t in texts]
            hits = retrieve_knowledge("E104 car", self.root, profile="technical")
        self.assertEqual({h.document for h in hits}, {"technical/manual.md", "technical/other.md"})

    def test_malformed_rows_and_symlink_rejected(self):
        self.write("structured/data.csv", "a,b\n1,2,3\n")
        with self.assertRaises(ConfigurationError):
            build_chunks(self.root)
        (self.root / "structured/data.csv").unlink()
        self.write("generic/a.md", "safe")
        (self.root / "legal").symlink_to(self.root / "generic", target_is_directory=True)
        self.assertEqual([c.profile for c in build_chunks(self.root)], ["generic"])

    @patch("crewai_starter.flow.run_article")
    def test_flow_corrects_fabricated_locator(self, run):
        self.write("legal/law.md", "Art. 5. autorização")
        hit = retrieve_knowledge("autorização", self.root)[0]
        run.return_value = Article(title="A", content="B", knowledge_sources=[{"document": hit.document,
            "chunk_id": hit.chunk_id, "locator": "fake", "profile": "linkedin"}])
        with patch.dict(os.environ, {"STARTER_KNOWLEDGE_DIR": str(self.root)}):
            result = flow.run_article_flow("autorização", use_knowledge=True, knowledge_profile="legal", require_sources=True)
        self.assertEqual(result.knowledge_sources[0].locator, hit.locator)
        self.assertEqual(result.knowledge_sources[0].profile, "legal")

    def test_contract_rejects_path_and_requires_knowledge(self):
        for payload in ({"topic": "a", "knowledge_profile": "legal"},
                        {"topic": "a", "use_knowledge": True, "knowledge_profile": "../../secret"}):
            with self.assertRaises(ValidationError):
                service.ArticleRequest.model_validate(payload)
