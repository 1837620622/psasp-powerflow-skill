"""Byte-level checks for card input, text import, diagnostics and reversible edits."""
import codecs
from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" /
                       "psasp-powerflow" / "scripts"))
from pfkit import audit, common, dynamics, native, protocol, textcodec
from pfkit.common import Problem


FORMATS = (
    ("utf-8", b"", "冬季方式"),
    ("utf-8", codecs.BOM_UTF8, "冬季方式"),
    ("gbk", b"", "冬季方式"),
    ("cp936", b"", "冬季方式"),
    ("gb18030", b"", "站点𠀋"),
    ("utf-16-le", codecs.BOM_UTF16_LE, "冬季方式"),
    ("utf-16-be", codecs.BOM_UTF16_BE, "冬季方式"),
    ("utf-16-le", b"", "冬季方式"),
    ("utf-16-be", b"", "冬季方式"),
)


class EncodingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "工程 副本"
        self.root.mkdir()
        self.job = self.root / "Temp"
        self.job.mkdir()

    def test_json_chinese_path_and_decoder(self):
        path = self.root / "参数 表.json"
        for codec, bom, title in FORMATS:
            with self.subTest(codec=codec, bom=bom):
                text = '{"作业名":"' + title + '"}\r\n'
                raw = bom + text.encode(codec)
                path.write_bytes(raw)
                self.assertEqual(common.load(path), {"作业名": title})
                self.assertEqual(common.text_file(path), text)
                self.assertEqual(path.read_bytes(), raw)
                info = textcodec.describe(raw)
                self.assertEqual(info["newline"], "CRLF")
                self.assertEqual(info["bom"], bool(bom))
                if codec.startswith("utf-16"):
                    self.assertEqual(info["encoding"], codec)
        common.save(path, {"说明": "测试"})
        self.assertEqual(path.read_bytes().decode("utf-8"), '{\n  "说明": "测试"\n}\n')

    def test_invalid_blank_and_ambiguous_encoding(self):
        for raw in (b"\x81", b"\0a", codecs.BOM_UTF8 + "甲".encode("gbk"),
                    b"\xff\xfeA", b"\xfe\xff\xd8\x00", codecs.BOM_UTF32_LE + bytes(12),
                    "文件\ufffd".encode(), codecs.BOM_UTF8 * 2 + b"data", b"\x00" * 18):
            with self.subTest(raw=raw), self.assertRaises(Problem):
                textcodec.decode(raw)
        self.assertEqual(textcodec.describe(b"")["encoding"], "ascii")
        self.assertEqual(textcodec.describe(b"A\rB\n")["newline"], "mixed")
        self.assertTrue(textcodec.describe(b"\xc2\xa9")["ambiguous"])
        self.assertEqual(textcodec.decode(b"\xc2\xa9", "CP936")[0], "漏")
        with self.assertRaises(Problem):
            textcodec.decode(codecs.BOM_UTF8 + b"x", "gbk")

    def test_same_record_numeric_edit_and_exact_restore(self):
        for run, (codec, bom, title) in enumerate(FORMATS):
            with self.subTest(codec=codec, bom=bom):
                def write(name, text, bom=bom, codec=codec):
                    blob = bom + text.encode(codec)
                    (self.job / name).write_bytes(blob)
                    return blob
                write("LF.L0", "2,1,0,0,\r\n100,1.1,0.9,1D-4,\r\n2,'" + title + "',\r\n")
                write("LF.L1", "'北站',220,\r\n'南站',220,\r\n")
                write("LF.L2", "1,1,2,1,0.01,0.02,0,\r\n")
                value = ("1,2,1,0,.1,.2,'" + title + "',\r\n\r\n"
                         "1,2,2,0,  5.000D-01  ,0.12,'" + title + ",2',\r\n")
                raw = write("LF.L6", value)
                dest = self.root / str(run)
                p = dict(file="LF.L6", row=2, field="pl", expected=0.5, value="0.42")
                receipt = native.stage_patch(self.job, dest, [p])
                self.assertEqual((dest / "inputs/LF.L6").read_bytes(),
                                 bom + value.replace("5.000D-01", "0.42").encode(codec))
                self.assertEqual((self.job / "LF.L6").read_bytes(), raw)
                self.assertEqual(receipt["text_formats"]["LF.L6"]["newline"], "CRLF")
                self.assertEqual(receipt["case"]["case_name"], title)
                restored = self.root / f"恢复{run}"
                back = native.stage_patch(dest / "inputs", restored, receipt["reverse"])
                self.assertEqual((restored / "inputs/LF.L6").read_bytes(), raw)
                self.assertEqual(back["after_hash"], receipt["before_hash"])

    def test_newline_preservation_and_unsupported_layouts(self):
        text = "1,1,2,1,.1,.2,0,\r\n\n1,2,3,1,.3,.4,0,"
        raw = codecs.BOM_UTF16_BE + text.encode("utf-16-be")
        out, previous = native._change_with_original(raw, "LF.L2", 2, "in_service", 1, 0)
        self.assertEqual(previous, "1")
        self.assertEqual(out, codecs.BOM_UTF16_BE + text.replace("1,2,3", "0,2,3").encode("utf-16-be"))
        for line in ("1,1,2,1,'0.1',.2,0,", "1,1,2,1,０.１,.2,0,", "1,1,2,1,.1,.2,0,\u2028"):
            with self.subTest(line=line), self.assertRaises(Problem):
                native._change_with_original(line.encode(), "LF.L2", 1, "r", .1, .2)

    def test_utf16_diagnostics_and_dat_header(self):
        (self.root / "资料.DAT").write_bytes("PSASP6.21 LF\r\n9L\r\n0BMA\r\n".encode("utf-16"))
        (self.job / "LF.L0").write_bytes("2,1,0,0,\n100,1,1,1D-4,\n".encode("utf-16-be"))
        report = protocol.detect(self.root)
        self.assertEqual(report["project_family"], "6.x")
        self.assertEqual(report["files"]["LF.L0"]["encoding"], "utf-16-be")
        self.assertEqual(report["layout"]["LF.L0"]["decoder"], "utf-16-be")

    def test_csv_mapping_and_quoted_newline(self):
        path = self.root / "报表.csv"
        path.write_bytes('名称,电压\r"甲\r\n乙",1.01\r'.encode("utf-16"))
        self.assertEqual(audit.sheet_rows(path)[1], ["甲\r\n乙", "1.01"])
        path.write_bytes("名称,电压\r\n漏,1.01\r\n".encode("cp936"))
        result = dict(converged=True, buses=[dict(name="漏", vm=1.01)])
        mapping = dict(key="name", id_column="名称", columns={"vm": "电压"}, encoding="cp936")
        info = {}
        self.assertEqual(audit.sheet_rows(path, encoding="cp936", metadata=info)[1], ["漏", "1.01"])
        with patch.object(textcodec, "decode", wraps=textcodec.decode) as decode:
            report = audit.audit_export(path, result, mapping)
            self.assertEqual(decode.call_count, 1)
        self.assertEqual(info, report["text_format"])
        self.assertTrue(report["ok"])
        self.assertEqual(report["text_format"]["encoding"], "gbk")

    def test_dynamics_per_file_observation(self):
        clock = datetime.now().strftime("%Y%m%d,%H%M%S")
        (self.job / "ST.CAL").write_bytes(
            f"1,\n{clock},\n0,0,\n2,1,0,0,0,0,0,\n0,0,0,\n".encode("utf-16-le"))
        (self.job / "STANA.DAT").write_bytes(
            "0,1,'甲','乙',2.0,1,.97,2,1,\r\n".encode("gbk"))
        result = dynamics.inspect(self.job, self.root, {})
        self.assertEqual(result["text_formats"]["ST.CAL"]["encoding"], "utf-16-le")
        self.assertEqual(result["text_formats"]["STANA.DAT"]["encoding"], "gbk")


if __name__ == "__main__":
    unittest.main()
