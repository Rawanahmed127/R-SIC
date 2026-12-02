"""Quality of diagnostics: hints, source echo, ordering, summary, warnings."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from assembler import assemble, format_diagnostics  # noqa: E402


def diags(src, code=None):
    d = assemble(src)["diagnostics"]
    return [x for x in d if code is None or x["code"] == code]


class HintTests(unittest.TestCase):
    def test_undefined_symbol_suggests_close_label(self):
        d = diags("P START 100\n LDA TABEL\nTABLE WORD 1\n END", "UNDEFINED_SYMBOL")[0]
        self.assertIn("'TABLE'", d["suggestion"])

    def test_undefined_symbol_far_from_any_label_has_no_guess(self):
        d = diags("P START 100\n LDA QQQQQ\nTABLE WORD 1\n END", "UNDEFINED_SYMBOL")[0]
        self.assertNotIn("Did you mean", d["suggestion"])

    def test_undefined_symbol_in_indexed_operand(self):
        d = diags("P START 100\n LDA TABEL,X\nTABLE WORD 1\n END", "UNDEFINED_SYMBOL")[0]
        self.assertIn("'TABLE'", d["suggestion"])

    def test_misspelled_opcode_suggests_mnemonic(self):
        d = diags("P START 100\n LDAA X\nX WORD 1\n END", "UNSUPPORTED_OPCODE")[0]
        self.assertIn("'LDA'", d["suggestion"])

    def test_sicxe_opcode_is_called_out(self):
        for op in ("ADDR", "+JSUB", "LDB"):
            d = diags(f"P START 100\n {op} X\nX WORD 1\n END", "UNSUPPORTED_OPCODE")[0]
            self.assertIn("SIC/XE", d["suggestion"], op)

    def test_immediate_and_indirect_operands(self):
        for opnd in ("#5", "@X"):
            d = diags(f"P START 100\n LDA {opnd}\nX WORD 1\n END", "INVALID_OPERAND")[0]
            self.assertIn("SIC/XE", d["message"], opnd)

    def test_numeric_operand_hint(self):
        d = diags("P START 100\n LDA 1000\n END", "INVALID_OPERAND")[0]
        self.assertIn("labels", d["suggestion"])

    def test_hex_word_hint_points_to_byte(self):
        d = diags("P START 100\nA WORD 0x10\n END", "INVALID_WORD_VALUE")[0]
        self.assertIn("BYTE X'", d["suggestion"])

    def test_undefined_end_symbol_suggests_label(self):
        d = diags("P START 100\nFIRST LDA FIRST\n END FIRTS", "UNDEFINED_SYMBOL")[0]
        self.assertIn("'FIRST'", d["suggestion"])


class StructureTests(unittest.TestCase):
    SRC = "P START 100\n LDA NOPE\nA WORD 1\nA WORD 2\n FOO A\n RSUB\n END\n"

    def test_all_errors_reported_not_just_first(self):
        codes = {d["code"] for d in diags(self.SRC)}
        self.assertTrue({"UNDEFINED_SYMBOL", "DUPLICATE_LABEL", "UNSUPPORTED_OPCODE"} <= codes)

    def test_diagnostics_sorted_by_line(self):
        lines = [d["line"] for d in diags(self.SRC)]
        self.assertEqual(lines, sorted(lines))

    def test_source_text_included_and_printed(self):
        r = assemble(self.SRC)
        undefined = next(d for d in r["diagnostics"] if d["code"] == "UNDEFINED_SYMBOL")
        self.assertEqual(undefined["source"], "LDA NOPE")
        self.assertIn("> LDA NOPE", format_diagnostics(r))

    def test_summary_line_counts(self):
        text = format_diagnostics(assemble(self.SRC))
        self.assertRegex(text, r"Summary: \d+ errors?, \d+ warnings?")

    def test_every_diagnostic_has_suggestion_and_valid_pass(self):
        for d in diags(self.SRC):
            self.assertTrue(d["suggestion"])
            self.assertIn(d["pass"], (1, 2))

    def test_errors_suppress_hte(self):
        r = assemble(self.SRC)
        self.assertFalse(r["success"])
        self.assertEqual(r["hte"], [])


class WarningTests(unittest.TestCase):
    def test_missing_start_is_warning_not_error(self):
        r = assemble(" LDA A\nA WORD 1\n END")
        self.assertTrue(r["success"])
        self.assertEqual([d["severity"] for d in diags(" LDA A\nA WORD 1\n END", "MISSING_START_DIRECTIVE")], ["warning"])

    def test_end_pointing_at_data_warns_but_assembles(self):
        src = "P START 100\n RSUB\nD WORD 1\n END D"
        r = assemble(src)
        self.assertTrue(r["success"])
        self.assertTrue(diags(src, "ENTRY_NOT_INSTRUCTION"))

    def test_end_pointing_at_instruction_does_not_warn(self):
        self.assertFalse(diags("P START 100\nF RSUB\n END F", "ENTRY_NOT_INSTRUCTION"))

    def test_clean_program_has_no_errors(self):
        r = assemble("P START 100\nF LDA A\n RSUB\nA WORD 1\n END F")
        self.assertTrue(r["success"])
        self.assertFalse([d for d in r["diagnostics"] if d["severity"] == "error"])


class ParserRegressionTests(unittest.TestCase):
    def test_column1_end_and_rsub(self):
        r = assemble("P START 100\nF LDA A\nRSUB\nA WORD 1\nEND F\n")
        self.assertTrue(r["success"], r["diagnostics"])
        self.assertEqual(r["hte"][-1], "E^000100")

    def test_label_named_like_nothing_still_label(self):
        r = assemble("P START 100\nLOOP RSUB\nEND LOOP\n")
        self.assertTrue(r["success"], r["diagnostics"])
        self.assertIn("LOOP", [s["symbol"] for s in r["symtab"]])


class OperandShapeTests(unittest.TestCase):
    TPL = "P START 100\nF LDA {}\nG STA V\nV WORD 1\n END F\n"

    def errs(self, operand):
        r = assemble(self.TPL.format(operand))
        return r, [(d["pass"], d["code"]) for d in r["diagnostics"] if d["severity"] == "error"]

    def test_extra_operand_is_syntax_error_in_pass1_only(self):
        for op in ("V, EXTRA", "V,EXTRA", "V , EXTRA . note", "V,X,Y", "V,"):
            _, e = self.errs(op)
            self.assertEqual(e, [(1, "SYNTAX_ERROR")], op)

    def test_wrong_register_is_invalid_index_register(self):
        for op in ("V,Y", "V,A", "V,PC"):
            _, e = self.errs(op)
            self.assertEqual(e, [(1, "INVALID_INDEX_REGISTER")], op)

    def test_valid_forms_preserved(self):
        for op, obj in (("V", "000106"), ("V,X", "008106"), ("V, X", "008106"), ("V,x . c", "008106")):
            r, e = self.errs(op)
            self.assertEqual(e, [], op)
            self.assertTrue(r["hte"][1].startswith("T^000100^09^" + obj), (op, r["hte"]))

    def test_bad_operand_does_not_shift_addresses_or_cascade(self):
        r, e = self.errs("V, EXTRA")
        self.assertEqual({x["symbol"]: x["address"] for x in r["symtab"]},
                         {"F": "0100", "G": "0103", "V": "0106"})
        self.assertEqual(len(e), 1)          # no bogus UNDEFINED_SYMBOL for END F


if __name__ == "__main__":
    unittest.main()
