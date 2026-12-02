"""SIC/XE CPU simulator.

Loads the Text records produced by ``assembler_xe`` into 1 MB of memory and
executes them one instruction at a time, recording every step (registers,
memory writes, device I/O) so the UI can step forwards and backwards.

Machine model (Beck, "System Software", ch. 1)
----------------------------------------------
* Registers  A X L B S T (24 bit), F (48-bit floating point), PC (20 bit),
  SW (condition code <, =, >).
* Formats 1, 2, 3 and 4; addressing: simple, immediate (#), indirect (@),
  indexed (,X), PC-relative, base-relative, direct. Standard-SIC encodings
  (n = i = 0, 15-bit address) are executed too.
* Floating point: 1 sign bit, 11-bit exponent (excess 1024), 36-bit fraction,
  value = (-1)^s * 0.f * 2^(e-1024). Arithmetic is done in Python doubles and
  the result is truncated to 36 fraction bits.
* I/O: TD always reports "ready" (SW = '<'). RD reads the next byte of the
  device's input text (0x00 once the text is exhausted, which is the usual
  end-of-record marker for the textbook programs). WD collects bytes in the
  device's output.
* Initial L holds the first address after the program, so ``RSUB`` or
  ``J @RETADR`` out of the main routine "returns to the caller" and stops the
  run cleanly.
* Privileged / system instructions (LPS, SSK, STI, SIO, HIO, SVC) are decoded
  and shown but have no effect. TIO sets SW to '<' (device ready).
"""
from __future__ import annotations

import math

from assembler_xe import OP1, OP2, OP3

MEM_SIZE = 0x100000                      # 1 MB address space
ADDR_MASK = MEM_SIZE - 1
OPS1 = {v: k for k, v in OP1.items()}
OPS2 = {v: k for k, v in OP2.items()}
OPS3 = {v: k for k, v in OP3.items()}

REG_NAMES = {0: "A", 1: "X", 2: "L", 3: "B", 4: "S", 5: "T", 6: "F", 8: "PC", 9: "SW"}
CC_CHAR = {0: "<", 1: "=", 2: ">"}
CHAR_CC = {v: k for k, v in CC_CHAR.items()}

LOADS = {"LDA": "A", "LDX": "X", "LDL": "L", "LDB": "B", "LDS": "S", "LDT": "T"}
STORES = {"STA": "A", "STX": "X", "STL": "L", "STB": "B", "STS": "S", "STT": "T"}
ARITH = {"ADD", "SUB", "MUL", "DIV", "AND", "OR"}
FLOAT_ARITH = {"ADDF", "SUBF", "MULF", "DIVF"}
JUMPS = {"J", "JEQ", "JGT", "JLT"}
PRIVILEGED = {"LPS", "SSK", "STI"}


def s24(v: int) -> int:
    v &= 0xFFFFFF
    return v - 0x1000000 if v & 0x800000 else v


def u24(v: int) -> int:
    return v & 0xFFFFFF


def f48_to_float(v: int) -> float:
    """Decode a 48-bit SIC/XE floating-point word."""
    sign = (v >> 47) & 1
    exp = (v >> 36) & 0x7FF
    frac = v & ((1 << 36) - 1)
    if frac == 0:
        return 0.0
    val = math.ldexp(frac, exp - 1024 - 36)
    return -val if sign else val


def float_to_f48(x: float) -> int:
    """Encode a Python float as a normalised 48-bit SIC/XE word (truncating)."""
    if x == 0 or x != x:
        return 0
    if math.isinf(x):
        raise OverflowError("floating-point overflow")
    sign = 1 if x < 0 else 0
    m, e = math.frexp(abs(x))                       # m in [0.5, 1)
    frac = int(m * (1 << 36))
    exp = e + 1024
    if exp <= 0:
        return 0                                    # underflow -> 0
    if exp > 2047:
        raise OverflowError("floating-point overflow")
    return (sign << 47) | (exp << 36) | frac


class Stop(Exception):
    """Raised by an instruction to end the run with a message."""


def simulate_xe(result: dict, max_steps: int = 20000, inputs: dict | None = None) -> dict:
    """Run an assembled SIC/XE program.

    ``result``  - dictionary returned by ``assemble(source, "xe")``.
    ``inputs``  - optional ``{"F1": "text", ...}``: bytes served by RD per device.
    """
    if not result.get("success"):
        return {"ok": False, "error": "Fix assembly errors before running the program."}
    if result.get("mode") != "xe":
        return {"ok": False, "error": "simulate_xe needs a program assembled in SIC/XE mode."}

    mem = bytearray(MEM_SIZE)
    for rec in result["hte"]:
        if rec.startswith("T"):
            p = rec.split("^")
            data = bytes.fromhex("".join(p[3:]))
            a = int(p[1], 16)
            mem[a:a + len(data)] = data

    prog = result["program"]
    start = int(prog["start"], 16)
    end = start + int(prog["length"], 16)
    entry = int(prog["entry"], 16)
    # Only relocatable symbols name addresses; EQU constants (type "A") would be misleading.
    equ_lines = {st["line"] for st in result.get("statements", []) if st.get("op") == "EQU"}
    names = {}
    # Real labels first, so an EQU that shares an address (BUFEND EQU *) never hides a label.
    for s in sorted(result["symtab"], key=lambda s: s["line"] in equ_lines):
        if s.get("type") != "A":
            names.setdefault(int(s["address"], 16), s["symbol"])
    image = bytes(mem)

    in_buf = {}
    for dev, text in (inputs or {}).items():
        in_buf[int(dev, 16) & 0xFF] = [bytearray(str(text).encode("utf-8", "replace")), 0]
    out_buf: dict[int, bytearray] = {}

    R = {"A": 0, "X": 0, "L": end & ADDR_MASK, "B": 0, "S": 0, "T": 0, "F": 0, "PC": entry, "CC": 1}
    initial_L = R["L"]
    steps: list[dict] = []
    writes_all: list[tuple[int, int]] = []
    halt = f"Step limit reached ({max_steps} steps)"

    # ------------------------------------------------------------- helpers
    def snap() -> dict:
        return {
            "A": f"{u24(R['A']):06X}", "X": f"{u24(R['X']):06X}", "L": f"{u24(R['L']):06X}",
            "B": f"{u24(R['B']):06X}", "S": f"{u24(R['S']):06X}", "T": f"{u24(R['T']):06X}",
            "F": f"{R['F']:012X}", "PC": f"{R['PC']:04X}", "SW": CC_CHAR[R["CC"]],
            "Fd": f"{f48_to_float(R['F']):.10g}",
        }

    initial_regs = snap()

    def rd(a: int) -> int:
        a &= ADDR_MASK
        return (mem[a] << 16) | (mem[(a + 1) & ADDR_MASK] << 8) | mem[(a + 2) & ADDR_MASK]

    def rd48(a: int) -> int:
        return (rd(a) << 24) | rd(a + 3)

    def get_reg(n: int) -> int:
        if n not in REG_NAMES:
            raise Stop(f"Stopped: invalid register number {n}")
        name = REG_NAMES[n]
        if name == "PC":
            return R["PC"]
        if name == "SW":
            return R["CC"] << 16
        return R[name]

    def set_reg(n: int, v: int) -> None:
        if n not in REG_NAMES:
            raise Stop(f"Stopped: invalid register number {n}")
        name = REG_NAMES[n]
        if name == "PC":
            R["PC"] = v & ADDR_MASK
        elif name == "SW":
            R["CC"] = min((v >> 16) & 3, 2)
        elif name == "F":
            R["F"] = v & 0xFFFFFFFFFFFF
        else:
            R[name] = u24(v)

    def get_reg24(n: int) -> int:
        if n == 6:
            raise Stop("Stopped: register F cannot be used by this instruction")
        return get_reg(n)

    def compare(left: int, right: int) -> None:
        R["CC"] = 0 if left < right else (1 if left == right else 2)

    def trunc_div(a: int, b: int) -> int:
        q = abs(a) // abs(b)
        return q if (a < 0) == (b < 0) else -q

    def symname(a: int) -> str:
        return names.get(a, f"{a:04X}")

    # ------------------------------------------------------------- main loop
    for n in range(1, max_steps + 1):
        pc = R["PC"]
        writes: list[dict] = []
        io: list[dict] = []
        stop = None
        text, length, ea = "?", 1, pc

        def put(a: int, data: bytes) -> None:
            a &= ADDR_MASK
            for i, b in enumerate(data):
                mem[(a + i) & ADDR_MASK] = b
            writes.append({"addr": f"{a:04X}", "hex": data.hex().upper()})
            writes_all.append((a, len(data)))

        try:
            if pc + 2 > ADDR_MASK:
                halt = "PC left memory"
                break
            b0 = mem[pc]

            # ---------------------------------------------------- format 1
            if b0 in OPS1:
                name, length, text, ea = OPS1[b0], 1, OPS1[b0], pc
                if name == "FIX":
                    R["A"] = u24(int(f48_to_float(R["F"])))
                elif name == "FLOAT":
                    R["F"] = float_to_f48(float(s24(R["A"])))
                elif name == "NORM":
                    R["F"] = float_to_f48(f48_to_float(R["F"]))
                elif name == "TIO":
                    R["CC"] = 0
                # SIO / HIO: accepted, no effect
                R["PC"] = pc + 1

            # ---------------------------------------------------- format 2
            elif b0 in OPS2:
                name, length, ea = OPS2[b0], 2, pc
                b1 = mem[pc + 1]
                r1, r2 = b1 >> 4, b1 & 0xF
                R["PC"] = pc + 2
                if name == "CLEAR":
                    set_reg(r1, 0)
                    text = f"CLEAR {REG_NAMES.get(r1, r1)}"
                elif name == "TIXR":
                    R["X"] = u24(s24(R["X"]) + 1)
                    compare(s24(R["X"]), s24(get_reg24(r1)))
                    text = f"TIXR {REG_NAMES.get(r1, r1)}"
                elif name == "SVC":
                    text = f"SVC {r1}  (system call - ignored)"
                elif name in ("SHIFTL", "SHIFTR"):
                    cnt = r2 + 1
                    v = u24(get_reg24(r1))
                    if name == "SHIFTL":
                        v = ((v << cnt) | (v >> (24 - cnt))) & 0xFFFFFF       # circular left
                    else:
                        v = u24(s24(v) >> cnt)                                 # arithmetic right
                    set_reg(r1, v)
                    text = f"{name} {REG_NAMES.get(r1, r1)},{cnt}"
                else:                                   # ADDR SUBR MULR DIVR COMPR RMO
                    src, dst = get_reg24(r1), get_reg24(r2)
                    if name == "RMO":
                        set_reg(r2, src)
                    elif name == "COMPR":
                        compare(s24(src), s24(dst))
                    elif name == "ADDR":
                        set_reg(r2, s24(dst) + s24(src))
                    elif name == "SUBR":
                        set_reg(r2, s24(dst) - s24(src))
                    elif name == "MULR":
                        set_reg(r2, s24(dst) * s24(src))
                    elif name == "DIVR":
                        if s24(src) == 0:
                            raise Stop(f"Stopped: division by zero at {pc:04X}")
                        set_reg(r2, trunc_div(s24(dst), s24(src)))
                    text = f"{name} {REG_NAMES.get(r1, r1)},{REG_NAMES.get(r2, r2)}"

            # ------------------------------------------------- format 3 / 4 / SIC
            elif (b0 & 0xFC) in OPS3:
                name = OPS3[b0 & 0xFC]
                text = name
                b1, b2 = mem[pc + 1], mem[pc + 2]
                if b0 == 0 and b1 == 0 and b2 == 0:
                    raise Stop(f"Stopped: executed 000000 at {pc:04X} - PC ran into empty memory "
                               "(missing RSUB / J to the end?)")
                ni = b0 & 3
                x = (b1 >> 7) & 1
                if ni == 0:                                   # standard SIC
                    length, ta, mode, e = 3, ((b1 & 0x7F) << 8) | b2, "sic", 0
                    nxt = pc + 3
                    if x:
                        ta += s24(R["X"])
                else:
                    bb, p, e = (b1 >> 6) & 1, (b1 >> 5) & 1, (b1 >> 4) & 1
                    if bb and p:
                        raise Stop(f"Stopped: b and p flags are both set at {pc:04X}")
                    if e:
                        length, disp, bits = 4, ((b1 & 0xF) << 16) | (b2 << 8) | mem[pc + 3], 20
                    else:
                        length, disp, bits = 3, ((b1 & 0xF) << 8) | b2, 12
                    nxt = pc + length
                    if p:
                        d = disp - (1 << bits) if disp >= (1 << (bits - 1)) else disp
                        ta = nxt + d
                    elif bb:
                        ta = u24(R["B"]) + disp
                    else:
                        ta = disp
                    base_ta = ta & ADDR_MASK                   # target before indexing (for the listing)
                    if x:
                        ta += s24(R["X"])
                    mode = {3: "simple", 1: "immediate", 2: "indirect"}[ni]
                if ni == 0:
                    base_ta = ((b1 & 0x7F) << 8 | b2) & ADDR_MASK
                ta &= ADDR_MASK
                R["PC"] = nxt & ADDR_MASK
                imm = mode == "immediate"
                ea = rd(ta) & ADDR_MASK if mode == "indirect" else ta   # the address the operand lives at

                def value() -> int:                           # 24-bit operand
                    return ta if imm else rd(ea)

                def need_memory() -> None:
                    if imm:
                        raise Stop(f"Stopped: {name} cannot use immediate addressing (line at {pc:04X})")

                if name in LOADS:
                    R[LOADS[name]] = u24(value())
                elif name == "LDCH":
                    byte = (ta & 0xFF) if imm else mem[ea]
                    R["A"] = (u24(R["A"]) & 0xFFFF00) | byte
                elif name == "LDF":
                    need_memory()
                    R["F"] = rd48(ea)
                elif name in STORES:
                    need_memory()
                    put(ea, u24(R[STORES[name]]).to_bytes(3, "big"))
                elif name == "STCH":
                    need_memory()
                    put(ea, bytes([R["A"] & 0xFF]))
                elif name == "STF":
                    need_memory()
                    put(ea, R["F"].to_bytes(6, "big"))
                elif name == "STSW":
                    need_memory()
                    put(ea, (R["CC"] << 16).to_bytes(3, "big"))
                elif name in ARITH:
                    m, a = s24(value()), s24(R["A"])
                    if name == "ADD":
                        R["A"] = u24(a + m)
                    elif name == "SUB":
                        R["A"] = u24(a - m)
                    elif name == "MUL":
                        R["A"] = u24(a * m)
                    elif name == "DIV":
                        if m == 0:
                            raise Stop(f"Stopped: division by zero at {pc:04X}")
                        R["A"] = u24(trunc_div(a, m))
                    elif name == "AND":
                        R["A"] = u24(R["A"] & value())
                    else:
                        R["A"] = u24(R["A"] | value())
                elif name == "COMP":
                    compare(s24(R["A"]), s24(value()))
                elif name == "TIX":
                    R["X"] = u24(s24(R["X"]) + 1)
                    compare(s24(R["X"]), s24(value()))
                elif name in FLOAT_ARITH or name == "COMPF":
                    need_memory()
                    f, m = f48_to_float(R["F"]), f48_to_float(rd48(ea))
                    if name == "COMPF":
                        R["CC"] = 0 if f < m else (1 if f == m else 2)
                    else:
                        if name == "DIVF" and m == 0:
                            raise Stop(f"Stopped: floating-point division by zero at {pc:04X}")
                        try:
                            R["F"] = float_to_f48({"ADDF": f + m, "SUBF": f - m, "MULF": f * m,
                                                   "DIVF": f / m if m else 0.0}[name])
                        except OverflowError:
                            raise Stop(f"Stopped: floating-point overflow at {pc:04X}")
                elif name in JUMPS:
                    take = {"J": True, "JEQ": R["CC"] == 1, "JLT": R["CC"] == 0, "JGT": R["CC"] == 2}[name]
                    if take:
                        if name == "J" and ea == pc:
                            stop = f"Stopped: J at {pc:04X} jumps to itself (halt loop)"
                        R["PC"] = ea
                elif name == "JSUB":
                    R["L"] = nxt & ADDR_MASK
                    R["PC"] = ea
                elif name == "RSUB":
                    R["PC"] = R["L"] & ADDR_MASK
                elif name in ("RD", "WD", "TD"):
                    dev = (ta & 0xFF) if imm else mem[ea]
                    if name == "TD":
                        R["CC"] = 0                              # device ready
                    elif name == "RD":
                        buf = in_buf.get(dev)
                        if buf and buf[1] < len(buf[0]):
                            byte = buf[0][buf[1]]
                            buf[1] += 1
                        else:
                            byte = 0
                        R["A"] = (u24(R["A"]) & 0xFFFF00) | byte
                        io.append({"dev": f"{dev:02X}", "dir": "in", "byte": byte})
                    else:
                        byte = R["A"] & 0xFF
                        out_buf.setdefault(dev, bytearray()).append(byte)
                        io.append({"dev": f"{dev:02X}", "dir": "out", "byte": byte})
                # LPS / SSK / STI: privileged, accepted with no effect

                # -------- disassembly text
                if name == "RSUB":
                    text = "RSUB"
                else:
                    if imm and not e and not ((b1 >> 6) & 1 or (b1 >> 5) & 1):
                        opnd = "#" + str(base_ta)                              # plain constant
                    else:
                        opnd = ("#" if imm else "@" if mode == "indirect" else "") + symname(base_ta)
                    if x:
                        opnd += ",X"
                    text = ("+" if e else "") + f"{name} {opnd}"
                    if name in PRIVILEGED:
                        text += "  (privileged - ignored)"
            else:
                raise Stop(f"Stopped: byte {b0:02X} at {pc:04X} is not an instruction")

        except Stop as s:
            stop = str(s)
        except IndexError:
            stop, text, length, ea = "PC left memory", "?", 1, pc

        if stop is None and R["PC"] == initial_L and R["PC"] != pc:
            stop = "Program finished: control returned to the caller (PC = initial L)"

        steps.append({"step": n, "pc": f"{pc:04X}", "text": text, "len": length, "ea": f"{ea:04X}",
                      "regs": snap(), "writes": writes, "io": io})
        if stop:
            halt = stop
            break

    # ------------------------------------------------------------- memory view
    lo, hi = start, end
    for a, ln in writes_all:
        if a >= start and a + ln <= end + 0x1000:
            hi = max(hi, a + ln)
        elif a < start and start - a <= 0x1000:
            lo = min(lo, a)
    outputs = {f"{d:02X}": bytes(b).decode("latin-1") for d, b in out_buf.items()}
    return {
        "ok": True, "mode": "xe", "halt": halt, "start": f"{lo:04X}", "end": f"{hi:04X}",
        "program_start": f"{start:04X}", "program_end": f"{end:04X}",
        "initial_memory": image[lo:hi].hex().upper(),
        "initial_regs": initial_regs,
        "steps": steps,
        "output": outputs,
    }
