import io
import unittest
import tempfile
from pathlib import Path
from openpyxl import load_workbook
from pypdf import PdfReader
from analysis import load, overview
from analytics_engine import explore
from questions import answer
from exports import pdf, workbook


class Reports(unittest.TestCase):
    def test_independent_permissions(self):
        from analysis import group_evidence

        group = dict(
            id="id",
            key={"area": "A"},
            model="Seasonal Naive",
            status="completed",
            report_sha256="digest",
            points=[{"forecast": 3}],
        )
        forecast = dict(grouped_forecasting=dict(groups=[group]))
        accept = dict(status="ACCEPT", downstream_suitable=True)
        ev = dict(decision=accept, group_evaluations=[dict(group, decision=accept)])
        self.assertEqual(
            group_evidence(forecast, ev, None)[0]["points"], group["points"]
        )
        for blocked in [
            dict(ev, decision={}),
            dict(ev, group_evaluations=[]),
            dict(
                ev, group_evaluations=[dict(group, decision=accept, key={"area": "B"})]
            ),
            dict(ev, group_evaluations=[dict(group, decision=dict(status="REJECT"))]),
        ]:
            self.assertEqual(group_evidence(forecast, blocked, None)[0]["points"], [])

    def test_native_files_and_delta(self):
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder) / "rows.csv"
            f.write_text(
                "date,region,department,sales\n2025-01-01,East,=1+1,100\n2025-01-02,East,=1+1,70\n2025-01-02,West,A,10\n"
            )
            frame = load(f)
            r = overview(frame, f, "uploads", dict(dataset_id=1))
            d = explore(
                frame,
                dict(
                    measure="sales",
                    dimensions=["department"],
                    filters={"region": ["East"]},
                    scenarios=[10, -10],
                ),
            )
            book = load_workbook(io.BytesIO(workbook(r, d)))
            self.assertEqual(book["Query results"]["B2"].value, 170)
            self.assertEqual(book["Query results"]["A2"].data_type, "s")
            self.assertAlmostEqual(book["Arithmetic scenarios"]["C2"].value, 187)
            text = " ".join(
                page.extract_text() for page in PdfReader(io.BytesIO(pdf(r, d))).pages
            )
            self.assertIn("East", text)
            self.assertIn("170", text)
            result = answer(
                frame,
                "Which three departments contributed most to the sales decline between 2025-01-01 and 2025-01-02?",
            )
            self.assertEqual(result["evidence"]["rows"][0]["value"], -30)
            self.assertEqual(result["evidence"]["rows"][0]["percent_of_net"], 150)
