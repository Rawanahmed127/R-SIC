"""SIC/XE mode tests. Expected values are hand-calculated (see tests/xe/*.asm headers)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
from assembler import assemble, verification_text  # noqa: E402


def xe(src):
    return assemble(src, "xe")


def objs(src):
    r = xe(src)
    assert r["success"], r["diagnostics"]
    return [s["object"] for s in r["statements"] if s["object"]]


def errs(src):
    return [(d["line"], d["pass"], d["code"]) for d in xe(src)["diagnostics"] if d["severity"] == "error"]


class FileTests(unittest.TestCase):
    def test_expected_files(self):
        files = sorted((ROOT / "tests" / "xe").glob("x*.asm"))
        self.assertGreaterEqual(len(files), 3)
        for f in files:
            with self.subTest(f.name):
                got = verification_text(xe(f.read_text()))
                self.assertEqual(got, f.with_suffix(".expected").read_text())


class EncodingTests(unittest.TestCase):
    P = "T START 0\n{}\n END\n"

    def one(self, stmt):
        return objs(self.P.format(stmt))[0]

    def test_format1(self):
        self.assertEqual((self.one(" FIX"), self.one(" FLOAT"), self.one(" HIO")), ("C4", "C0", "F4"))

    def test_format2(self):
        cases = {" COMPR A,S": "A004", " CLEAR X": "B410", " RMO S,T": "AC45", " ADDR A,B": "9003",
                 " SHIFTL A,3": "A402", " SHIFTR T,16": "A85F", " SVC 5": "B050", " TIXR T": "B850"}
        for stmt, code in cases.items():
            self.assertEqual(self.one(stmt), code, stmt)

    def test_ni_flags_format3(self):
        r = "T START 0\n{}\nV WORD 1\n END\n"
        self.assertEqual(objs(r.format(" LDA V"))[0], "032000")       # ni=11, p, disp 0 (PC=3, V=3)
        self.assertEqual(objs(r.format(" LDA #V"))[0], "012000")      # ni=01
        self.assertEqual(objs(r.format(" LDA @V"))[0], "022000")      # ni=10
        self.assertEqual(objs(r.format(" LDA V,X"))[0], "03A000")     # x + p

    def test_format4_and_m_record(self):
        r = xe("T START 0\n +LDA V\nV WORD 1\n END")
        self.assertEqual(r["statements"][1]["object"], "03100004")
        self.assertIn("M^000001^05", r["hte"])

    def test_absolute_immediate_has_no_m_record(self):
        r = xe("T START 0\n +LDA #100\n END")
        self.assertEqual(r["statements"][1]["object"], "01100064")
        self.assertFalse([h for h in r["hte"] if h.startswith("M")])

    def test_rsub(self):
        self.assertEqual(self.one(" RSUB"), "4F0000")

    def test_literal_pool_dedup_and_ltorg(self):
        r = xe("T START 0\n LDA =X'05'\n LDA =X'05'\n LTORG\n LDA =X'06'\n END")
        lits = [(s["loc"], s["object"]) for s in r["statements"] if s["label"] == "*"]
        self.assertEqual(lits, [("0006", "05"), ("000A", "06")])  # 05 at LTORG (0006), 06 at END (0007+3)

    def test_equ_expressions(self):
        r = xe("T START 10\nA RESB 4\nB RESB 4\nL EQU B-A\nH EQU *\nM EQU L*3+1\n END")
        sym = {s["symbol"]: (s["address"], s["type"]) for s in r["symtab"]}
        self.assertEqual(sym["A"], ("0010", "R"))
        self.assertEqual(sym["L"], ("0004", "A"))      # relative - relative = absolute
        self.assertEqual(sym["H"], ("0018", "R"))      # '*' = location counter
        self.assertEqual(sym["M"], ("000D", "A"))


class DisplacementBoundaryTests(unittest.TestCase):
    def test_pc_relative_max_plus_2047(self):
        r = xe("B START 0\n LDA T\n RESB 2047\nT WORD 1\n END")
        self.assertTrue(r["success"], r["diagnostics"])
        self.assertEqual(r["statements"][1]["object"], "0327FF")

    def test_plus_2048_is_out_of_range(self):
        e = errs("B START 0\n LDA T\n RESB 2048\nT WORD 1\n END")
        self.assertEqual(e, [(2, 2, "DISPLACEMENT_OUT_OF_RANGE")])

    def test_pc_relative_min_minus_2048(self):
        r = xe("B START 0\nT WORD 1\n RESB 2042\n LDA T\n END")
        self.assertTrue(r["success"], r["diagnostics"])
        self.assertEqual([s["object"] for s in r["statements"] if s["op"] == "LDA"], ["032800"])

    def test_base_relative_selected_when_pc_fails(self):
        r = xe("B START 0\n +LDB #T\n BASE T\n LDA T\n RESB 5000\nT WORD 1\n END")
        self.assertTrue(r["success"], r["diagnostics"])
        self.assertEqual([s["object"] for s in r["statements"] if s["op"] == "LDA"], ["034000"])

    def test_nobase_removes_base(self):
        e = errs("B START 0\n +LDB #T\n BASE T\n NOBASE\n LDA T\n RESB 5000\nT WORD 1\n END")
        self.assertEqual(e, [(5, 2, "DISPLACEMENT_OUT_OF_RANGE")])

    def test_hint_recommends_extended_format_or_base(self):
        d = xe("B START 0\n LDA T\n RESB 5000\nT WORD 1\n END")["diagnostics"][0]
        self.assertIn("+LDA", d["suggestion"])
        self.assertIn("BASE", d["suggestion"])

    def test_immediate_constant_over_4095_needs_format4(self):
        d = xe("B START 0\n LDA #5000\n END")["diagnostics"][0]
        self.assertEqual(d["code"], "DISPLACEMENT_OUT_OF_RANGE")
        self.assertIn("+LDA", d["suggestion"])


class BaseBoundaryTests(unittest.TestCase):
    # +LDB #T (0000-0003); BASE T; LDA U at 0004 (PC=0007, too far for PC-relative); T at 0007.
    TPL = "B START 0\n +LDB #T\n BASE T\n LDA U\nT WORD 0\n RESB {}\nU WORD 1\n END"

    def test_base_displacement_4095_ok(self):          # U = 0007 + 4095 = 1006 -> RESB 1006-000A = 4092
        r = xe(self.TPL.format(4092))
        self.assertTrue(r["success"], r["diagnostics"])
        self.assertEqual([s["object"] for s in r["statements"] if s["op"] == "LDA"], ["034FFF"])

    def test_base_displacement_4096_rejected(self):
        self.assertEqual(errs(self.TPL.format(4093)), [(4, 2, "DISPLACEMENT_OUT_OF_RANGE")])

    def test_base_below_target_required(self):         # target below B gives negative disp -> not base-relative
        e = errs("B START 0\nU WORD 1\n RESB 5000\nT WORD 0\n +LDB #T\n BASE T\n LDA U\n END")
        self.assertEqual(e, [(7, 2, "DISPLACEMENT_OUT_OF_RANGE")])


class OpcodeTableTests(unittest.TestCase):
    def test_table_sanity(self):
        from assembler_xe import OP1, OP2, OP3
        allcodes = list(OP3.values()) + list(OP2.values()) + list(OP1.values())
        self.assertEqual(len(allcodes), len(set(allcodes)), "duplicate opcode values")
        self.assertTrue(all(0 <= c <= 0xFF for c in allcodes))
        self.assertTrue(all(c % 4 == 0 for c in OP3.values()), "format 3/4 opcodes use only the top 6 bits")
        self.assertEqual((len(OP3), len(OP2), len(OP1)), (42, 11, 6))   # complete SIC/XE set

    def test_spot_checks_from_the_textbook_table(self):
        from assembler_xe import OP3
        want = {"ADD": 0x18, "COMP": 0x28, "J": 0x3C, "JEQ": 0x30, "JGT": 0x34, "JLT": 0x38, "JSUB": 0x48,
                "LDA": 0x00, "LDB": 0x68, "LDCH": 0x50, "LDL": 0x08, "LDT": 0x74, "LDX": 0x04, "RD": 0xD8,
                "RSUB": 0x4C, "STA": 0x0C, "STCH": 0x54, "STL": 0x14, "STX": 0x10, "TD": 0xE0, "TIX": 0x2C,
                "WD": 0xDC}
        for k, v in want.items():
            self.assertEqual(OP3[k], v, k)


class DiagnosticTests(unittest.TestCase):
    def test_codes(self):
        cases = {
            "T START 0\n CLEAR Q\n END": [(2, 2, "INVALID_REGISTER")],
            "T START 0\n LDA #V,X\nV WORD 1\n END": [(2, 2, "INVALID_OPERAND")],
            "T START 0\n +FIX\n END": [(2, 1, "INVALID_OPERAND")],
            "T START 0\n +RSUB\n END": [(2, 1, "INVALID_OPERAND")],
            "T START 0\n RSUB X\n END": [(2, 2, "INVALID_OPERAND")],
            "T START 0\n LDA V,Y\nV WORD 1\n END": [(2, 2, "INVALID_INDEX_REGISTER")],
            "T START 0\n LDA NOPE\n END": [(2, 2, "UNDEFINED_SYMBOL")],
            "T START 0\nA WORD 1\nA WORD 2\n END": [(3, 1, "DUPLICATE_LABEL")],
            "T START 0\n FOO A\n END": [(2, 1, "UNSUPPORTED_OPCODE")],
            "T START 0\n CSECT\n END": [(2, 1, "UNSUPPORTED_DIRECTIVE")],
            "T START 0\nE EQU LATER\nLATER WORD 1\n END": [(2, 1, "UNDEFINED_SYMBOL")],
            "T START 0\nA EQU 1+\n END": [(2, 1, "SYNTAX_ERROR")],
            "T START 0\nA EQU A1*2\nA1 WORD 1\n END": [(2, 1, "UNDEFINED_SYMBOL")],
            "T START 0\n SHIFTL A,17\n END": [(2, 2, "INVALID_OPERAND")],
            "T START 0\n LDA =Z'1'\n END": [(2, 1, "INVALID_LITERAL")],
            "T START 0\n LDA =X'ABC'\n END": [(2, 1, "INVALID_BYTE_VALUE")],
        }
        for src, want in cases.items():
            self.assertEqual(errs(src), want, src)

    def test_misspelled_register_and_opcode_hints(self):
        self.assertIn("Registers", xe("T START 0\n CLEAR Q\n END")["diagnostics"][0]["suggestion"])
        self.assertIn("'LDA'", xe("T START 0\n LDAA V\nV WORD 1\n END")["diagnostics"][0]["suggestion"])

    def test_errors_suppress_hte_and_do_not_cascade(self):
        r = xe("T START 0\nF LDA V,Y\nV WORD 1\n END F")
        self.assertFalse(r["success"])
        self.assertEqual(r["hte"], [])
        self.assertEqual(len([d for d in r["diagnostics"] if d["severity"] == "error"]), 1)
        self.assertEqual({s["symbol"] for s in r["symtab"]}, {"F", "V"})


class ModeSeparationTests(unittest.TestCase):
    """The default SIC mode must be unaffected by the XE extension."""
    def test_default_mode_is_sic_and_rejects_xe_syntax(self):
        src = "T START 0\n LDA #5\n END"
        self.assertEqual(assemble(src)["diagnostics"][0]["code"], "INVALID_OPERAND")
        self.assertTrue(xe(src)["success"])

    def test_sic_mode_rejects_xe_only_opcodes(self):
        self.assertEqual(assemble("T START 0\n CLEAR X\n END")["diagnostics"][0]["code"], "UNSUPPORTED_OPCODE")

    def test_same_program_same_result_in_both_modes_for_plain_sic_code(self):
        # SIC-style direct code assembles in XE with XE addressing (PC-relative), not SIC encoding:
        self.assertNotEqual(objs("T START 0\n LDA V\nV WORD 1\n END"),
                            [s["object"] for s in assemble("T START 0\n LDA V\nV WORD 1\n END")["statements"] if s["object"]])

    def test_unknown_mode_rejected(self):
        with self.assertRaises(ValueError):
            assemble("T START 0\n END", "xx")


if __name__ == "__main__":
    unittest.main()
