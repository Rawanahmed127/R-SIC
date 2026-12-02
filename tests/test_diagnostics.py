import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from assembler import DIAGNOSTIC_SUGGESTIONS, SICAssembler, assemble


class DiagnosticTaxonomyTests(unittest.TestCase):
    def test_invalid_program_name_characters(self):
        result = assemble("BAD! START 1000\n        RSUB\n        END")
        self.assertIn(
            "INVALID_PROGRAM_NAME",
            {item["code"] for item in result["diagnostics"]},
        )

    def test_source_diagnostics_have_codes_and_suggestions(self):
        cases = {
            "INVALID_PROGRAM_NAME": "TOOLONG START 1000\n        RSUB\n        END",
            "MISSING_LABEL": "        START 1000\n        RSUB\n        END",
            "INVALID_START_DIRECTIVE": "PROG START XYZ\n        RSUB\n        END",
            "ADDRESS_RANGE": "PROG START 8000\n        RSUB\n        END",
            "INVALID_LABEL": "PROG START 1000\nBAD!    WORD 1\n        END",
            "LABEL_TOO_LONG": "PROG START 1000\nTOOLONG WORD 1\n        END",
            "DUPLICATE_LABEL": "PROG START 1000\nA RSUB\nA RSUB\n        END A",
            "UNSUPPORTED_OPCODE": "PROG START 1000\n        FOO X\n        END",
            "INVALID_DIRECTIVE": "PROG START 1000\n        EQU X\n        END",
            "INVALID_OPERAND": "PROG START 1000\n        LDA !\n        END",
            "MISSING_OPERAND": "PROG START 1000\n        LDA\n        END",
            "UNDEFINED_SYMBOL": "PROG START 1000\n        LDA MISS\n        END",
            "INVALID_INDEX_REGISTER": "PROG START 1000\n        LDA VALUE,Y\nVALUE   WORD 1\n        END",
            "INVALID_CONSTANT": "PROG START 1000\n        LDA =X'05'\n        END",
            "INVALID_RESERVATION_SIZE": "PROG START 1000\n        RESB 0\n        END",
            "INVALID_WORD_VALUE": "PROG START 1000\nVALUE   WORD 16777216\n        END",
            "INVALID_BYTE_VALUE": "PROG START 1000\nVALUE   BYTE X'F'\n        END",
            "INVALID_END_DIRECTIVE": "PROG START 1000\n        RSUB\n        END 123",
            "INVALID_ENTRY_POINT": "PROG START 1000\nFIRST   RSUB\nLAST    END LAST",
            "MISSING_END_DIRECTIVE": "PROG START 1000\n        RSUB",
            "INVALID_DIRECTIVE_ORDER": "PROG START 1000\nOTHER   START 2000\n        END",
            "MEMORY_OVERFLOW": "PROG START 0\nBIG     RESB 32768\nLAST    RESB 1\n        END",
        }

        for expected_code, source in cases.items():
            with self.subTest(code=expected_code):
                result = assemble(source)
                diagnostic = next(
                    item
                    for item in result["diagnostics"]
                    if item["code"] == expected_code
                )
                self.assertGreaterEqual(diagnostic["line"], 1)
                self.assertIn(diagnostic["pass"], (1, 2))
                self.assertTrue(diagnostic["message"])
                self.assertTrue(diagnostic["suggestion"])

    def test_warnings_do_not_fail_assembly(self):
        source = (
            "PROG START 1000\n"
            "        J TARGET\n"
            "SKIP    LDA VALUE\n"
            "TARGET  RSUB\n"
            "UNUSED  WORD 1\n"
            "VALUE   WORD 2\n"
            "        END PROG"
        )
        result = assemble(source)
        warning_codes = {
            item["code"]
            for item in result["diagnostics"]
            if item["severity"] == "warning"
        }
        self.assertTrue(result["success"])
        self.assertTrue(result["hte"])
        self.assertIn("UNUSED_LABEL", warning_codes)
        self.assertIn("UNREACHABLE_CODE", warning_codes)
        self.assertTrue(all(item["suggestion"] for item in result["diagnostics"]))

    def test_end_with_undefined_valid_symbol_reports_undefined_symbol(self):
        result = assemble(
            "PROG START 1000\n        RSUB\n        END NOPE"
        )
        diagnostic = next(
            item for item in result["diagnostics"] if item["severity"] == "error"
        )
        self.assertEqual(diagnostic["code"], "UNDEFINED_SYMBOL")
        self.assertEqual(diagnostic["pass"], 2)
        self.assertTrue(diagnostic["suggestion"])

    def test_end_with_extra_operand_reports_invalid_end_directive(self):
        result = assemble(
            "PROG START 1000\n        RSUB\n        END PROG EXTRA"
        )
        codes = {item["code"] for item in result["diagnostics"]}
        self.assertIn("INVALID_END_DIRECTIVE", codes)
        self.assertNotIn("MISSING_END_DIRECTIVE", codes)

    def test_statement_after_end_is_a_warning(self):
        result = assemble(
            "PROG START 1000\n        RSUB\n        END PROG\nAFTER   WORD 1"
        )
        warning = next(
            item
            for item in result["diagnostics"]
            if item["code"] == "INVALID_DIRECTIVE_ORDER"
        )
        self.assertTrue(result["success"])
        self.assertEqual(warning["severity"], "warning")

    def test_empty_source_reports_a_one_based_line(self):
        result = assemble("")
        diagnostic = result["diagnostics"][0]
        self.assertEqual(diagnostic["code"], "MISSING_END_DIRECTIVE")
        self.assertEqual(diagnostic["line"], 1)

    def test_object_program_diagnostics(self):
        valid_source = "PROG START 1000\nFIRST RSUB\n        END PROG"

        cases = [
            ("OBJECT_PROGRAM_ERROR", []),
            ("INVALID_TEXT_RECORD", [
                "H^PROG  ^001000^000003",
                "T^001000^03^GGGGGG",
                "E^001000",
            ]),
            ("TEXT_RECORD_OVERFLOW", [
                "H^PROG  ^001000^00001F",
                f"T^001000^1F^{('00' * 31)}",
                "E^001000",
            ]),
            ("ADDRESS_OVERLAP", [
                "H^PROG  ^001000^000003",
                "T^001000^03^4C0000",
                "T^001002^02^4C00",
                "E^001000",
            ]),
            ("INVALID_ENTRY_POINT", [
                "H^PROG  ^001000^000003",
                "T^001000^03^4C0000",
                "E^001001",
            ]),
            ("OBJECT_PROGRAM_ERROR", [
                "H^OTHER ^001000^000003",
                "T^001000^03^4C0000",
                "E^001000",
            ]),
        ]

        for expected_code, records in cases:
            with self.subTest(code=expected_code):
                assembler = SICAssembler(valid_source)
                assembler.pass1()
                assembler.pass2()
                assembler._validate_hte(records)
                diagnostic = next(
                    item
                    for item in assembler.diags
                    if item["code"] == expected_code
                )
                self.assertTrue(diagnostic["suggestion"])

    def test_object_code_diagnostics(self):
        for expected_code, corrupt_object in (
            ("OBJECT_CODE_GENERATION_ERROR", "GG"),
            ("ADDRESS_OVERLAP", "4C0000"),
        ):
            with self.subTest(code=expected_code):
                assembler = SICAssembler(
                    "PROG START 1000\nFIRST RSUB\nSECOND RSUB\n        END PROG"
                )
                assembler.pass1()
                assembler.pass2()
                assembler.stmts[1].obj = corrupt_object
                if expected_code == "ADDRESS_OVERLAP":
                    assembler.stmts[2].loc = assembler.stmts[1].loc
                assembler._validate_object_code()
                self.assertIn(
                    expected_code,
                    {item["code"] for item in assembler.diags},
                )

    def test_catalog_covers_recommended_codes(self):
        recommended_codes = {
            "INVALID_PROGRAM_NAME", "INVALID_LABEL", "DUPLICATE_LABEL",
            "MISSING_LABEL", "LABEL_TOO_LONG", "UNSUPPORTED_OPCODE",
            "INVALID_OPERAND", "MISSING_OPERAND", "UNDEFINED_SYMBOL",
            "INVALID_INDEX_REGISTER", "INVALID_CONSTANT", "ADDRESS_RANGE",
            "MEMORY_OVERFLOW", "INVALID_RESERVATION_SIZE", "INVALID_WORD_VALUE",
            "INVALID_BYTE_VALUE", "ADDRESS_OVERLAP", "INVALID_START_DIRECTIVE",
            "INVALID_END_DIRECTIVE", "MISSING_END_DIRECTIVE", "INVALID_DIRECTIVE",
            "INVALID_DIRECTIVE_ORDER", "OBJECT_CODE_GENERATION_ERROR",
            "INVALID_TEXT_RECORD", "TEXT_RECORD_OVERFLOW", "INVALID_ENTRY_POINT",
            "OBJECT_PROGRAM_ERROR", "UNUSED_LABEL", "UNREACHABLE_CODE",
        }
        self.assertTrue(recommended_codes.issubset(DIAGNOSTIC_SUGGESTIONS))
        self.assertTrue(all(DIAGNOSTIC_SUGGESTIONS.values()))


if __name__ == "__main__":
    unittest.main()
