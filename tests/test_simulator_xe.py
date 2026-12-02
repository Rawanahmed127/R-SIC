"""SIC/XE simulator tests.

Every expected value below is derived by hand from the SIC/XE architecture
(Beck, System Software, ch. 1), not copied from simulator output.
Run:  python -m unittest tests.test_simulator_xe   (or discover -s tests)
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from assembler import assemble                                    # noqa: E402
from simulator_xe import (f48_to_float, float_to_f48, s24,        # noqa: E402
                          simulate_xe)


def run(src, inputs=None, max_steps=20000):
    """Assemble in XE mode, simulate, return (sim, symbols, final_memory_reader)."""
    r = assemble(src, "xe")
    assert r["success"], r["diagnostics"]
    sim = simulate_xe(r, max_steps, inputs)
    assert sim["ok"], sim
    base = int(sim["start"], 16)
    mem = bytearray.fromhex(sim["initial_memory"])
    for st in sim["steps"]:
        for w in st["writes"]:
            a = int(w["addr"], 16) - base
            data = bytes.fromhex(w["hex"])
            mem[a:a + len(data)] = data
    syms = {s["symbol"]: int(s["address"], 16) for s in r["symtab"]}

    def word(name_or_addr, n=3):
        a = syms[name_or_addr] if isinstance(name_or_addr, str) else name_or_addr
        return int.from_bytes(mem[a - base:a - base + n], "big")

    return sim, syms, word


def final(sim, reg):
    return int(sim["steps"][-1]["regs"][reg], 16)


class TestFloatCodec(unittest.TestCase):
    def test_known_encodings(self):
        # 1.5 = 0.75 * 2^1 -> exponent 1025 = 0x401, fraction 0.11b = 0xC00000000
        self.assertEqual(float_to_f48(1.5), 0x401C00000000)
        self.assertEqual(float_to_f48(2.0), 0x402800000000)
        self.assertEqual(float_to_f48(0.0), 0)

    def test_round_trip_and_sign(self):
        for x in (1.0, -1.0, 0.1875, 123456.0, -7.5, 1e-9):
            self.assertAlmostEqual(f48_to_float(float_to_f48(x)), x, delta=abs(x) * 1e-10)
        self.assertEqual(float_to_f48(-1.5) >> 47, 1)


class TestCopyProgram(unittest.TestCase):
    """The textbook COPY program: formats 1-4, indirect J, TD/RD/WD, literals."""

    def setUp(self):
        self.src = (ROOT / "tests" / "xe" / "x01_copy_textbook.asm").read_text()

    def test_copies_input_and_appends_eof(self):
        sim, syms, word = run(self.src, {"F1": "HELLO"})
        self.assertEqual(sim["output"], {"05": "HELLOEOF"})
        self.assertEqual(word("LENGTH"), 3)                       # last record length stored = 3 ('EOF')
        self.assertTrue(sim["halt"].startswith("Program finished"))
        self.assertEqual(final(sim, "PC"), int(sim["program_end"], 16))

    def test_eof_record_overwrites_start_of_buffer(self):
        sim, syms, word = run(self.src, {"F1": "ABC"})
        self.assertEqual(word("BUFFER", 3), int.from_bytes(b"EOF", "big"))   # overwritten by the EOF record

    def test_empty_input_goes_straight_to_eof(self):
        sim, _, _ = run(self.src, {"F1": ""})
        self.assertEqual(sim["output"], {"05": "EOF"})

    def test_listing_uses_labels_not_equ_names(self):
        sim, _, _ = run(self.src, {"F1": "A"})
        texts = [s["text"] for s in sim["steps"]]
        self.assertIn("+JSUB RDREC", texts)
        self.assertIn("J @RETADR", texts)
        self.assertIn("LDB #LENGTH", texts)


class TestFormat2(unittest.TestCase):
    def test_register_instructions(self):
        sim, _, _ = run("""T2      START   0
FIRST   LDA     #10
        LDS     #3
        LDT     #20
        ADDR    S,A
        SUBR    S,T
        MULR    S,A
        DIVR    S,T
        RMO     A,X
        COMPR   A,X
        SHIFTL  S,3
        SHIFTR  S,1
        CLEAR   A
        TIXR    T
        RSUB
        END     FIRST
""")
        steps = {s["step"]: s for s in sim["steps"]}
        self.assertEqual(steps[4]["regs"]["A"], "00000D")          # 10 + 3
        self.assertEqual(steps[5]["regs"]["T"], "000011")          # 20 - 3 = 17
        self.assertEqual(steps[6]["regs"]["A"], "000027")          # 13 * 3 = 39
        self.assertEqual(steps[7]["regs"]["T"], "000005")          # 17 / 3 = 5 (truncated)
        self.assertEqual(steps[8]["regs"]["X"], "000027")          # RMO A,X
        self.assertEqual(steps[9]["regs"]["SW"], "=")              # COMPR A,X
        self.assertEqual(steps[10]["regs"]["S"], "000018")         # SHIFTL S,3: 3 << 3 = 24
        self.assertEqual(steps[11]["regs"]["S"], "00000C")         # SHIFTR S,1: 24 >> 1 = 12
        self.assertEqual(steps[12]["regs"]["A"], "000000")         # CLEAR A
        self.assertEqual(steps[13]["regs"]["X"], "000028")         # TIXR: X = 39 + 1
        self.assertEqual(steps[13]["regs"]["SW"], ">")             # 40 > T(5)

    def test_shiftl_is_circular_and_shiftr_keeps_sign(self):
        sim, _, _ = run("""SH      START   0
FIRST   LDA     BIG
        RMO     A,S
        SHIFTL  A,1
        SHIFTR  S,1
        RSUB
BIG     WORD    -8388608
        END     FIRST
""")
        self.assertEqual(final(sim, "A"), 0x000001)                # 0x800000 rotated left by 1
        self.assertEqual(final(sim, "S"), 0xC00000)                # arithmetic right shift keeps the sign bit


class TestAddressing(unittest.TestCase):
    def test_immediate_indirect_indexed_pc_relative(self):
        sim, syms, word = run("""AM      START   100
FIRST   LDA     #DATA2
        STA     PTR
        LDA     #5
        LDX     #6
        STA     DATA,X
        LDA     @PTR
        STA     RES
        LDA     PTR
        RSUB
PTR     RESW    1
DATA    RESB    12
DATA2   WORD    77
RES     RESW    1
        END     FIRST
""")
        self.assertEqual(word(syms["DATA"] + 6), 5)                # STA DATA,X with X = 6
        self.assertEqual(word("RES"), 77)                          # LDA @PTR: PTR holds the address of DATA2
        self.assertEqual(final(sim, "A"), syms["DATA2"])           # LDA PTR (simple) loads the pointer itself

    def test_base_relative_and_format4(self):
        sim, syms, word = run("""BR      START   0
FIRST   +LDB    #TARGET
        BASE    TARGET
        LDA     TARGET
        ADD     #1
        STA     TARGET
        +LDT    #TARGET
        RSUB
GAP     RESB    3000
TARGET  WORD    41
        END     FIRST
""")
        self.assertEqual(word("TARGET"), 42)                       # base-relative load/store worked
        self.assertEqual(final(sim, "B"), syms["TARGET"])
        self.assertEqual(final(sim, "T"), syms["TARGET"])          # format-4 immediate = the address

    def test_standard_sic_encoding_is_executed(self):
        # LDA 0009 / STA 000C / RSUB written with n=i=0 (plain SIC), 42 stored at 0009.
        obj = "00000" + "9" + "0C000C" + "4C0000" + "00002A" + "000000"
        r = {"success": True, "mode": "xe",
             "program": {"name": "SICCMP", "start": "000000", "length": "00000F", "end": "000F", "entry": "000000"},
             "symtab": [], "statements": [], "hte": ["H^SICCMP^000000^00000F", f"T^000000^0F^{obj}", "E^000000"]}
        sim = simulate_xe(r)
        self.assertEqual(final(sim, "A"), 42)
        self.assertEqual(sim["steps"][1]["writes"], [{"addr": "000C", "hex": "00002A"}])


class TestArithmeticAndFlags(unittest.TestCase):
    def test_signed_arithmetic_and_truncating_division(self):
        sim, _, word = run("""AR      START   0
FIRST   LDA     N7
        DIV     N2
        STA     Q1
        LDA     NM7
        DIV     N2
        STA     Q2
        LDA     NM7
        MUL     N2
        STA     P
        RSUB
N7      WORD    7
NM7     WORD    -7
N2      WORD    2
Q1      RESW    1
Q2      RESW    1
P       RESW    1
        END     FIRST
""")
        self.assertEqual(word("Q1"), 3)
        self.assertEqual(s24(word("Q2")), -3)                      # truncates toward zero
        self.assertEqual(s24(word("P")), -14)

    def test_tix_loop_counts_to_limit(self):
        sim, _, word = run("""LP      START   0
FIRST   CLEAR   X
LOOP    TIX     LIMIT
        JLT     LOOP
        STX     OUT
        RSUB
LIMIT   WORD    7
OUT     RESW    1
        END     FIRST
""")
        self.assertEqual(word("OUT"), 7)

    def test_logical_ops_and_ldch_stch(self):
        sim, _, word = run("""LG      START   0
FIRST   LDA     MASKA
        AND     MASKB
        STA     R1
        LDA     MASKA
        OR      MASKB
        STA     R2
        LDCH    CH
        STCH    R3
        RSUB
MASKA   WORD    240
MASKB   WORD    60
CH      BYTE    C'Z'
R1      RESW    1
R2      RESW    1
R3      RESB    1
        END     FIRST
""")
        self.assertEqual(word("R1"), 240 & 60)
        self.assertEqual(word("R2"), 240 | 60)
        self.assertEqual(word("R3", 1), ord("Z"))


class TestFloatingPoint(unittest.TestCase):
    def test_demo_program(self):
        sim, syms, word = run((ROOT / "tests" / "xe_sim" / "s03_floating_point.asm").read_text())
        self.assertAlmostEqual(f48_to_float(word("RESF", 6)), 7.5)  # (1.5 + 2.25) * 2
        self.assertEqual(word("RESI"), 7)                           # FIX truncates 7.5
        self.assertAlmostEqual(f48_to_float(final(sim, "F")), 5.0)  # FLOAT of 5

    def test_subf_divf_compf(self):
        def bits(x):
            return f"{float_to_f48(x):012X}"
        sim, _, word = run(f"""FP      START   0
FIRST   LDF     AVAL
        SUBF    BVAL
        STF     DIFF
        LDF     AVAL
        DIVF    BVAL
        STF     QUOT
        COMPF   AVAL
        RSUB
AVAL    BYTE    X'{bits(10.0)}'
BVAL    BYTE    X'{bits(4.0)}'
DIFF    RESB    6
QUOT    RESB    6
        END     FIRST
""")
        self.assertAlmostEqual(f48_to_float(word("DIFF", 6)), 6.0)
        self.assertAlmostEqual(f48_to_float(word("QUOT", 6)), 2.5)
        self.assertEqual(sim["steps"][-2]["regs"]["SW"], "<")      # COMPF: F(2.5) < A(10.0)


class TestIO(unittest.TestCase):
    def test_uppercase_demo(self):
        src = (ROOT / "tests" / "xe_sim" / "s02_io_uppercase.asm").read_text()
        sim, _, _ = run(src, {"F1": "Hello, SIC/XE! 123"})
        self.assertEqual(sim["output"]["05"], "HELLO, SIC/XE! 123")
        outs = [e for s in sim["steps"] for e in s["io"] if e["dir"] == "out"]
        self.assertEqual(len(outs), len("Hello, SIC/XE! 123"))

    def test_read_past_end_returns_zero(self):
        sim, _, word = run("""RD0     START   0
FIRST   TD      DEV
        RD      DEV
        RD      DEV
        STCH    OUT
        RSUB
DEV     BYTE    X'F1'
OUT     RESB    1
        END     FIRST
""", {"F1": "Q"})
        self.assertEqual(word("OUT", 1), 0)                        # second RD: input exhausted
        self.assertEqual(sim["steps"][1]["io"], [{"dev": "F1", "dir": "in", "byte": ord("Q")}])


class TestDemoPrograms(unittest.TestCase):
    def test_sum_array(self):
        src = (ROOT / "tests" / "xe_sim" / "s01_sum_array_base_relative.asm").read_text()
        sim, syms, word = run(src)
        self.assertEqual(word("RESULT"), 150)
        self.assertEqual(final(sim, "S"), 150)
        # the table is out of PC-relative reach, so LDCH TABLE,X must have used B
        self.assertEqual(final(sim, "B"), syms["TABLE"])

    def test_all_demos_assemble_in_xe_mode(self):
        for f in sorted((ROOT / "tests" / "xe_sim").glob("*.asm")):
            r = assemble(f.read_text(), "xe")
            self.assertTrue(r["success"], f.name)


class TestStopConditions(unittest.TestCase):
    def test_division_by_zero(self):
        sim, _, _ = run("""DZ      START   0
FIRST   LDA     #5
        DIV     ZERO
        RSUB
ZERO    WORD    0
        END     FIRST
""")
        self.assertIn("division by zero", sim["halt"])

    def test_jump_to_self_is_a_halt(self):
        sim, _, _ = run("""HL      START   0
FIRST   LDA     #1
HALT    J       HALT
        END     FIRST
""")
        self.assertIn("jumps to itself", sim["halt"])
        self.assertEqual(len(sim["steps"]), 2)

    def test_running_into_empty_memory_is_reported(self):
        sim, _, _ = run("""EM      START   0
FIRST   LDA     #1
        RESB    20
        END     FIRST
""")
        self.assertIn("empty memory", sim["halt"])

    def test_step_limit(self):
        sim, _, _ = run("""SL      START   0
FIRST   LDA     #1
LOOP    ADD     #1
        J       LOOP
        END     FIRST
""", max_steps=50)
        self.assertEqual(len(sim["steps"]), 50)
        self.assertIn("Step limit", sim["halt"])

    def test_store_with_immediate_operand_is_rejected(self):
        sim, _, _ = run("""IM      START   0
FIRST   LDA     #1
        STA     #5
        RSUB
        END     FIRST
""")
        self.assertIn("immediate", sim["halt"])

    def test_refuses_failed_or_sic_mode_assembly(self):
        bad = assemble("X START 0\n LDA NOWHERE\n END X\n", "xe")
        self.assertFalse(simulate_xe(bad)["ok"])
        sic = assemble("P START 0\nFIRST LDA ONE\n RSUB\nONE WORD 1\n END FIRST\n")
        self.assertFalse(simulate_xe(sic)["ok"])


class TestStepRecords(unittest.TestCase):
    def test_step_shape_and_writes(self):
        sim, syms, _ = run("""SR      START   0
FIRST   LDA     #258
        STA     OUT
        RSUB
OUT     RESW    1
        END     FIRST
""")
        st = sim["steps"][1]
        self.assertEqual(st["text"], "STA OUT")
        self.assertEqual(st["len"], 3)
        self.assertEqual(st["writes"], [{"addr": f"{syms['OUT']:04X}", "hex": "000102"}])
        self.assertEqual(sim["initial_regs"]["PC"], "0000")
        self.assertEqual(sim["initial_regs"]["L"], f"{int(sim['program_end'], 16):06X}")
        self.assertEqual(sim["steps"][0]["len"], 3)


if __name__ == "__main__":
    unittest.main()
