""" feature: a small standard-SIC CPU simulator.
It loads the generated Text records into 32 KB of memory and executes them,
recording every step so the UI can step forwards/backwards.
I/O instructions (TD/RD/WD) are not part of the assembler, so they are not simulated.
"""
from __future__ import annotations

from assembler import OPTAB

OPNAMES = {v: k for k, v in OPTAB.items()}
MEM = 0x8000


def s24(v: int) -> int:
    v &= 0xFFFFFF
    return v - 0x1000000 if v & 0x800000 else v


def u24(v: int) -> int:
    return v & 0xFFFFFF


def simulate(result: dict, max_steps: int = 2000) -> dict:
    if not result["success"]:
        return {"ok": False, "error": "Fix assembly errors before running the program."}

    mem = bytearray(MEM)
    for rec in result["hte"]:
        if rec.startswith("T"):
            p = rec.split("^")
            data = bytes.fromhex("".join(p[3:]))
            a = int(p[1], 16)
            mem[a:a + len(data)] = data

    start = int(result["program"]["start"], 16)
    end = int(result["program"]["end"], 16)
    names = {int(s["address"], 16): s["symbol"] for s in result["symtab"]}
    init_mem = bytes(mem[start:end]).hex().upper()

    R = {"A": 0, "X": 0, "L": 0, "PC": int(result["program"]["entry"], 16), "SW": "="}
    steps, halt, hi = [], "Step limit reached", end

    def snap():
        return {"A": u24(R["A"]), "X": u24(R["X"]), "L": u24(R["L"]), "PC": R["PC"], "SW": R["SW"]}

    def rd(a):
        return u24((mem[a] << 16) | (mem[(a + 1) % MEM] << 8) | mem[(a + 2) % MEM])

    for n in range(1, max_steps + 1):
        pc = R["PC"]
        if pc + 2 >= MEM:
            halt = "PC left memory"
            break
        op = mem[pc]
        if op not in OPNAMES:
            halt = f"Stopped: byte {op:02X} at {pc:04X} is not an instruction"
            break
        name = OPNAMES[op]
        indexed = bool(mem[pc + 1] & 0x80)
        addr = ((mem[pc + 1] & 0x7F) << 8) | mem[pc + 2]
        ta = (addr + (s24(R["X"]) if indexed else 0)) & 0x7FFF
        R["PC"] = pc + 3
        writes = []

        def put(a, data):
            nonlocal hi
            for i, b in enumerate(data):
                mem[(a + i) % MEM] = b
            writes.append({"addr": f"{a:04X}", "hex": data.hex().upper()})
            hi = max(hi, a + len(data))

        stop = None
        if name == "LDA": R["A"] = rd(ta)
        elif name == "LDX": R["X"] = rd(ta)
        elif name == "LDL": R["L"] = rd(ta)
        elif name == "LDCH": R["A"] = (u24(R["A"]) & 0xFFFF00) | mem[ta]
        elif name == "STA": put(ta, u24(R["A"]).to_bytes(3, "big"))
        elif name == "STX": put(ta, u24(R["X"]).to_bytes(3, "big"))
        elif name == "STL": put(ta, u24(R["L"]).to_bytes(3, "big"))
        elif name == "STCH": put(ta, bytes([R["A"] & 0xFF]))
        elif name == "ADD": R["A"] = u24(s24(R["A"]) + s24(rd(ta)))
        elif name == "SUB": R["A"] = u24(s24(R["A"]) - s24(rd(ta)))
        elif name == "MUL": R["A"] = u24(s24(R["A"]) * s24(rd(ta)))
        elif name == "DIV":
            d = s24(rd(ta))
            if d == 0:
                stop = f"Stopped: division by zero at {pc:04X}"
            else:
                R["A"] = u24(int(s24(R["A"]) / d))
        elif name == "AND": R["A"] = R["A"] & rd(ta)
        elif name == "OR": R["A"] = R["A"] | rd(ta)
        elif name in ("COMP", "TIX"):
            if name == "TIX":
                R["X"] = u24(s24(R["X"]) + 1)
            left = s24(R["A"] if name == "COMP" else R["X"])
            right = s24(rd(ta))
            R["SW"] = "<" if left < right else ("=" if left == right else ">")
        elif name == "J":
            if ta == pc:
                stop = f"Stopped: J at {pc:04X} jumps to itself (halt loop)"
            R["PC"] = ta
        elif name in ("JEQ", "JGT", "JLT"):
            if R["SW"] == {"JEQ": "=", "JGT": ">", "JLT": "<"}[name]:
                R["PC"] = ta
        elif name == "JSUB":
            R["L"], R["PC"] = pc + 3, ta
        elif name == "RSUB":
            if R["L"] == 0:
                stop = "Program finished: RSUB with L = 0"
            R["PC"] = R["L"]

        text = name if name == "RSUB" else f"{name} {names.get(addr, f'{addr:04X}')}" + (",X" if indexed else "")
        steps.append({"step": n, "pc": f"{pc:04X}", "text": text, "ea": f"{ta:04X}",
                      "regs": snap(), "writes": writes})
        if stop:
            halt = stop
            break

    fmt = lambda r: {k: (f"{v:06X}" if k in "AXL" else (f"{v:04X}" if k == "PC" else v)) for k, v in r.items()}
    for s in steps:
        s["regs"] = fmt(s["regs"])
    return {
        "ok": True, "halt": halt, "start": f"{start:04X}", "end": f"{hi:04X}",
        "initial_memory": init_mem + "00" * (hi - end),
        "initial_regs": fmt({"A": 0, "X": 0, "L": 0, "PC": int(result["program"]["entry"], 16), "SW": "="}),
        "steps": steps,
    }
