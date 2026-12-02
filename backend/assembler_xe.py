"""SIC/XE two-pass assembler (selected with ``--mode xe``).

Standard SIC stays in ``assembler.py`` and remains the default. This module
reuses its small helpers (``parse_byte``, ``parse_word``, ``did_you_mean``) and
returns a result dictionary of the same shape, so the SIC formatters
(symtab / listing / object code / diagnostics) work on it unchanged.

Supported
---------
* Formats 1, 2, 3 and 4 (``+`` prefix) - the complete SIC/XE instruction set.
* Addressing: simple, immediate ``#``, indirect ``@``, indexed ``,X``,
  PC-relative, base-relative, direct (format 4 / absolute values).
* Directives: START END BYTE WORD RESB RESW BASE NOBASE EQU LTORG.
* Literals (``=C'..'``, ``=X'..'``, ``=decimal``) with a literal pool placed at
  LTORG / END.
* Expressions with ``+ - * /``, parentheses, ``*`` (location counter) and
  relative/absolute tracking (relative - relative = absolute).
* HTE records plus Modification (M) records for relocatable format-4 operands.

Not supported: control sections / linking (CSECT EXTDEF EXTREF), ORG, USE.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from assembler import AsmError, did_you_mean, parse_byte, parse_word

TEXT_MAX = 30
MAX_ADDR = 0xFFFFF                      # SIC/XE: 1 MB address space

OP3 = {  # format 3/4: mnemonic -> opcode
    "ADD": 0x18, "ADDF": 0x58, "AND": 0x40, "COMP": 0x28, "COMPF": 0x88, "DIV": 0x24,
    "DIVF": 0x64, "J": 0x3C, "JEQ": 0x30, "JGT": 0x34, "JLT": 0x38, "JSUB": 0x48,
    "LDA": 0x00, "LDB": 0x68, "LDCH": 0x50, "LDF": 0x70, "LDL": 0x08, "LDS": 0x6C,
    "LDT": 0x74, "LDX": 0x04, "LPS": 0xD0, "MUL": 0x20, "MULF": 0x60, "OR": 0x44,
    "RD": 0xD8, "RSUB": 0x4C, "SSK": 0xEC, "STA": 0x0C, "STB": 0x78, "STCH": 0x54,
    "STF": 0x80, "STI": 0xD4, "STL": 0x14, "STS": 0x7C, "STSW": 0xE8, "STT": 0x84,
    "STX": 0x10, "SUB": 0x1C, "SUBF": 0x5C, "TD": 0xE0, "TIX": 0x2C, "WD": 0xDC,
}
OP2 = {
    "ADDR": 0x90, "CLEAR": 0xB4, "COMPR": 0xA0, "DIVR": 0x9C, "MULR": 0x98, "RMO": 0xAC,
    "SHIFTL": 0xA4, "SHIFTR": 0xA8, "SUBR": 0x94, "SVC": 0xB0, "TIXR": 0xB8,
}
OP1 = {"FIX": 0xC4, "FLOAT": 0xC0, "HIO": 0xF4, "NORM": 0xC8, "SIO": 0xF0, "TIO": 0xF8}
DIRECTIVES = {"START", "END", "BYTE", "WORD", "RESB", "RESW", "BASE", "NOBASE", "EQU", "LTORG"}
UNSUPPORTED_DIRECTIVES = {"CSECT", "EXTDEF", "EXTREF", "ORG", "USE"}
REGS = {"A": 0, "X": 1, "L": 2, "B": 3, "S": 4, "T": 5, "F": 6, "PC": 8, "SW": 9}
KNOWN_OPS = set(OP3) | set(OP2) | set(OP1) | DIRECTIVES | UNSUPPORTED_DIRECTIVES

LABEL_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,5}$")
ITEM = r"=?[CcXx]'[^']*'|[^\s,]+"
OPND_RE = re.compile(rf"(?:{ITEM})(?:\s*,\s*(?:{ITEM}))*")
ITEM_RE = re.compile(ITEM)
KEEP_CASE_RE = re.compile(r"(=?[Cc]'[^']*')")


class XEError(Exception):
    def __init__(self, code: str, msg: str, hint: str = ""):
        super().__init__(msg)
        self.code, self.msg, self.hint = code, msg, hint


@dataclass
class Row:
    line: int
    raw: str
    kind: str = "stmt"                  # blank | comment | stmt
    label: str = ""
    op: str = ""
    plus: bool = False
    operand: str = ""
    items: list = field(default_factory=list)
    error: tuple | None = None          # (code, message, hint) found while parsing
    loc: int | None = None
    size: int = 0
    obj: str = ""
    note: str = ""
    valid: bool = True
    literal: str | None = None          # set on literal-pool pseudo rows


def _upper_keep_c(s: str) -> str:
    def fix(p):
        if KEEP_CASE_RE.fullmatch(p):               # keep the text of C'..' but normalise the prefix
            i = p.index("'")
            return p[:i].upper() + p[i:]
        return p.upper()
    return "".join(fix(p) for p in KEEP_CASE_RE.split(s))


def parse_line(n: int, raw: str) -> Row:
    raw = raw.rstrip("\r\n")
    row = Row(n, raw)
    text = raw.expandtabs(8)
    if not text.strip():
        row.kind = "blank"
        return row
    if text.lstrip().startswith("."):
        row.kind = "comment"
        return row
    if not text[0].isspace():
        parts = text.split(None, 1)
        first = parts[0].upper().lstrip("+")
        second = parts[1].split(None, 1)[0].upper().lstrip("+") if len(parts) > 1 else ""
        if first in KNOWN_OPS and second not in KNOWN_OPS:
            rest = text
        else:
            row.label = parts[0].upper()
            rest = parts[1] if len(parts) > 1 else ""
    else:
        rest = text
    rest = rest.strip()
    if not rest:
        row.error = ("MISSING_OPCODE", "Missing operation code", "Add an instruction or directive after the label.")
        return row
    m = re.match(r"(\S+)\s*(.*)$", rest)
    tok, remainder = m.group(1).upper(), m.group(2)
    row.plus = tok.startswith("+")
    row.op = tok.lstrip("+")
    if row.label and not LABEL_RE.match(row.label):
        row.error = ("INVALID_LABEL", f"Invalid label '{row.label}'",
                     "Labels are 1-6 characters: a letter first, then letters, digits or underscore.")
    if remainder and not remainder.startswith("."):
        mo = OPND_RE.match(remainder)
        if not mo:
            row.error = row.error or ("SYNTAX_ERROR", f"Cannot read operand '{remainder}'",
                                      "Write operands as SYMBOL, #VALUE, @SYMBOL, SYMBOL,X or REG,REG.")
        else:
            row.operand = _upper_keep_c(mo.group(0))
            row.items = ITEM_RE.findall(row.operand)
            tail = remainder[mo.end():].strip()
            if tail and not tail.startswith(".") and not row.error:
                row.error = ("SYNTAX_ERROR", f"Unexpected text '{tail}' after the operand",
                             "Separate operands with a comma and no spaces inside expressions; start comments with '.'.")
    return row


class XEAssembler:
    def __init__(self, source: str):
        self.lines = source.splitlines()
        self.parsed = [parse_line(i + 1, ln) for i, ln in enumerate(self.lines)]
        self.rows: list[Row] = []
        self.symtab: dict[str, tuple[int, str, int]] = {}    # name -> (value, 'R'|'A', line)
        self.litpool: dict[str, dict] = {}                   # key -> {hex, addr, line}
        self.diags: list[dict] = []
        self.name, self.start, self.locctr, self.length = "NONAME", 0, 0, 0
        self.entry = 0
        self.base: int | None = None
        self.emit: list[tuple] = []                          # ('code', loc, hex) | ('gap',)
        self.mods: list[int] = []
        self.trace1: list[dict] = []
        self.trace2: list[dict] = []

    # ------------------------------------------------------------------ diagnostics
    def diag(self, line, code, msg, pas, hint="", sev="error"):
        src = self.lines[line - 1].strip() if 1 <= line <= len(self.lines) else ""
        self.diags.append({"line": line, "source": src, "code": code, "message": msg, "pass": pas,
                           "severity": sev, "suggestion": hint or "Check the statement syntax."})

    # ------------------------------------------------------------------ expressions
    def eval(self, text: str, star: int, pas: int):
        """Evaluate an expression -> (value, relative_count). relative_count is 0 (absolute) or 1."""
        toks = re.findall(r"\d+|[A-Za-z_][A-Za-z0-9_]*|\S", text)
        pos = 0

        def peek():
            return toks[pos] if pos < len(toks) else None

        def take():
            nonlocal pos
            pos += 1
            return toks[pos - 1]

        def factor():
            t = peek()
            if t is None:
                raise XEError("SYNTAX_ERROR", f"Incomplete expression '{text}'")
            if t == "-":
                take()
                v, r = factor()
                return -v, -r
            if t == "(":
                take()
                v = expr()
                if peek() != ")":
                    raise XEError("SYNTAX_ERROR", f"Missing ')' in '{text}'")
                take()
                return v
            if t == "*":
                take()
                return star, 1
            take()
            if t.isdigit():
                return int(t), 0
            if re.fullmatch(r"[A-Za-z_]\w*", t):
                s = t.upper()
                if s not in self.symtab:
                    raise XEError("UNDEFINED_SYMBOL", f"Undefined symbol '{s}'",
                                  "Define the symbol with a label, or correct the spelling."
                                  + did_you_mean(s, self.symtab)
                                  + (" EQU/START operands must use symbols defined earlier." if pas == 1 else ""))
                val, typ, _ = self.symtab[s]
                return val, 1 if typ == "R" else 0
            raise XEError("SYNTAX_ERROR", f"Unexpected '{t}' in expression '{text}'")

        def term():
            v, r = factor()
            while peek() in ("*", "/"):
                op = take()
                v2, r2 = factor()
                if r or r2:
                    raise XEError("INVALID_EXPRESSION", "Relative symbols cannot be multiplied or divided",
                                  "Only absolute values may be used with * and /.")
                if op == "/":
                    if v2 == 0:
                        raise XEError("INVALID_EXPRESSION", "Division by zero")
                    v = int(v / v2)
                else:
                    v *= v2
            return v, r

        def expr():
            v, r = term()
            while peek() in ("+", "-"):
                op = take()
                v2, r2 = term()
                v, r = (v + v2, r + r2) if op == "+" else (v - v2, r - r2)
            return v, r

        v, r = expr()
        if pos != len(toks):
            raise XEError("SYNTAX_ERROR", f"Unexpected '{toks[pos]}' in expression '{text}'")
        if r not in (0, 1):
            raise XEError("INVALID_EXPRESSION", f"Expression '{text}' is neither absolute nor relative",
                          "Subtract two relative symbols to get an absolute value.")
        return v, r

    # ------------------------------------------------------------------ literals
    def _add_literal(self, lit: str, line: int):
        if lit in self.litpool:
            return
        body = lit[1:]
        if body[:2] not in ("C'", "X'") and not re.fullmatch(r"-?\d+", body):
            raise XEError("INVALID_LITERAL", f"Invalid literal '{lit}'",
                          "Literals are =C'text', =X'hex' (even digits) or =decimal, e.g. =C'EOF', =X'05', =3.")
        try:
            if body[:2] in ("C'", "X'"):
                hx = parse_byte(body)
            else:
                hx = parse_word(body)
        except AsmError as e:
            raise XEError(e.code, e.msg, e.hint or "") from None
        self.litpool[lit] = {"hex": hx, "addr": None, "line": line}

    def _flush_pool(self, line: int):
        for lit, d in self.litpool.items():
            if d["addr"] is None:
                d["addr"] = self.locctr
                pseudo = Row(line, f"*       {lit}", label="*", op=lit, literal=lit)
                pseudo.loc, pseudo.size, pseudo.obj = self.locctr, len(d["hex"]) // 2, d["hex"]
                pseudo.note = "literal pool entry"
                self.rows.append(pseudo)
                self.trace1.append({"line": line, "loc": f"{self.locctr:04X}", "text": pseudo.raw,
                                    "action": f"literal {lit} placed at {self.locctr:04X} ({pseudo.size} bytes)",
                                    "locctr": f"{self.locctr + pseudo.size:04X}"})
                self.locctr += pseudo.size

    # ------------------------------------------------------------------ pass 1
    def pass1(self):
        first, ended = True, False
        for row in self.parsed:
            self.rows.append(row)
            if row.kind != "stmt":
                continue
            if ended:
                self.diag(row.line, "INVALID_DIRECTIVE_ORDER", "Statement after END is ignored", 1,
                          "Remove statements after END.", "warning")
                row.valid, row.loc = False, None
                continue
            if first and row.op != "START":
                self.diag(row.line, "MISSING_START_DIRECTIVE",
                          "Program does not begin with START; assuming address 0000 and name NONAME", 1,
                          "Begin the program with: NAME START address.", "warning")
            row.loc = self.locctr
            action = ""
            try:
                if row.error:
                    row.valid = False
                    code, msg, hint = row.error
                    self.diag(row.line, code, msg, 1, hint)
                    # keep going so one bad line does not cascade into more errors
                    if not row.op:
                        continue
                if row.op == "START":
                    action = self._start(row, first)
                elif row.op == "END":
                    ended = True
                    self._flush_pool(row.line)
                    self.length = self.locctr - self.start
                    action = "END: literal pool flushed; stop Pass 1"
                elif row.op == "EQU":
                    action = self._equ(row)
                else:
                    if row.label and row.op != "START":
                        self._define(row.label, row.loc, "R", row.line, row)
                    row.size = self._size(row)
                    action = f"{row.op}: LOCCTR += {row.size}"
                    if row.op == "LTORG":
                        self._flush_pool(row.line)
                        action = "LTORG: literal pool flushed"
            except XEError as e:
                row.valid = False
                self.diag(row.line, e.code, e.msg, 1, e.hint)
                action = f"error: {e.msg}"
            first = False
            self.locctr += row.size
            if self.locctr > MAX_ADDR + 1:
                self.diag(row.line, "ADDRESS_OUT_OF_RANGE", f"Location counter {self.locctr:X} exceeds FFFFF", 1,
                          "SIC/XE memory is 1 MB (00000-FFFFF).")
                self.locctr = MAX_ADDR + 1
            self.trace1.append({"line": row.line, "loc": f"{row.loc:04X}", "text": row.raw,
                                "action": action, "locctr": f"{self.locctr:04X}"})
        if not ended:
            last = self.parsed[-1].line if self.parsed else 1
            self.diag(last, "MISSING_END_DIRECTIVE", "Program has no END directive", 1, "Add END after the final statement.")
            self._flush_pool(last)
            self.length = self.locctr - self.start

    def _define(self, label, value, typ, line, row):
        if label in self.symtab:
            row.valid = False
            raise XEError("DUPLICATE_LABEL", f"Duplicate label '{label}' (first defined on line {self.symtab[label][2]})",
                          "Rename one of the labels; every label must be unique.")
        self.symtab[label] = (value, typ, line)

    def _start(self, row, first):
        if not first:
            raise XEError("INVALID_DIRECTIVE_ORDER", "START must be the first statement", "Move START to the top.")
        if not re.fullmatch(r"[0-9A-Fa-f]{1,5}", row.operand or ""):
            raise XEError("INVALID_START_ADDRESS", f"START address '{row.operand}' must be 1-5 hex digits",
                          "Write the start address in hexadecimal, e.g. START 1000.")
        self.start = self.locctr = int(row.operand, 16)
        row.loc = self.start
        if not row.label:
            self.diag(row.line, "MISSING_LABEL", "START has no program name", 1, "Write NAME START address.", "warning")
        else:
            self.name = row.label
        return f"START: program '{self.name}' begins at {self.start:04X}"

    def _equ(self, row):
        if not row.label:
            raise XEError("MISSING_LABEL", "EQU needs a label", "Write LABEL EQU expression.")
        if not row.operand:
            raise XEError("MISSING_OPERAND", "EQU needs an expression", "Write LABEL EQU value, symbol or *.")
        v, r = self.eval(row.operand, self.locctr, 1)
        self._define(row.label, v, "R" if r else "A", row.line, row)
        return f"EQU: {row.label} = {v:04X} ({'relative' if r else 'absolute'})"

    def _size(self, row) -> int:
        op = row.op
        if op in OP3:
            if row.plus and op == "RSUB":
                raise XEError("INVALID_OPERAND", "RSUB has no address field, so '+RSUB' is not allowed", "Write RSUB.")
            for it in row.items[:1]:
                t = it.lstrip("#@")
                if t.startswith("="):
                    if it[0] in "#@":
                        raise XEError("INVALID_OPERAND", "A literal cannot be used with # or @")
                    self._add_literal(t, row.line)
            return 4 if row.plus else 3
        if op in OP2 or op in OP1:
            if row.plus:
                raise XEError("INVALID_OPERAND", f"'+{op}' is invalid: only format 3 instructions can be extended",
                              "Remove the '+'.")
            return 2 if op in OP2 else 1
        if op in ("BASE", "NOBASE", "LTORG"):
            return 0
        if op == "WORD":
            return 3
        if op == "BYTE":
            try:
                return len(parse_byte(row.operand)) // 2
            except AsmError as e:
                raise XEError(e.code, e.msg, e.hint or "") from None
        if op in ("RESW", "RESB"):
            try:
                v, r = self.eval(row.operand or "", self.locctr, 1)
            except XEError:
                raise XEError("INVALID_RESERVATION_SIZE", f"{op} count '{row.operand}' must be a positive absolute number",
                              f"Use a positive decimal, e.g. {op} 4.") from None
            if r or v <= 0:
                raise XEError("INVALID_RESERVATION_SIZE", f"{op} count '{row.operand}' must be a positive absolute number",
                              f"Use a positive decimal, e.g. {op} 4.")
            return v * (3 if op == "RESW" else 1)
        if op in UNSUPPORTED_DIRECTIVES:
            raise XEError("UNSUPPORTED_DIRECTIVE", f"Directive '{op}' (control sections/linking) is not supported",
                          "This assembler handles a single control section.")
        raise XEError("UNSUPPORTED_OPCODE", f"Unsupported operation code '{op}'",
                      "Check the mnemonic." + did_you_mean(op, KNOWN_OPS))

    # ------------------------------------------------------------------ pass 2
    def pass2(self):
        for row in self.rows:
            if row.kind != "stmt" or row.loc is None or not row.valid:
                continue
            detail = ""
            try:
                if row.literal:
                    detail = f"literal {row.literal} -> {row.obj}"
                else:
                    row.obj, row.note, detail = self._encode(row)
            except XEError as e:
                row.valid, row.obj = False, ""
                self.diag(row.line, e.code, e.msg, 2, e.hint)
                detail = f"error: {e.msg}"
            if row.obj:
                self.emit.append(("code", row.loc, row.obj))
            elif row.op in ("RESB", "RESW"):
                self.emit.append(("gap",))
            self.trace2.append({"line": row.line, "loc": f"{row.loc:04X}", "text": row.raw,
                                "detail": detail, "object": row.obj})

    def _encode(self, row):
        op = row.op
        if op in OP1:
            if row.items:
                raise XEError("INVALID_OPERAND", f"{op} takes no operand", "Remove the operand.")
            return f"{OP1[op]:02X}", "", f"format 1: opcode {OP1[op]:02X}"
        if op in OP2:
            return self._enc2(row)
        if op in OP3:
            return self._enc34(row)
        if op == "WORD":
            try:
                return parse_word(row.operand), "", f"WORD {row.operand} -> {parse_word(row.operand)}"
            except AsmError as e:
                raise XEError(e.code, e.msg, e.hint or "") from None
        if op == "BYTE":
            hx = parse_byte(row.operand)
            return hx, "", f"BYTE {row.operand} -> {hx}"
        if op in ("RESB", "RESW"):
            return "", "reserved storage - no object code", "reserves storage; closes the Text record"
        if op == "BASE":
            if not row.operand:
                raise XEError("MISSING_OPERAND", "BASE needs an operand", "Write BASE SYMBOL.")
            self.base = self.eval(row.operand, row.loc, 2)[0]
            return "", "assembler directive - no object code", f"BASE = {self.base:04X}"
        if op == "NOBASE":
            self.base = None
            return "", "assembler directive - no object code", "base register assumption cleared"
        if op == "END":
            if row.operand:
                self.entry = self.eval(row.operand, row.loc, 2)[0]
                if not self.start <= self.entry < self.start + max(self.length, 1):
                    raise XEError("INVALID_END_DIRECTIVE", f"END address {self.entry:04X} is outside the program",
                                  "END must name a label inside the program.")
            else:
                self.entry = self.start
            return "", "assembler directive - no object code", f"execution address = {self.entry:04X}"
        return "", "assembler directive - no object code", f"{op}: no object code"

    def _reg(self, name):
        if name not in REGS:
            raise XEError("INVALID_REGISTER", f"'{name}' is not a register",
                          "Registers: A X L B S T F (and PC, SW)." + did_you_mean(name, REGS))
        return REGS[name]

    def _enc2(self, row):
        op, it = row.op, row.items
        need = {"CLEAR": 1, "TIXR": 1, "SVC": 1}.get(op, 2)
        if len(it) != need:
            raise XEError("SYNTAX_ERROR", f"{op} needs {need} operand{'s' if need > 1 else ''}",
                          "Examples: CLEAR X | COMPR A,S | SHIFTL A,3 | SVC 5.")
        if op == "SVC":
            n = self._num(it[0], 0, 15, "SVC number")
            r1, r2 = n, 0
        elif op in ("SHIFTL", "SHIFTR"):
            r1, r2 = self._reg(it[0]), self._num(it[1], 1, 16, "shift count") - 1
        elif need == 1:
            r1, r2 = self._reg(it[0]), 0
        else:
            r1, r2 = self._reg(it[0]), self._reg(it[1])
        code = f"{OP2[op]:02X}{r1:X}{r2:X}"
        return code, "", f"format 2: opcode {OP2[op]:02X} r1={r1} r2={r2}"

    def _num(self, text, lo, hi, what):
        if not re.fullmatch(r"\d+", text) or not lo <= int(text) <= hi:
            raise XEError("INVALID_OPERAND", f"{what} '{text}' must be a number from {lo} to {hi}")
        return int(text)

    def _enc34(self, row):
        op, items, code = row.op, row.items, OP3[row.op]
        if op == "RSUB":
            if items:
                raise XEError("INVALID_OPERAND", "RSUB takes no operand", "Remove the operand.")
            return f"{code | 3:02X}0000", "", "RSUB: ni=11, address 0000"
        if not items or len(items) > 2:
            raise XEError("SYNTAX_ERROR", f"{op} takes one operand (optionally ',X')",
                          "Write SYMBOL, #VALUE, @SYMBOL or SYMBOL,X.")
        indexed = False
        if len(items) == 2:
            if items[1] != "X":
                raise XEError("INVALID_INDEX_REGISTER", f"'{items[1]}' is not a valid index register; only X is allowed",
                              "Use SYMBOL,X for indexed addressing.")
            indexed = True
        t, ni, mode = items[0], 3, "simple"
        if t[:1] == "#":
            t, ni, mode = t[1:], 1, "immediate"
        elif t[:1] == "@":
            t, ni, mode = t[1:], 2, "indirect"
        if indexed and ni != 3:
            raise XEError("INVALID_OPERAND", "Indexed addressing cannot be combined with # or @",
                          "Use simple addressing with ',X'.")
        if not t:
            raise XEError("MISSING_OPERAND", f"{op} has an empty operand", "Write a symbol or value after # or @.")
        if t.startswith("="):
            d = self.litpool[t]
            v, rel = d["addr"], 1
        else:
            v, rel = self.eval(t, row.loc, 2)
        x = 0x8 if indexed else 0
        if row.plus:
            if not 0 <= v <= MAX_ADDR:
                raise XEError("DISPLACEMENT_OUT_OF_RANGE", f"Address {v} does not fit in 20 bits", "Use a value from 0 to FFFFF.")
            if rel:
                self.mods.append(row.loc + 1)
            word = ((code | ni) << 24) | ((x | 1) << 20) | v
            return f"{word:08X}", "", f"format 4 {mode}: ni={ni:02b} xbpe={x | 1:04b} address={v:05X}"
        if rel == 0:                                    # absolute value / constant: direct displacement
            if not 0 <= v <= 4095:
                raise XEError("DISPLACEMENT_OUT_OF_RANGE", f"Value {v} does not fit in the 12-bit displacement (0-4095)",
                              f"Use extended format: +{op}.")
            flags, disp, how = x, v, "direct"
        else:
            d = v - (row.loc + 3)
            if -2048 <= d <= 2047:
                flags, disp, how = x | 0x2, d & 0xFFF, f"PC-relative (target {v:04X} - PC {row.loc + 3:04X} = {d})"
            elif self.base is not None and 0 <= v - self.base <= 4095:
                flags, disp, how = x | 0x4, v - self.base, f"base-relative (target {v:04X} - B {self.base:04X})"
            else:
                why = ("and the target is outside the base-relative range 0-4095 from B"
                       if self.base is not None else "and no BASE is in effect")
                raise XEError("DISPLACEMENT_OUT_OF_RANGE",
                              f"Target {v:04X} is out of PC-relative range ({d} from PC) {why}",
                              f"Use extended format (+{op}), or load B and add BASE <symbol> near the target.")
        word = ((code | ni) << 16) | (flags << 12) | disp
        return f"{word:06X}", "", f"format 3 {mode}: ni={ni:02b} xbpe={flags:04b} {how}"

    # ------------------------------------------------------------------ output
    def build_hte(self) -> list[str]:
        recs, cur, cur_start, cur_len = [], [], 0, 0

        def flush():
            nonlocal cur, cur_len
            if cur:
                recs.append(f"T^{cur_start:06X}^{cur_len:02X}^" + "^".join(cur))
            cur, cur_len = [], 0

        for item in self.emit:
            if item[0] == "gap":
                flush()
                continue
            _, loc, hx = item
            n = len(hx) // 2
            if cur and loc != cur_start + cur_len:
                flush()
            if n > TEXT_MAX:
                flush()
                for i in range(0, n, TEXT_MAX):
                    piece = hx[2 * i: 2 * (i + TEXT_MAX)]
                    recs.append(f"T^{loc + i:06X}^{len(piece) // 2:02X}^{piece}")
                continue
            if cur and cur_len + n > TEXT_MAX:
                flush()
            if not cur:
                cur_start = loc
            cur.append(hx)
            cur_len += n
        flush()
        head = f"H^{self.name[:6]:<6}^{self.start:06X}^{self.length:06X}"
        mods = [f"M^{a:06X}^05" for a in self.mods]
        return [head, *recs, *mods, f"E^{self.entry:06X}"]

    def run(self) -> dict:
        self.pass1()
        self.pass2()
        self.diags.sort(key=lambda d: (d["line"], d["pass"]))
        errors = [d for d in self.diags if d["severity"] == "error"]
        ok = not errors
        hte = self.build_hte() if ok else []
        stmts = []
        for r in self.rows:
            if r.kind == "stmt" and not r.note and not r.obj and r.valid and r.loc is not None:
                r.note = "assembler directive - no object code"
            stmts.append({
                "line": r.line, "kind": r.kind, "source": r.raw,
                "loc": f"{r.loc:04X}" if r.kind == "stmt" and r.loc is not None else "",
                "label": r.label, "op": ("+" if r.plus else "") + r.op, "operand": r.operand,
                "object": r.obj, "note": r.note, "valid": r.valid,
            })
        symtab = [{"symbol": k, "address": f"{v:04X}", "line": ln, "type": t}
                  for k, (v, t, ln) in sorted(self.symtab.items(), key=lambda kv: (kv[1][0], kv[0]))]
        nbytes = sum(len(i[2]) // 2 for i in self.emit if i[0] == "code")
        return {
            "success": ok, "mode": "xe",
            "program": {"name": self.name, "start": f"{self.start:06X}", "length": f"{self.length:06X}",
                        "end": f"{self.start + self.length:04X}", "entry": f"{self.entry:06X}"},
            "symtab": symtab, "statements": stmts, "hte": hte,
            "pass1": self.trace1, "pass2": self.trace2, "diagnostics": self.diags,
            "stats": {"lines": len(self.lines), "symbols": len(self.symtab), "object_bytes": nbytes,
                      "text_records": sum(1 for h in hte if h.startswith("T")),
                      "modification_records": len(self.mods),
                      "errors": len(errors), "warnings": len(self.diags) - len(errors)},
        }


def assemble_xe(source: str) -> dict:
    return XEAssembler(source).run()
