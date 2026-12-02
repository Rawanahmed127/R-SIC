"""Simulator regression tests: SIC indexed addressing uses BYTE offsets.

Memory at TABLE (hand-calculated):  00 00 0A | 00 00 14 | 00 00 1E
                                    +0       +3         +6
Expected values below are worked out by hand, not copied from the simulator.
Run: python -m unittest discover -s tests -p test_simulator.py
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from assembler import assemble  # noqa: E402
from simulator import simulate  # noqa: E402

DATA = """\
ZERO    WORD    0
THREE   WORD    3
SIX     WORD    6
COUNT   WORD    2
TABLE   WORD    10
        WORD    20
        WORD    30
        END     FIRST
"""


def run(body: str) -> dict:
    """Assemble 'INDEX START 3000' + body + DATA, simulate, return final regs."""
    result = assemble("INDEX   START   3000\n" + body + DATA)
    assert result["success"], result["diagnostics"]
    sim = simulate(result)
    assert sim["ok"]
    return sim["steps"][-1]["regs"], sim


class IndexedAddressingTests(unittest.TestCase):
    def test_1_x_zero_reads_first_word(self):
        regs, _ = run("FIRST   LDX     ZERO\n        LDA     TABLE,X\n        RSUB\n")
        self.assertEqual((regs["A"], regs["X"]), ("00000A", "000000"))

    def test_2_x_three_reads_second_word(self):
        regs, _ = run("FIRST   LDX     THREE\n        LDA     TABLE,X\n        RSUB\n")
        self.assertEqual((regs["A"], regs["X"], regs["L"]), ("000014", "000003", "000000"))

    def test_3_tix_adds_one_and_sets_condition_code(self):
        regs, sim = run("FIRST   LDX     ZERO\n        TIX     COUNT\n"
                        "        TIX     COUNT\n        RSUB\n")
        self.assertEqual(sim["steps"][1]["regs"]["X"], "000001")
        self.assertEqual(sim["steps"][1]["regs"]["SW"], "<")      # 1 < 2
        self.assertEqual((regs["X"], regs["SW"]), ("000002", "="))  # 2 == 2

    def test_4_consecutive_words_via_byte_offsets(self):
        regs, sim = run("FIRST   LDX     ZERO\n        LDA     TABLE,X\n"
                        "        LDX     THREE\n        LDA     TABLE,X\n"
                        "        LDX     SIX\n        LDA     TABLE,X\n        RSUB\n")
        a_after_lda = [s["regs"]["A"] for s in sim["steps"] if s["text"].startswith("LDA")]
        self.assertEqual(a_after_lda, ["00000A", "000014", "00001E"])

    def test_5_x_one_is_a_byte_offset_not_a_word_index(self):
        """X=1 reads bytes 00 0A 00 -> 000A00 (the case from the bug report)."""
        regs, _ = run("FIRST   LDX     ZERO\n        TIX     COUNT\n"
                      "        LDA     TABLE,X\n        RSUB\n")
        self.assertEqual(regs["A"], "000A00")


if __name__ == "__main__":
    unittest.main()
