"""
SIC Studio - standard SIC two-pass assembler (ECE3502 Systems Programming).

Modules in this file (data flows top to bottom):
  parse_line()      source text  -> Stmt objects (label / op / operand / comment)
  SICAssembler.pass1()  Stmts    -> LOCCTR per statement, SYMTAB, program length
  SICAssembler.pass2()  Stmts + SYMTAB -> object code per statement
  build_hte()       object code  -> Header / Text / End records (30-byte rule, gaps)
  format_*()        result dict  -> printable SYMTAB / listing / object code / HTE

Usage (command line):
    python assembler.py program.asm            # print everything
    python assembler.py program.asm -o out/    # also write output files
"""
from __future__ import annotations

import argparse
import difflib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

# tables 
OPTAB = {
    "LDA": 0x00,
    "LDX": 0x04, 
    "LDL": 0x08, 
    "STA": 0x0C, 
    "STX": 0x10,
    "STL": 0x14, 
    "ADD": 0x18, 
    "SUB": 0x1C, 
    "MUL": 0x20, 
    "DIV": 0x24,
    "COMP": 0x28, 
    "TIX": 0x2C, 
    "JEQ": 0x30, 
    "JGT": 0x34, 
    "JLT": 0x38,
    "J": 0x3C, 
    "AND": 0x40, 
    "OR": 0x44, 
    "JSUB": 0x48, 
    "RSUB": 0x4C,
    "LDCH": 0x50, 
    "STCH": 0x54,
}
REQUIRED_OPS = (
    "LDA", 
    "STA", 
    "LDX", 
    "ADD", 
    "COMP", 
    "TIX", 
    "JLT"
    )

DIRECTIVES = (
    "START", 
    "END", 
    "BYTE",     
    "WORD", 
    "RESB", 
    "RESW"
    )

UNSUPPORTED_DIRECTIVES = {
    "BASE", "CSECT", "EQU", "EXTDEF", "EXTREF", "LTORG",
    "NOBASE", "ORG", "USE",
}

REGISTER_NAMES = {"A", "L", "B", "S", "T", "F", "PC", "SW"}   # SIC/XE register names
KNOWN_OPS = set(OPTAB) | set(DIRECTIVES) | UNSUPPORTED_DIRECTIVES

MAX_ADDR = 0x7FFF          # standard SIC has a 15-bit address field
MEM_LIMIT = 0x8000         # 32 KB
TEXT_MAX = 30              # max bytes of object code in one Text record
LABEL_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,5}$")   # up to 6 chars, letter first

DIAGNOSTIC_SUGGESTIONS = {
    "INVALID_PROGRAM_NAME": "Use a 1-6 character name starting with a letter; then use letters, digits, or underscores.",
    "INVALID_LABEL": "Use a label starting with a letter and containing only letters, digits, or underscores.",
    "LABEL_TOO_LONG": "Shorten the label to at most 6 characters.",
    "DUPLICATE_LABEL": "Rename one definition so every label is unique.",
    "MISSING_LABEL": "Add the program name before the START directive.",
    "UNSUPPORTED_OPCODE": "Use a SIC instruction listed in the supported-instructions documentation.",
    "INVALID_OPERAND": "Use a valid symbol operand; indexed operands must use SYMBOL,X.",
    "MISSING_OPERAND": "Add the operand required by this instruction or directive.",
    "UNDEFINED_SYMBOL": "Define the symbol before using it, or correct the spelling.",
    "INVALID_INDEX_REGISTER": "SIC indexed addressing supports only the X register; use SYMBOL,X.",
    "INVALID_CONSTANT": "Use a supported SIC symbol operand or define the value with WORD or BYTE.",
    "ADDRESS_RANGE": f"Keep addresses between 0000 and {MAX_ADDR:04X}.",
    "MEMORY_OVERFLOW": "Reduce reserved/data storage so the program fits in 32 KB.",
    "INVALID_RESERVATION_SIZE": "Give RESB or RESW a positive decimal integer.",
    "INVALID_WORD_VALUE": "Use a decimal integer that fits in a 24-bit SIC word.",
    "INVALID_BYTE_VALUE": "Use an ASCII C'text' constant or an even-length X'hex' constant.",
    "ADDRESS_OVERLAP": "Adjust storage declarations so object-code address ranges do not overlap.",
    "INVALID_START_DIRECTIVE": "Use START with a 1-4 digit hexadecimal address in the range 0000-7FFF.",
    "INVALID_END_DIRECTIVE": "Use END with a valid symbol, or omit its operand to use the start address.",
    "MISSING_END_DIRECTIVE": "Add END after the final statement.",
    "MISSING_START_DIRECTIVE": "Begin the program with: NAME START address.",
    "INVALID_DIRECTIVE": "Remove the unsupported directive or replace it with a supported SIC directive.",
    "INVALID_DIRECTIVE_ORDER": "Place START first and END after all program statements.",
    "OBJECT_CODE_GENERATION_ERROR": "Review the statement and reassemble; generated object code failed validation.",
    "INVALID_TEXT_RECORD": "Reassemble the program; a generated Text record failed validation.",
    "TEXT_RECORD_OVERFLOW": f"Split object data so each Text record is at most {TEXT_MAX} bytes.",
    "INVALID_ENTRY_POINT": "Set END to a symbol inside the program's address range.",
    "OBJECT_PROGRAM_ERROR": "Reassemble the program; the generated HTE records failed validation.",
    "ENTRY_NOT_INSTRUCTION": "Point END at the label of the first executable instruction.",
    "UNUSED_LABEL": "Reference this label or remove the unused definition.",
    "UNREACHABLE_CODE": "Connect this instruction to a reachable control-flow path or remove it.",
    "SYNTAX_ERROR": "Check the statement layout and ensure comments begin with a period.",
}


SICXE_ONLY = {"ADDR", "SUBR", "MULR", "DIVR", "COMPR", "CLEAR", "TIXR", "RMO", "SHIFTL", "SHIFTR",
              "LDB", "LDS", "LDT", "LDF", "STB", "STS", "STT", "STF", "SVC", "FLOAT", "FIX", "NORM",
              "BASE", "NOBASE", "LPS", "STI", "SSK", "TIO", "SIO", "HIO", "COMPF", "ADDF", "SUBF",
              "MULF", "DIVF", "EXTDEF", "EXTREF", "CSECT", "USE", "LTORG", "EQU", "ORG"}


def did_you_mean(word: str, choices) -> str:
    """Return ' Did you mean X?' for the closest known name, or ''."""
    close = difflib.get_close_matches(word, sorted(choices), n=2, cutoff=0.6)
    if not close:
        return ""
    return " Did you mean " + " or ".join(f"'{c}'" for c in close) + "?"


class AsmError(Exception):
    """A statement-level problem with a machine-readable code."""

    def __init__(self, code: str, msg: str, hint: str | None = None):
        super().__init__(msg)
        self.code, self.msg, self.hint = code, msg, hint


@dataclass
class Stmt:
    line: int
    raw: str
    kind: str                    # "blank" | "comment" | "stmt"
    label: str = ""
    op: str = ""
    operand: str = ""
    comment: str = ""
    parse_error: str = ""
    parse_error_code: str = ""
    operand_error: tuple | None = None   # (code, message, hint) found while parsing an instruction operand
    loc: int | None = None       # LOCCTR value for this statement (Pass 1)
    size: int = 0                # bytes generated / reserved
    obj: str = ""                # object code, hex string (Pass 2)
    note: str = ""
    valid: bool = True


#  parsing 

def parse_line(n: int, raw: str) -> Stmt:
    """Free-format parser. A label is present only if the line starts in column 1."""
       
 # Remove newline characters and expand tabs into spaces.
    text = raw.rstrip("\r\n").expandtabs(8)
    s = text.strip()
    if not s:
        return Stmt(n, text, "blank")
    if s.startswith("."):
        return Stmt(n, text, "comment", comment=s)

    st = Stmt(n, text, "stmt")
    rest = text
    if not text[0].isspace():
        parts = text.split(None, 1)
        first = parts[0].upper()
        second = parts[1].split(None, 1)[0].upper() if len(parts) > 1 else ""
        # A column-1 word that is a known mnemonic/directive (e.g. "END F" or
        # "RSUB") is the operation, not a label, unless an operation follows it.
        if first in KNOWN_OPS and second not in KNOWN_OPS:
            rest = text
        else:
            st.label = first
            rest = parts[1] if len(parts) > 1 else ""
    rest = rest.strip()
    if not rest:
        st.parse_error = "Missing operation code"
        return st

    parts = rest.split(None, 1)
    st.op = parts[0].upper()
    tail = parts[1].strip() if len(parts) > 1 else ""
    if not tail:
        return st
    if tail.startswith("."):
        st.comment = tail
        return st

    remainder = ""
    m = re.match(r"^([CcXx]'[^']*')\s*(.*)$", tail)
    if m:                                    # BYTE constant: keep text case
        st.operand = m.group(1)[0].upper() + m.group(1)[1:]
        remainder = m.group(2)
    else:
        m = re.match(r"^(\S+?)\s*,\s*[Xx](?=\s|$)(.*)$", tail)   # indexed
        if m:
            st.operand = m.group(1).upper() + ",X"
            remainder = m.group(2).strip()
        elif st.op in OPTAB and "," in tail:
            # Instruction operand with a comma that is not ',X': classify the mistake.
            mc = re.match(r"^(.*?)(?:\s+(\..*))?$", tail)     # operand text, optional '. comment'
            body, cmt = mc.group(1), mc.group(2) or ""
            parts = [x.strip() for x in body.split(",")]
            sym = parts[0].upper()
            st.operand = ",".join(x.upper() for x in parts)
            remainder = cmt
            op = st.op
            if len(parts) > 2:
                st.operand_error = ("SYNTAX_ERROR",
                                    f"{op} takes one operand (SYMBOL or SYMBOL,X) but '{body.strip()}' has {len(parts)}",
                                    "Remove the extra operand(s). SIC instructions have exactly one operand.")
            elif parts[1] == "":
                st.operand_error = ("SYNTAX_ERROR", f"Missing index register after ',' in '{body.strip()}'",
                                    "Write SYMBOL,X for indexed addressing or remove the comma.")
            elif " " in parts[1] or " " in sym:
                st.operand_error = ("SYNTAX_ERROR", f"Malformed operand '{body.strip()}'",
                                    "Use SYMBOL or SYMBOL,X with no other text.")
            elif parts[1].upper() in REGISTER_NAMES or len(parts[1]) == 1:
                st.operand_error = ("INVALID_INDEX_REGISTER",
                                    f"'{parts[1]}' is not a valid index register; only X is allowed in SIC",
                                    "Use SYMBOL,X for indexed addressing.")
            else:
                st.operand_error = ("SYNTAX_ERROR",
                                    f"{op} takes one operand; '{parts[1]}' is an extra operand",
                                    f"Remove ',{parts[1]}'. Only ',X' may follow the operand.")
        else:
            p = tail.split(None, 1)
            st.operand = p[0].upper()
            remainder = p[1] if len(p) > 1 else ""
    if remainder:
        if remainder.startswith("."):
            st.comment = remainder
        elif st.op == "END":
            st.parse_error = f"END accepts at most one symbol operand; unexpected text '{remainder}'"
            st.parse_error_code = "INVALID_END_DIRECTIVE"
        else:
            st.parse_error = f"Unexpected text after operand: '{remainder}' (comments start with '.')"
    return st


def parse_byte(operand: str) -> str:
    """BYTE operand -> hex string. C'EOF' -> 454F46, X'F1' -> F1."""
    m = re.fullmatch(r"([CX])'(.*)'", operand)
    if not m:
        raise AsmError("INVALID_BYTE_VALUE", f"BYTE operand '{operand}' must look like C'text' or X'hex'")
    kind, body = m.groups()
    if body == "":
        raise AsmError("INVALID_BYTE_VALUE", "BYTE constant is empty")
    if kind == "C":
        try:
            return body.encode("ascii").hex().upper()
        except UnicodeEncodeError:
            raise AsmError("INVALID_BYTE_VALUE", "C'...' constants must be ASCII")
    if len(body) % 2 or not re.fullmatch(r"[0-9A-Fa-f]+", body):
        raise AsmError("INVALID_BYTE_VALUE", "X'...' needs an even number of hexadecimal digits")
    return body.upper()


def parse_word(operand: str) -> str:
    if not re.fullmatch(r"[+-]?\d+", operand):
        hint = None
        if re.fullmatch(r"(0X[0-9A-F]+|[0-9A-F]+H|X'[0-9A-F]*')", operand.upper()):
            hint = "WORD takes decimal only. For hexadecimal data use BYTE X'hex' (even number of digits)."
        elif "," in operand:
            hint = "WORD takes exactly one value; use one WORD statement per value."
        raise AsmError("INVALID_WORD_VALUE", f"WORD value '{operand}' must be a decimal integer", hint)
    v = int(operand)
    if not -(1 << 23) <= v < (1 << 24):
        raise AsmError("INVALID_WORD_VALUE", f"WORD value {v} does not fit in 24 bits")
    return f"{v & 0xFFFFFF:06X}"


def parse_count(op: str, operand: str) -> int:
    if not re.fullmatch(r"\d+", operand) or int(operand) < 1:
        raise AsmError(
            "INVALID_RESERVATION_SIZE",
            f"{op} operand '{operand}' must be a positive decimal integer",
        )
    return int(operand)


# assembler 
class SICAssembler:
    def __init__(self, source: str):
        self.stmts = [parse_line(i + 1, l) for i, l in enumerate(source.splitlines())]
        self.symtab: dict[str, tuple[int, int]] = {}      # name -> (address, line)
        self.diags: list[dict] = []
        self.trace1: list[dict] = []
        self.trace2: list[dict] = []
        self.name, self.start, self.length, self.entry = "NONAME", 0, 0, 0
        self.start_label: str | None = None
        self.end_stmt: Stmt | None = None

    # ---- helpers
    def diag(self, line, code, msg, pass_no, sev="error", suggestion=None):
        src = self.stmts[line - 1].raw.strip() if 1 <= line <= len(self.stmts) else ""
        self.diags.append({
            "line": line,
            "source": src,
            "code": code,
            "message": msg,
            "pass": pass_no,
            "severity": sev,
            "suggestion": suggestion or DIAGNOSTIC_SUGGESTIONS.get(
                code, "Review this statement and correct the reported issue."
            ),
        })

    def _size_of(self, st: Stmt) -> int:
        op = st.op
        if op in OPTAB:
            if op == "RSUB":
                if st.operand:
                    raise AsmError("INVALID_OPERAND", "RSUB takes no operand")
            elif not st.operand:
                raise AsmError("MISSING_OPERAND", f"{op} requires an operand")
            return 3
        if op in ("WORD", "BYTE", "RESW", "RESB") and not st.operand:
            raise AsmError("MISSING_OPERAND", f"{op} requires an operand")
        if op == "WORD":
            parse_word(st.operand)
            return 3
        if op == "BYTE":
            return len(parse_byte(st.operand)) // 2
        if op == "RESW":
            return 3 * parse_count(op, st.operand)
        if op == "RESB":
            return parse_count(op, st.operand)
        if op == "END":
            return 0
        if op in UNSUPPORTED_DIRECTIVES:
            raise AsmError("INVALID_DIRECTIVE", f"Unsupported directive '{op}'")
        if op in SICXE_ONLY or op.startswith("+"):
            hint = f"'{op}' is a SIC/XE feature; this assembler implements standard SIC only."
        else:
            hint = ("Supported instructions: " + ", ".join(sorted(OPTAB)) + "."
                    + did_you_mean(op, set(OPTAB) | set(DIRECTIVES)))
        raise AsmError("UNSUPPORTED_OPCODE", f"Unsupported operation code '{op}'", hint)

    def _t1(self, st, action, locctr_after):
        self.trace1.append({
            "line": st.line, "loc": "" if st.loc is None else f"{st.loc:04X}",
            "text": st.raw.strip(), "action": action, "locctr": f"{locctr_after:04X}",
        })

#  PASS 1
    def pass1(self):
        locctr, first, ended = 0, True, False
        for st in self.stmts:
            if st.kind == "blank":
                continue
            if st.kind == "comment":
                self._t1(st, "Comment line - ignored", locctr)
                continue
            if ended:
                self.diag(
                    st.line,
                    "INVALID_DIRECTIVE_ORDER",
                    "Statement after END is ignored",
                    1,
                    "warning",
                )
                continue
            if st.parse_error:
                st.valid = False
                first = False
                self.diag(
                    st.line,
                    st.parse_error_code or "SYNTAX_ERROR",
                    st.parse_error,
                    1,
                )
                if st.op == "END":
                    ended, self.end_stmt = True, st
                self._t1(st, f"Syntax error: {st.parse_error}", locctr)
                continue

            if first and st.op == "START":
                first = False
                self._do_start(st)
                locctr = self.start
                st.loc = self.start
                self._t1(st, f"START: program '{self.name}' begins at {self.start:04X}; LOCCTR = {locctr:04X}", locctr)
                continue
            if first:
                self.diag(st.line, "MISSING_START_DIRECTIVE",
                          "Program does not begin with START; assuming start address 0000 and name NONAME",
                          1, "warning")
            first = False
            st.loc = locctr
            actions = []

            if st.op == "START":
                st.valid = False
                self.diag(
                    st.line,
                    "INVALID_DIRECTIVE_ORDER",
                    "START must be the first statement",
                    1,
                )
                self._t1(st, "START is only allowed as the first statement", locctr)
                continue

            if st.label:
                if not LABEL_RE.match(st.label):
                    st.valid = False
                    code = "LABEL_TOO_LONG" if len(st.label) > 6 else "INVALID_LABEL"
                    self.diag(
                        st.line,
                        code,
                        f"Invalid label '{st.label}' (1-6 chars: letter first, then letters/digits/_)",
                        1,
                    )
                    actions.append(f"invalid label '{st.label}'")
                elif st.label in self.symtab:
                    st.valid = False
                    self.diag(st.line, "DUPLICATE_LABEL",
                              f"Duplicate label '{st.label}' (first defined on line {self.symtab[st.label][1]})", 1)
                    actions.append(f"DUPLICATE label '{st.label}' - not re-entered")
                else:
                    self.symtab[st.label] = (locctr, st.line)
                    actions.append(f"SYMTAB[{st.label}] = {locctr:04X}")

            try:
                st.size = self._size_of(st)
                if st.operand_error:      # operand shape is wrong; LOCCTR/size handling is unchanged
                    code, msg, hint = st.operand_error
                    st.valid = False
                    self.diag(st.line, code, msg, 1, suggestion=hint)
                    actions.append(f"error: {msg}")
                if st.op == "END":
                    ended, self.end_stmt = True, st
                    actions.append("END: stop Pass 1")
                else:
                    actions.append(f"{st.op}: LOCCTR += {st.size}")
            except AsmError as e:
                st.valid = False
                self.diag(st.line, e.code, e.msg, 1, suggestion=e.hint)
                actions.append(f"error: {e.msg}")
            locctr += st.size
            if locctr > MEM_LIMIT:
                st.valid = False
                self.diag(
                    st.line,
                    "MEMORY_OVERFLOW",
                    f"Location counter {locctr:X} exceeds the SIC address space (max {MAX_ADDR:04X})",
                    1,
                )
                locctr = MEM_LIMIT
            self._t1(st, "; ".join(actions), locctr)

        if not ended:
            self.diag(
                self.stmts[-1].line if self.stmts else 1,
                "MISSING_END_DIRECTIVE",
                "Program has no END statement",
                1,
            )
        self.length = locctr - self.start

    def _do_start(self, st: Stmt):
        if st.label:
            if LABEL_RE.match(st.label):
                self.name = st.label
                self.start_label = st.label
            else:
                self.diag(
                    st.line,
                    "INVALID_PROGRAM_NAME",
                    f"Invalid program name '{st.label}' (max 6 characters)",
                    1,
                )
        else:
            self.diag(st.line, "MISSING_LABEL", "START requires a program name", 1)
        if not re.fullmatch(r"[0-9A-Fa-f]{1,4}", st.operand or ""):
            self.diag(
                st.line,
                "INVALID_START_DIRECTIVE",
                f"START address '{st.operand}' must be 1-4 hexadecimal digits",
                1,
            )
            self.start = 0
        else:
            self.start = int(st.operand, 16)
            if self.start > MAX_ADDR:
                self.diag(st.line, "ADDRESS_RANGE", f"START address {self.start:X} exceeds {MAX_ADDR:04X}", 1)
                self.start = 0
        st.note = "directive - no object code"

#  PASS 2 
    def _encode(self, st: Stmt) -> tuple[str, str]:
        """Return (object code, human explanation) for a machine instruction."""
        code = OPTAB[st.op]
        if st.op == "RSUB":
            return "4C0000", "RSUB: opcode 4C, address field 0000"
        sym, indexed = st.operand, False
        if "," in sym:
            parts = sym.split(",")
            if len(parts) != 2 or parts[1] != "X":
                raise AsmError(
                    "INVALID_INDEX_REGISTER",
                    f"Indexed operand '{st.operand}' must use the X register",
                )
            sym, indexed = parts[0], True
        if sym.startswith(("#", "@")):
            raise AsmError(
                "INVALID_OPERAND",
                f"Operand '{st.operand}' uses immediate/indirect addressing, which is SIC/XE only",
                "Standard SIC has only direct and indexed addressing. Define the value with a labelled "
                "WORD and use that label as the operand.",
            )
        if sym.startswith("=") or sym.startswith(("C'", "X'")):
            raise AsmError(
                "INVALID_CONSTANT",
                "SIC instruction operands must be symbols; literals are not supported",
            )
        if not LABEL_RE.match(sym):
            hint = None
            if re.fullmatch(r"(0X)?[0-9A-F]+", sym) and sym[0].isdigit():
                hint = ("Instruction operands must be labels, not numeric addresses. "
                        "Label the target (for example with WORD/RESW) and use that label.")
            elif len(sym) > 6 and re.fullmatch(r"[A-Z][A-Z0-9_]*", sym):
                hint = f"Symbols are at most 6 characters; '{sym}' has {len(sym)}."
            raise AsmError("INVALID_OPERAND",
                           f"Operand '{st.operand}' is not a valid symbol (use SYMBOL or SYMBOL,X)", hint)
        if sym not in self.symtab:
            raise AsmError("UNDEFINED_SYMBOL", f"Undefined symbol '{sym}'",
                           "Define the symbol with a label, or correct the spelling."
                           + did_you_mean(sym, self.symtab))
        addr = self.symtab[sym][0]
        word = addr | (0x8000 if indexed else 0)
        why = f"opcode {st.op}={code:02X}; SYMTAB[{sym}]={addr:04X}"
        if indexed:
            why += f"; indexed: set x-bit -> {addr:04X}+8000 = {word:04X}"
        return f"{code:02X}{word:04X}", why + f"  =>  {code:02X}{word:04X}"

    def pass2(self):
        for st in self.stmts:
            if st.kind != "stmt" or st.loc is None or not st.valid:
                continue
            op, detail = st.op, ""
            try:
                if op in OPTAB:
                    st.obj, detail = self._encode(st)
                elif op == "WORD":
                    st.obj = parse_word(st.operand)
                    detail = f"WORD {st.operand} -> 24-bit two's complement {st.obj}"
                elif op == "BYTE":
                    st.obj = parse_byte(st.operand)
                    detail = f"BYTE {st.operand} -> {st.obj} ({st.size} byte{'s' if st.size != 1 else ''})"
                elif op in ("RESW", "RESB"):
                    st.note = f"reserves {st.size} bytes - no object code (starts a new Text record)"
                    detail = st.note
                elif op == "START":
                    st.note = "directive - no object code"
                    detail = "START: writes the Header record"
                elif op == "END":
                    st.note = "directive - no object code"
                    self._do_end(st)
                    detail = f"END: execution address = {self.entry:04X}"
            except AsmError as e:
                st.valid = False
                self.diag(st.line, e.code, e.msg, 2, suggestion=e.hint)
                detail = f"error: {e.msg}"
            self.trace2.append({"line": st.line, "loc": f"{st.loc:04X}", "text": st.raw.strip(),
                                "detail": detail, "object": st.obj})

    def _do_end(self, st: Stmt):
        if not st.operand:
            self.entry = self.start
            return
        if not LABEL_RE.match(st.operand):
            raise AsmError(
                "INVALID_END_DIRECTIVE",
                f"END operand '{st.operand}' is not a valid symbol",
            )
        if st.operand == self.start_label:
            self.entry = self.start
            return
        if st.operand not in self.symtab:
            raise AsmError("UNDEFINED_SYMBOL", f"Undefined symbol '{st.operand}' in END",
                           "END must name the first executable instruction's label."
                           + did_you_mean(st.operand, self.symtab))
        entry = self.symtab[st.operand][0]
        if not self.start <= entry < self.start + self.length:
            raise AsmError(
                "INVALID_ENTRY_POINT",
                f"END symbol '{st.operand}' points outside the program's allocated range",
            )
        self.entry = entry
        target = next((x for x in self.stmts if x.kind == "stmt" and x.label == st.operand), None)
        if target is not None and target.op in ("WORD", "BYTE", "RESW", "RESB"):
            self.diag(st.line, "ENTRY_NOT_INSTRUCTION",
                      f"END symbol '{st.operand}' labels a {target.op} data/storage statement, not an instruction",
                      2, "warning")

    def _add_analysis_warnings(self):
        referenced = set()
        for st in self.stmts:
            if st.op in OPTAB and st.op != "RSUB":
                symbol = st.operand[:-2] if st.operand.endswith(",X") else st.operand
                if symbol in self.symtab:
                    referenced.add(symbol)
            elif st.op == "END" and st.operand:
                referenced.add(st.operand)

        for symbol, (_, line) in self.symtab.items():
            if symbol not in referenced:
                self.diag(
                    line,
                    "UNUSED_LABEL",
                    f"Label '{symbol}' is never referenced",
                    1,
                    "warning",
                )

        instructions = {
            st.loc: st
            for st in self.stmts
            if st.loc is not None and st.op in OPTAB and st.valid and st.obj
        }
        if self.entry not in instructions:
            return

        control_ops = {"J", "JEQ", "JGT", "JLT", "JSUB"}
        if any(
            st.op in control_ops and st.operand.endswith(",X")
            for st in instructions.values()
        ):
            return

        call_returns = {
            st.loc + 3
            for st in instructions.values()
            if st.op == "JSUB" and st.loc + 3 in instructions
        }
        successors = {}
        for address, st in instructions.items():
            next_address = address + 3
            next_instruction = (
                {next_address} if next_address in instructions else set()
            )
            symbol = st.operand.split(",", 1)[0]
            target = (
                {self.symtab[symbol][0]}
                if symbol in self.symtab and self.symtab[symbol][0] in instructions
                else set()
            )
            if st.op == "J":
                successors[address] = target
            elif st.op in ("JEQ", "JGT", "JLT"):
                successors[address] = target | next_instruction
            elif st.op == "JSUB":
                successors[address] = target | next_instruction
            elif st.op == "RSUB":
                successors[address] = call_returns
            else:
                successors[address] = next_instruction

        reachable = set()
        pending = [self.entry]
        while pending:
            address = pending.pop()
            if address in reachable or address not in instructions:
                continue
            reachable.add(address)
            pending.extend(successors[address] - reachable)

        for address, st in instructions.items():
            if address not in reachable:
                self.diag(
                    st.line,
                    "UNREACHABLE_CODE",
                    f"Instruction at {address:04X} is unreachable from the entry point",
                    2,
                    "warning",
                )

    def _validate_object_code(self):
        occupied = []
        for st in self.stmts:
            if not st.obj:
                continue
            if len(st.obj) % 2 or not re.fullmatch(r"[0-9A-Fa-f]+", st.obj):
                self.diag(
                    st.line,
                    "OBJECT_CODE_GENERATION_ERROR",
                    "Generated object code is not an even-length hexadecimal string",
                    2,
                )
                continue

            byte_count = len(st.obj) // 2
            if byte_count != st.size:
                self.diag(
                    st.line,
                    "OBJECT_CODE_GENERATION_ERROR",
                    f"Generated {byte_count} bytes but Pass 1 reserved {st.size}",
                    2,
                )

            start, end = st.loc, st.loc + byte_count
            if any(start < prev_end and prev_start < end for prev_start, prev_end in occupied):
                self.diag(
                    st.line,
                    "ADDRESS_OVERLAP",
                    f"Generated object code at {start:04X} overlaps another object-code range",
                    2,
                )
            occupied.append((start, end))

    def _validate_hte(self, records):
        line = self.end_stmt.line if self.end_stmt else 1
        if len(records) < 2:
            self.diag(line, "OBJECT_PROGRAM_ERROR", "HTE output is missing required records", 2)
            return

        header = records[0].split("^")
        end_record = records[-1].split("^")
        if (
            len(header) != 4
            or header[0] != "H"
            or not re.fullmatch(r"[0-9A-Fa-f]{6}", header[2])
            or not re.fullmatch(r"[0-9A-Fa-f]{6}", header[3])
            or len(end_record) != 2
            or end_record[0] != "E"
            or not re.fullmatch(r"[0-9A-Fa-f]{6}", end_record[1])
        ):
            self.diag(line, "OBJECT_PROGRAM_ERROR", "HTE header or end record is malformed", 2)
            return

        header_start, header_length = int(header[2], 16), int(header[3], 16)
        header_end = header_start + header_length
        if header_start != self.start or header_length != self.length:
            self.diag(line, "OBJECT_PROGRAM_ERROR", "HTE header does not match the assembled program", 2)
        if header[1].strip() != self.name:
            self.diag(
                line,
                "OBJECT_PROGRAM_ERROR",
                f"HTE program name '{header[1].strip()}' differs from START name '{self.name}'",
                2,
            )

        occupied = []
        for record in records[1:-1]:
            fields = record.split("^")
            if (
                len(fields) < 4
                or fields[0] != "T"
                or not re.fullmatch(r"[0-9A-Fa-f]{6}", fields[1])
                or not re.fullmatch(r"[0-9A-Fa-f]{2}", fields[2])
                or any(
                    not field or len(field) % 2 or not re.fullmatch(r"[0-9A-Fa-f]+", field)
                    for field in fields[3:]
                )
            ):
                self.diag(line, "INVALID_TEXT_RECORD", "Generated Text record is malformed", 2)
                continue

            address, declared_length = int(fields[1], 16), int(fields[2], 16)
            actual_length = sum(len(field) // 2 for field in fields[3:])
            if actual_length > TEXT_MAX:
                self.diag(
                    line,
                    "TEXT_RECORD_OVERFLOW",
                    f"Text record contains {actual_length} bytes; maximum is {TEXT_MAX}",
                    2,
                )
            if actual_length != declared_length or address + actual_length > MEM_LIMIT:
                self.diag(
                    line,
                    "INVALID_TEXT_RECORD",
                    "Text record length or address range is inconsistent",
                    2,
                )

            end = address + actual_length
            if address < header_start or end > header_end:
                self.diag(
                    line,
                    "INVALID_TEXT_RECORD",
                    "Text record lies outside the program range in the HTE header",
                    2,
                )
            if any(address < prev_end and prev_start < end for prev_start, prev_end in occupied):
                self.diag(
                    line,
                    "ADDRESS_OVERLAP",
                    f"Text record at {address:04X} overlaps another Text record",
                    2,
                )
            occupied.append((address, end))

        end_address = int(end_record[1], 16)
        if end_address != self.entry:
            self.diag(
                line,
                "INVALID_ENTRY_POINT",
                "HTE end record does not match the resolved entry point",
                2,
            )

#  driver
    def run(self) -> dict:
        self.pass1()
        self.pass2()
        has_errors = any(d["severity"] == "error" for d in self.diags)
        if not has_errors:
            self._add_analysis_warnings()
        hte = []
        if not any(d["severity"] == "error" for d in self.diags):
            self._validate_object_code()
            if not any(d["severity"] == "error" for d in self.diags):
                hte = build_hte(self)
                self._validate_hte(hte)
        ok = not any(d["severity"] == "error" for d in self.diags)
        if not ok:
            hte = []
        self.diags.sort(key=lambda d: (d["line"], d["pass"]))
        return self._result(ok, hte)

    def _result(self, ok, hte) -> dict:
        rows = []
        for s in self.stmts:
            note = s.note
            if s.kind == "stmt" and s.valid and not s.obj and not note:
                note = "no object code"
            rows.append({
                "line": s.line, "kind": s.kind, "source": s.raw,
                "loc": f"{s.loc:04X}" if s.loc is not None and s.kind == "stmt" else "",
                "label": s.label, "op": s.op, "operand": s.operand,
                "object": s.obj, "note": note, "valid": s.valid,
            })
        nbytes = sum(len(s.obj) // 2 for s in self.stmts)
        errors = sum(d["severity"] == "error" for d in self.diags)
        return {
            "success": ok,
            "program": {"name": self.name, "start": f"{self.start:06X}", "length": f"{self.length:06X}",
                        "end": f"{self.start + self.length:04X}", "entry": f"{self.entry:06X}"},
            "symtab": sorted(({"symbol": k, "address": f"{a:04X}", "line": ln}
                              for k, (a, ln) in self.symtab.items()), key=lambda r: (r["address"], r["symbol"])),
            "statements": rows,
            "hte": hte,
            "pass1": self.trace1,
            "pass2": self.trace2,
            "diagnostics": self.diags,
            "stats": {
                "lines": len(self.stmts), "symbols": len(self.symtab), "object_bytes": nbytes,
                "text_records": sum(r.startswith("T") for r in hte),
                "errors": errors, "warnings": len(self.diags) - errors,
            },
        }


# HTE 
def build_hte(asm: SICAssembler) -> list[str]:
    """Header, Text (<=30 bytes each, new record after RESB/RESW gaps), End."""
    records = [f"H^{asm.name[:6]:<6}^{asm.start:06X}^{asm.length:06X}"]
    cur: list[str] = []
    cur_start, cur_len = 0, 0

    def flush():
        nonlocal cur, cur_len
        if cur:
            records.append(f"T^{cur_start:06X}^{cur_len:02X}^" + "^".join(cur))
        cur, cur_len = [], 0

    for st in asm.stmts:
        if st.kind != "stmt" or st.loc is None:
            continue
        if st.op in ("RESB", "RESW"):
            flush()                       # reserved storage = gap -> close record
            continue
        if not st.obj:
            continue
        n = len(st.obj) // 2
        if n > TEXT_MAX:                  # long BYTE constant: split by bytes
            flush()
            for i in range(0, n, TEXT_MAX):
                piece = st.obj[2 * i: 2 * (i + TEXT_MAX)]
                cur_start, cur, cur_len = st.loc + i, [piece], len(piece) // 2
                flush()
            continue
        if cur and cur_len + n > TEXT_MAX:  # next item would overflow 30 bytes
            flush()
        if not cur:
            cur_start = st.loc
        cur.append(st.obj)
        cur_len += n
    flush()
    records.append(f"E^{asm.entry:06X}")
    return records


# formatting 
def assemble(source: str, mode: str = "sic") -> dict:
    """Assemble source. mode 'sic' (default, standard SIC) or 'xe' (SIC/XE extension)."""
    if mode == "xe":
        from assembler_xe import assemble_xe        # imported lazily: SIC mode never depends on it
        return assemble_xe(source)
    if mode != "sic":
        raise ValueError(f"unknown mode '{mode}' (use 'sic' or 'xe')")
    return SICAssembler(source).run()


def format_symtab(r: dict) -> str:
    out = ["SYMBOL TABLE (SYMTAB)", "SYMBOL  ADDRESS  DEFINED-ON-LINE"]
    out += [f"{s['symbol']:<7} {s['address']:<8} {s['line']}" for s in r["symtab"]]
    return "\n".join(out)


def format_listing(r: dict) -> str:
    out = ["LINE  LOC   OBJECT CODE   SOURCE"]
    for s in r["statements"]:
        if s["kind"] == "blank":
            out.append(f"{s['line']:>4}")
        elif s["kind"] == "comment":
            out.append(f"{s['line']:>4}  {'':<4}  {'':<12}  {s['source']}")
        else:
            obj = s["object"] or "--"
            out.append(f"{s['line']:>4}  {s['loc']:<4}  {obj:<12}  {s['source']}")
    return "\n".join(out)


def format_objectcode(r: dict) -> str:
    out = ["LOC   OBJECT CODE   STATEMENT"]
    for s in r["statements"]:
        if s["kind"] != "stmt" or not s["loc"]:
            continue
        stmt = f"{s['label']:<7}{s['op']:<6}{s['operand']}".rstrip()
        out.append(f"{s['loc']:<5} {s['object'] or '(none)':<14} {stmt}"
                   + ("" if s["object"] else f"   ; {s['note'] or 'no object code'}"))
    return "\n".join(out)


def format_diagnostics(r: dict) -> str:
    if not r["diagnostics"]:
        return "No diagnostics."
    lines = []
    for diagnostic in r["diagnostics"]:
        lines.append(
            f"line {diagnostic['line']:>3}  pass {diagnostic['pass']}  "
            f"{diagnostic['severity'].upper():<7} {diagnostic['code']}: "
            f"{diagnostic['message']}"
        )
        if diagnostic.get("source"):
            lines.append(f"             > {diagnostic['source']}")
        lines.append(f"             Suggested fix: {diagnostic['suggestion']}")
    e = sum(d["severity"] == "error" for d in r["diagnostics"])
    w = len(r["diagnostics"]) - e
    lines.append(f"Summary: {e} error{'s' if e != 1 else ''}, {w} warning{'s' if w != 1 else ''}")
    return "\n".join(lines)


def verification_text(r: dict) -> str:
    """Canonical text used to compare against hand-calculated expected results."""
    out = ["SYMTAB"] + [f"{s['symbol']} {s['address']}" for s in r["symtab"]]
    out += ["OBJECT"] + [f"{s['loc']} {s['object']}" for s in r["statements"] if s["object"]]
    out += ["HTE"] + r["hte"]
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Standard SIC two-pass assembler")
    ap.add_argument("source", help="SIC assembly source file (.asm)")
    ap.add_argument("-o", "--out", help="directory for output files")
    ap.add_argument("--mode", choices=("sic", "xe"), default="sic",
                    help="sic = standard SIC (default, project scope); xe = SIC/XE extension")
    args = ap.parse_args(argv)
    path = Path(args.source)
    try:
        src = path.read_text(encoding="utf-8")
    except OSError as e:
        print(f"Cannot read {path}: {e}", file=sys.stderr)
        return 2
    r = assemble(src, args.mode)
    sections = [("SYMTAB", format_symtab(r)), ("LISTING", format_listing(r)),
                ("OBJECT CODE", format_objectcode(r)), ("DIAGNOSTICS", format_diagnostics(r))]
    if r["success"]:
        sections.append(("HTE PROGRAM", "\n".join(r["hte"])))
    else:
        sections.append(("HTE PROGRAM", "Not generated: fix the errors above."))
    for title, body in sections:
        print(f"\n===== {title} =====\n{body}")
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        stem = path.stem
        (out / f"{stem}_symtab.txt").write_text(format_symtab(r) + "\n")
        (out / f"{stem}_listing.txt").write_text(format_listing(r) + "\n")
        (out / f"{stem}_objcode.txt").write_text(format_objectcode(r) + "\n")
        (out / f"{stem}_diagnostics.txt").write_text(format_diagnostics(r) + "\n")
        if r["success"]:
            (out / f"{stem}.hte").write_text("\n".join(r["hte"]) + "\n")
        print(f"\nOutput files written to {out}/")
    return 0 if r["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
