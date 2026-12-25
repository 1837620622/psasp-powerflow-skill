"""Tests for headless PSASP/grid.json -> IEC XIIDM 1.17 conversion and optional PowSyBl SVG verification."""
import importlib.util
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/psasp-powerflow"
sys.path.insert(0, str(SKILL / "scripts"))
from pfkit import consent, xiidm
from pfkit.common import Problem, digest
from pfkit.service import Service


def _write_ac_lf_with_3w_and_shunt(folder: Path, *, add_dc: bool = False):
    folder.mkdir(parents=True, exist_ok=True)
    # 4 real buses: 1(220kV), 2(110kV), 3(10.5kV), 4(110kV remote)
    # 1 virtual star node -1 for 3-winding transformer connecting 1, 2, 3
    # 1 double-circuit AC line (2 <-> 4) + 1 same-bus shunt at bus 3
    (folder / "LF.L0").write_text(
        f"4,3,3,{1 if add_dc else 0},1,1,1,0,0,0,0,\r\n"
        "100.0,1.1,0.9,1D-4,1,50,\r\n"
        "1,'TEST_AC_3W',\r\n",
        encoding="gb18030",
    )
    (folder / "LF.L1").write_text(
        "'HV220',220.0,1,231.0,209.0,0,0,\r\n"
        "'MV110',110.0,1,115.5,104.5,0,0,\r\n"
        "'LV10',10.5,1,11.235,9.765,0,0,\r\n"
        "'REM110',110.0,1,115.5,104.5,0,0,\r\n",
        encoding="gb18030",
    )
    (folder / "LF.L2").write_text(
        "1,2,4,1,0.015,0.06,0.01,0,0,0,0,0,0,0.6,0,0,0,'L24_1',\r\n"
        "1,2,4,2,0.015,0.06,0.01,0,0,0,0,0,0,0.6,0,0,0,'L24_2',\r\n"
        "1,3,3,1,0.0,0.0,0.05,0,0,0,0,0,0,0.0,0,0,0,'SH3',\r\n",
        encoding="gb18030",
    )
    (folder / "LF.L3").write_text(
        "1,1,-1,1,0.002,0.04,1.0,0,0,0,0,0,0,0,0,0,0,120,0,0,0,0,0,0,'T3H',220,220,\r\n"
        "1,2,-1,1,0.002,0.03,1.0,0,0,0,0,0,0,0,0,0,0,120,0,0,0,0,0,0,'T3M',110,110,\r\n"
        "1,3,-1,1,0.003,0.02,1.0,0,0,0,0,0,0,0,0,0,0,60,0,0,0,0,0,0,'T3L',10.5,10.5,\r\n",
        encoding="gb18030",
    )
    (folder / "LF.L5").write_text(
        "1,1,0,0.0,0.0,1.02,0,9999,-9999,9999,0,0,0,0,0,0,0,0,'G1',\r\n",
        encoding="gb18030",
    )
    (folder / "LF.L6").write_text(
        "1,4,1,0,0.35,0.12,1.0,0,0,0,0,0,0,0,0,0,0,0,'LOAD4',\r\n",
        encoding="gb18030",
    )
    if add_dc:
        (folder / "LF.L4").write_text("1,1,2,1,\r\n", encoding="gb18030")


class XiidmConversionTests(unittest.TestCase):
    def test_lf_3w_shunt_double_circuit_to_xiidm(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            lf = tp / "Temp"
            out = tp / "out"
            _write_ac_lf_with_3w_and_shunt(lf)
            info = xiidm.from_lf_folder(lf, out, options={"validate_load": False})
            self.assertTrue(info["ok"])
            self.assertEqual(info["counts"]["buses"], 4)
            self.assertEqual(info["counts"]["substations"], 2)  # {1,2,3} merged, {4} separate
            self.assertEqual(info["counts"]["transformers_3w"], 1)
            self.assertEqual(info["counts"]["lines"], 2)
            self.assertEqual(info["counts"]["shunts"], 1)
            xml_path = out / "network.xiidm"
            raw = xml_path.read_text("utf-8")
            self.assertNotIn("<!DOCTYPE", raw)
            root = ET.fromstring(raw)
            self.assertTrue(root.tag.endswith("}network"))
            self.assertIsNotNone(root.find(".//{*}threeWindingsTransformer"))
            self.assertIsNotNone(root.find(".//{*}shuntCompensator"))
            self.assertEqual(len(root.findall(".//{*}line")), 2)
            self.assertTrue((out / "psasp_to_powsybl_mapping.json").is_file())

    def test_dc_card_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            lf = tp / "TempDC"
            _write_ac_lf_with_3w_and_shunt(lf, add_dc=True)
            with self.assertRaisesRegex(Problem, "直流"):
                xiidm.from_lf_folder(lf, tp / "out", options={"validate_load": False})

    def test_complex_grid_model_to_xiidm(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            model_path = SKILL / "assets/options/grid-mutual-3w-pass.json"
            info = xiidm.from_grid_model(model_path, out, options={"validate_load": False})
            self.assertTrue(info["ok"])
            self.assertEqual(info["transformers_3w_original"], 2)
            self.assertEqual(info["counts"]["transformers_2w"], 6)
            self.assertGreaterEqual(info["counts"]["lines"], 2)
            raw = (out / "network.xiidm").read_text("utf-8")
            ET.fromstring(raw)

    @unittest.skipUnless(
        importlib.util.find_spec("pypowsybl") is not None,
        "requires optional pypowsybl",
    )
    def test_end_to_end_headless_powsybl_solve_and_verified_svg(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve() / "work"
            svc = Service(work)
            lf = work / "Job" / "Temp"
            _write_ac_lf_with_3w_and_shunt(lf)
            conv = svc.call("xiidm", "Job/Temp")
            self.assertTrue(conv["powsybl_load_verified"])
            xiidm_rel = conv["run"] + "/network.xiidm"
            opts = {
                "method": "ac",
                "checks": True,
                "nad": True,
                "containers": conv["voltage_level_ids"][:2],
                "matrix": [conv["substation_ids"][:2]],
            }
            with patch.object(consent, "_terminal", return_value=True), \
                 patch.object(consent.secrets, "token_hex", return_value="a1b2c3d4"), \
                 patch("builtins.input", return_value="a1b2c3d4"), \
                 patch.dict(os.environ, PSASP_ALLOW_UI="0"):
                import contextlib
                import io
                with contextlib.redirect_stdout(io.StringIO()):
                    consent.approve(svc, "bridge", xiidm_rel, engine="powsybl", options=opts)
                res = svc.call("bridge", xiidm_rel, engine="powsybl", options=opts, confirm=True)
            self.assertTrue(res["converged"])
            self.assertTrue(res["diagram_verification"]["ok"])
            self.assertGreater(res["diagram_verification"]["checked_readings"], 0)
            self.assertEqual(
                res["diagram_verification"]["checked_readings"],
                res["diagram_verification"]["arrow_checks_passed"],
            )
            self.assertEqual(res["diagram_verification"]["mismatches"], [])
            run_dir = svc.resolve(res["run"])
            self.assertTrue((run_dir / "diagram-verification.json").is_file())
            for item in res["diagrams"]:
                self.assertEqual(digest(run_dir / item["file"]), item["sha256"])


if __name__ == "__main__":
    unittest.main()
