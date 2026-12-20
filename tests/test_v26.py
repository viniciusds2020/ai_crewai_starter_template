import json
import importlib.util
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx
import yaml
from fastapi.testclient import TestClient
try:
    from PIL import Image,ImageDraw,ImageFont
except ImportError:
    Image=ImageDraw=ImageFont=None
from pypdf import PdfWriter
from pypdf.generic import NameObject,DictionaryObject,DecodedStreamObject

from crewai_starter.api import create_app
from crewai_starter.chunking import Chunk,build_chunks
from crewai_starter.graph.index import GraphIndex
from crewai_starter.graph.service import GraphRequest,query_graph
from crewai_starter.knowledge import retrieve_knowledge,KnowledgeCitation,verified_citations
from crewai_starter.multimodal.snapshot import sync,status,load_documents
from crewai_starter.settings import ConfigurationError

FONT="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

class MultimodalTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.config=self.root/"config.yaml"
        self.out=self.root/"state"/"media.json"
        self.env=patch.dict(os.environ,{
            "STARTER_KNOWLEDGE_DIR":str(self.root/"missing"),
            "STARTER_MULTIMODAL_SNAPSHOT":str(self.out),"STARTER_MULTIMODAL_MAX_AGE_SECONDS":"86400",
            "STARTER_ENTERPRISE_SNAPSHOT":"","STARTER_STATE_DIR":str(self.root/"state"),
            "STARTER_RETRIEVAL_MODE":"lexical","STARTER_CHUNKING_MODE":"fixed",
            "STARTER_PARENT_CHILD":"true","STARTER_RERANK_MODE":"none","STARTER_ROUTER_MODE":"rules",
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def write(self,docs):
        self.config.write_text(yaml.safe_dump({"documents":docs}))

    def image(self,path="diagram.png"):
        img=Image.new("RGB",(1400,600),"white")
        font=ImageFont.truetype(FONT,72) if Path(FONT).is_file() else ImageFont.load_default(size=72)
        draw=ImageDraw.Draw(img)
        draw.text((100,100),"QUEUE SATURATION",fill="black",font=font)
        draw.text((100,220),"NOTIFY OWNER",fill="black",font=font)
        img.save(self.root/path)

    def csv(self):
        (self.root/"data.csv").write_text("incident,component,status\nDEMO-101,Queue consumer,Resolved\n")
        self.write([{"alias":"data","file":"data.csv","profile":"table"}])

    def test_csv_atomic_rows_and_verified_citation(self):
        self.csv()
        snap=sync(self.config,self.out)
        self.assertEqual(len(snap.documents[0].units),2)
        self.assertEqual(status().modalities,{"table":2})
        hits=retrieve_knowledge("Queue consumer",profile="table")
        self.assertEqual(hits[0].media.row,2)
        self.assertEqual(hits[0].media.sheet,"CSV")
        self.assertIn("header_context",hits[0].excerpt)
        self.assertIsNone(hits[0].matched_chunk_id)
        ref=KnowledgeCitation(document=hits[0].document,chunk_id=hits[0].chunk_id)
        self.assertEqual(verified_citations([ref],hits)[0].media,hits[0].media)
        import duckdb
        with duckdb.connect(str(self.root/"state"/"knowledge.duckdb")) as db:
            metadata=db.execute("SELECT media_json FROM chunks WHERE media_json IS NOT NULL").fetchall()
        self.assertTrue(any(json.loads(row[0])["row"]==2 for row in metadata))
        graph=query_graph(GraphRequest(topic="DEMO-101",profile="table"))
        self.assertEqual(graph.evidence[0].media.row,2)

    def test_xlsx_and_docx_real_tables(self):
        from openpyxl import Workbook
        from docx import Document
        book=Workbook()
        book.active.title="Incidents"
        book.active.append(["ID","Priority"])
        book.active.append(["DEMO-12","=1+2"])
        book.save(self.root/"data.xlsx")
        doc=Document()
        table=doc.add_table(rows=2,cols=2)
        table.cell(0,0).text="ID"
        table.cell(0,1).text="Status"
        table.cell(1,0).text="DEMO-13"
        table.cell(1,1).text="Open"
        doc.save(self.root/"table.docx")
        self.write([{"alias":"spread","file":"data.xlsx","profile":"table"},
                    {"alias":"word","file":"table.docx","profile":"table"}])
        snapshot=sync(self.config,self.out)
        a,b=snapshot.documents
        self.assertIn("=1+2",a.units[1].text)
        self.assertEqual(a.units[1].media.sheet,"Incidents")
        self.assertEqual(b.units[1].media.table,1)
        self.assertIn("Open",b.units[1].text)

    def test_native_pdf_page_provenance(self):
        writer=PdfWriter()
        page=writer.add_blank_page(width=612,height=792)
        font=DictionaryObject({NameObject("/Type"):NameObject("/Font"),NameObject("/Subtype"):NameObject("/Type1"),NameObject("/BaseFont"):NameObject("/Helvetica")})
        page[NameObject("/Resources")]=DictionaryObject({NameObject("/Font"):DictionaryObject({NameObject("/F1"):writer._add_object(font)})})
        stream=DecodedStreamObject()
        stream.set_data(b"BT /F1 20 Tf 50 700 Td (Native PDF maintenance procedure for queue saturation.) Tj ET")
        page[NameObject("/Contents")]=writer._add_object(stream)
        writer.write(self.root/"native.pdf")
        self.write([{"alias":"manual","file":"native.pdf","profile":"technical"}])
        snap=sync(self.config,self.out)
        unit=snap.documents[0].units[0]
        self.assertEqual(unit.media.kind,"native_text")
        self.assertEqual(unit.media.page,1)
        self.assertIn("maintenance",unit.text)

    @unittest.skipUnless(importlib.util.find_spec("pdfplumber") is not None,"pdfplumber optional")
    def test_ruled_pdf_table_native_geometry(self):
        writer=PdfWriter()
        page=writer.add_blank_page(width=612,height=792)
        font=DictionaryObject({NameObject("/Type"):NameObject("/Font"),NameObject("/Subtype"):NameObject("/Type1"),NameObject("/BaseFont"):NameObject("/Helvetica")})
        page[NameObject("/Resources")]=DictionaryObject({NameObject("/Font"):DictionaryObject({NameObject("/F1"):writer._add_object(font)})})
        stream=DecodedStreamObject()
        stream.set_data(b"50 500 m 350 500 l S 50 550 m 350 550 l S 50 600 m 350 600 l S "
                        b"50 500 m 50 600 l S 200 500 m 200 600 l S 350 500 m 350 600 l S "
                        b"BT /F1 12 Tf 65 575 Td (Incident) Tj ET BT /F1 12 Tf 215 575 Td (Status) Tj ET "
                        b"BT /F1 12 Tf 65 525 Td (DEMO-42) Tj ET BT /F1 12 Tf 215 525 Td (Resolved) Tj ET "
                        b"BT /F1 12 Tf 50 650 Td (Synthetic native table example for maintenance system.) Tj ET")
        page[NameObject("/Contents")]=writer._add_object(stream)
        writer.write(self.root/"table.pdf")
        self.write([{"alias":"pdf-table","file":"table.pdf","profile":"table","pdf_tables":True}])
        doc=sync(self.config,self.out).documents[0]
        rows=[u for u in doc.units if u.media.kind=="table"]
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[1].media.page,1)
        self.assertEqual(rows[1].media.table,1)
        self.assertEqual(rows[1].media.row,2)
        self.assertIsNotNone(rows[1].media.pdf_bbox)
        self.assertIn("DEMO-42",rows[1].text)

    @unittest.skipUnless(Image is not None and shutil.which("tesseract"),"Tesseract optional")
    def test_real_ocr_image_bbox(self):
        self.image()
        self.write([{"alias":"diagram","file":"diagram.png","profile":"diagram"}])
        snapshot=sync(self.config,self.out)
        blocks=snapshot.documents[0].units
        self.assertIn("QUEUE SATURATION"," ".join(u.text for u in blocks))
        for unit in blocks:
            self.assertEqual(unit.media.kind,"ocr")
            self.assertEqual(unit.media.image_size,(1400,600))
            self.assertIsNotNone(unit.media.bbox)
            self.assertGreater(unit.media.confidence,0)
        hits=retrieve_knowledge("queue saturation",profile="diagram")
        self.assertEqual(hits[0].media.kind,"ocr")

    @unittest.skipUnless(Image is not None and shutil.which("tesseract") and shutil.which("pdftoppm"),"OCR and Poppler optional")
    def test_real_scanned_pdf_ocr(self):
        self.image()
        with Image.open(self.root/"diagram.png") as image:
            image.save(self.root/"scan.pdf","PDF",resolution=150)
        self.write([{"alias":"scan","file":"scan.pdf","profile":"legal"}])
        units=sync(self.config,self.out).documents[0].units
        self.assertTrue(all(u.media.kind=="ocr" and u.media.page==1 for u in units))
        self.assertIn("QUEUE SATURATION"," ".join(u.text for u in units))

    @unittest.skipUnless(Image is not None,"Pillow optional")
    def test_vision_opt_in_and_graph_not_asserting_generated_relations(self):
        self.image()
        self.write([{"alias":"diagram","file":"diagram.png","profile":"diagram","ocr_mode":"never","vision":True,
                     "caption":"Operator reviewed Queue diagram."}])
        calls=[]
        def handler(request):
            calls.append(request)
            self.assertEqual(request.url.host,"127.0.0.1")
            self.assertEqual(request.url.path,"/api/generate")
            payload=json.loads(request.content)
            self.assertFalse(payload["stream"])
            self.assertTrue(payload["images"][0])
            return httpx.Response(200,json={"response":"KG: service:Queue | calls | database:Unknown","done":True})
        with patch.dict(os.environ,{"STARTER_MULTIMODAL_VISION_MODEL":"synthetic-model",
                                    "STARTER_MULTIMODAL_VISION_URL":"http://127.0.0.1:11434"}):
            snap=sync(self.config,self.out,transport=httpx.MockTransport(handler))
        self.assertEqual(len(calls),1)
        self.assertEqual(status().modalities,{"vision_caption":1,"operator_caption":1})
        self.assertIn("Generated visual description",snap.documents[0].units[0].text)
        self.assertEqual(GraphIndex(build_chunks(self.root/"missing")).relations,set())
        self.assertNotIn('"images"',self.out.read_text())
        with patch.dict(os.environ,{"STARTER_MULTIMODAL_VISION_MODEL":"synthetic-model",
                                    "STARTER_MULTIMODAL_VISION_URL":"https://external.invalid"}):
            with self.assertRaises(ConfigurationError):
                sync(self.config,self.out,transport=httpx.MockTransport(handler))
        self.assertEqual(len(calls),1)

    def test_expiry_missing_and_disabled(self):
        self.assertEqual(status().state,"unavailable")
        with self.assertRaises(ConfigurationError):
            load_documents()
        self.csv()
        snapshot=sync(self.config,self.out)
        snapshot.created_at=datetime.now(timezone.utc)-timedelta(days=2)
        self.out.write_text(snapshot.model_dump_json())
        self.assertEqual(status().state,"expired")
        with self.assertRaises(ConfigurationError):
            retrieve_knowledge("Queue",strategy="graph")
        with patch.dict(os.environ,{"STARTER_MULTIMODAL_SNAPSHOT":""}):
            self.assertEqual(status().state,"disabled")
            self.assertEqual(load_documents(),[])

    def test_failure_preserves_snapshot_and_rejects_traversal(self):
        self.csv()
        sync(self.config,self.out)
        original=self.out.read_bytes()
        self.write([{"alias":"bad","file":"../private.csv"}])
        with self.assertRaises(ConfigurationError):
            sync(self.config,self.out)
        self.assertEqual(self.out.read_bytes(),original)
        self.write([{"alias":"bad","file":"fake.png","ocr_mode":"never","caption":"fake"}])
        (self.root/"fake.png").write_text("not an image")
        with self.assertRaises(ConfigurationError):
            sync(self.config,self.out)
        self.assertEqual(self.out.read_bytes(),original)
        self.write([])
        sync(self.config,self.out)
        self.assertEqual(load_documents(),[])

    @unittest.skipUnless(Image is not None,"Pillow optional")
    def test_image_and_table_bounds(self):
        self.image()
        self.write([{"alias":"diagram","file":"diagram.png","ocr_mode":"never","caption":"valid"}])
        with patch("crewai_starter.multimodal.extract.MAX_PIXELS",100):
            with self.assertRaises(ConfigurationError):
                sync(self.config,self.out)
        self.csv()
        with patch("crewai_starter.multimodal.extract.MAX_ROWS",1):
            with self.assertRaises(ConfigurationError):
                sync(self.config,self.out)

    @unittest.skipUnless(Image is not None,"Pillow optional")
    def test_parent_child_media_and_api_status(self):
        self.image()
        self.write([{"alias":"diagram","file":"diagram.png","profile":"diagram","ocr_mode":"never",
                     "caption":"queue saturation escalation "*45}])
        sync(self.config,self.out)
        hits=retrieve_knowledge("queue saturation",profile="diagram")
        self.assertTrue(hits[0].matched_chunk_id)
        self.assertEqual(hits[0].media.kind,"operator_caption")
        client=TestClient(create_app("x"*32))
        self.assertEqual(client.get("/v1/multimodal/status").status_code,401)
        r=client.get("/v1/multimodal/status",headers={"X-API-Key":"x"*32})
        self.assertEqual(r.json()["modalities"],{"operator_caption":1})
        self.assertNotIn(str(self.root),r.text)
