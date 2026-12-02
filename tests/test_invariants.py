"""Randomized invariant tests.

Random valid SIC programs are generated. The LOCCTR/size of every statement is
computed INDEPENDENTLY by the generator (not by the assembler), then the
assembler's SYMTAB, listing, and HTE records are checked against it.
Seeded, so failures are reproducible.
"""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from assembler import assemble  # noqa: E402

OPS = {"LDA": 0x00, "STA": 0x0C, "LDX": 0x04, "ADD": 0x18, "COMP": 0x28, "TIX": 0x2C, "JLT": 0x38}


def gen_program(rng):
    """Return (source, expected) where expected holds independently computed facts."""
    start = rng.randrange(0, 0x4000)
    n = rng.randrange(3, 40)
    labels = [f"L{i}" for i in range(n)]
    stmts = []      # dicts: label, op, operand, size, obj-or-None
    for i in range(n):
        kind = rng.choice(["instr"] * 5 + ["word", "bytec", "bytex", "resw", "resb"])
        s = {"label": labels[i], "kind": kind}
        if kind == "instr":
            s.update(op=rng.choice(list(OPS)), size=3)
            tgt = rng.choice(labels)                      # forward AND backward refs
            idx = rng.random() < 0.3
            s["tgt"], s["idx"] = tgt, idx
            s["operand"] = tgt + (",X" if idx else "")
        elif kind == "word":
            v = rng.choice([0, 1, -1, 255, 16777215, -8388608, rng.randrange(0, 1 << 24)])
            s.update(op="WORD", operand=str(v), size=3, obj=f"{v & 0xFFFFFF:06X}")
        elif kind == "bytec":
            text = "".join(rng.choice("ABCXYZ0129") for _ in range(rng.randrange(1, 45)))
            s.update(op="BYTE", operand=f"C'{text}'", size=len(text), obj=text.encode().hex().upper())
        elif kind == "bytex":
            hx = "".join(rng.choice("0123456789ABCDEF") for _ in range(2 * rng.randrange(1, 12)))
            s.update(op="BYTE", operand=f"X'{hx}'", size=len(hx) // 2, obj=hx)
        elif kind == "resw":
            c = rng.randrange(1, 6)
            s.update(op="RESW", operand=str(c), size=3 * c)
        else:
            c = rng.randrange(1, 20)
            s.update(op="RESB", operand=str(c), size=c)
        stmts.append(s)
    loc = start
    for s in stmts:
        s["loc"] = loc
        loc += s["size"]
    total = loc - start
    if loc >= 0x8000:
        return None
    sym = {s["label"]: s["loc"] for s in stmts}
    for s in stmts:
        if s["kind"] == "instr":
            addr = sym[s["tgt"]] | (0x8000 if s["idx"] else 0)
            s["obj"] = f"{OPS[s['op']]:02X}{addr:04X}"
    src = f"PROG START {start:X}\n" + "".join(
        f"{s['label']:<7} {s['op']:<5} {s['operand']}\n" for s in stmts) + "        END\n"
    return src, {"start": start, "length": total, "stmts": stmts, "sym": sym}


class InvariantTests(unittest.TestCase):
    def test_random_programs(self):
        rng = random.Random(3502)
        checked = 0
        for _ in range(400):
            g = gen_program(rng)
            if g is None:
                continue
            src, exp = g
            r = assemble(src)
            self.assertTrue(r["success"], (src, r["diagnostics"]))
            checked += 1

            # SYMTAB matches independent LOCCTR
            got = {s["symbol"]: int(s["address"], 16) for s in r["symtab"]}
            self.assertEqual(got, exp["sym"], src)

            # Header
            h = r["hte"][0].split("^")
            self.assertEqual(int(h[1 + 1], 16), exp["start"])
            self.assertEqual(int(h[3], 16), exp["length"], src)

            # Text records: <=30 bytes, length field correct, ascending, no overlap
            covered = {}
            prev_end = -1
            for rec in r["hte"][1:-1]:
                f = rec.split("^")
                self.assertEqual(f[0], "T")
                addr, ln = int(f[1], 16), int(f[2], 16)
                body = "".join(f[3:])
                self.assertLessEqual(ln, 30, rec)
                self.assertEqual(len(body), 2 * ln, rec)
                self.assertGreaterEqual(addr, prev_end, "overlap/out of order")
                for i in range(ln):
                    covered[addr + i] = body[2 * i:2 * i + 2]
                prev_end = addr + ln

            # Exactly the bytes of non-reserved statements are covered, with right values
            want = {}
            for s in exp["stmts"]:
                if s["kind"] in ("resw", "resb"):
                    continue
                for i in range(s["size"]):
                    want[s["loc"] + i] = s["obj"][2 * i:2 * i + 2]
            self.assertEqual(covered, want, src)

            # Reserved storage is never inside a Text record
            for s in exp["stmts"]:
                if s["kind"] in ("resw", "resb"):
                    for i in range(s["size"]):
                        self.assertNotIn(s["loc"] + i, covered)

            self.assertEqual(r["hte"][-1], f"E^{exp['start']:06X}")
        self.assertGreater(checked, 300)


if __name__ == "__main__":
    unittest.main()
