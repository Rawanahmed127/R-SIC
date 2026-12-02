# SIC Studio - Standard SIC Two-Pass Assembler (ECE3502)

Python assembler + Flask API + React dashboard. Implements **standard SIC only**.

## Run

```bash
# 1. command line (needs only Python 3.10+, no packages)
python backend/assembler.py tests/valid/01_loop_forward_refs.asm -o out/

# 2. automated verification (expected vs actual, writes tests/TEST_REPORT.md)
python tests/run_tests.py

# 3. diagnostic + simulator unit tests
python -m unittest discover -s tests -p "test_*.py"

# 4. GUI
pip install -r backend/requirements.txt
python backend/app.py                       # API on http://127.0.0.1:5000
cd frontend && npm install && npm run dev   # UI on http://localhost:5173
# optional single-server mode: npm run build, then open http://127.0.0.1:5000
```

## Source format (input conventions)

| Item | Rule |
|---|---|
| Layout | Free format, whitespace separated: `LABEL  OP  OPERAND` |
| Label | Only if the line starts in column 1 (a column-1 `END`/`RSUB`/mnemonic with no label is read as the operation). 1-6 chars, letter first, then letters/digits/`_`. Case-insensitive |
| Op / operand | Indented. Operation codes are case-insensitive |
| Comments | A line starting with `.`, or `.` after the operand (`LDA X . note`) |
| START | `NAME START hex` (hex, no `0x`), max 7FFF. Program name = label (max 6 chars) |
| WORD / RESW / RESB | **Decimal**. WORD accepts negatives (24-bit two's complement); RESW/RESB >= 1 |
| BYTE | `C'text'` (ASCII, no embedded `'`) or `X'hex'` (even number of digits) |
| Indexed | `SYMBOL,X` (sets the x-bit, +8000) |
| END | `END label` gives the execution address; `END` alone uses the start address |

Instructions: LDA STA LDX ADD COMP TIX JLT (required) plus LDL STX STL SUB MUL DIV JEQ JGT J AND OR JSUB RSUB LDCH STCH.
Directives: START END BYTE WORD RESB RESW.

## Design (data flow)

`parse_line` -> `Stmt` list -> **Pass 1** (LOCCTR, SYMTAB, duplicate detection, length) -> **Pass 2** (SYMTAB lookup incl. forward references, object code, x-bit) -> `build_hte` (30-byte Text records; RESB/RESW closes a record; a statement is never split across records, except BYTE constants longer than 30 bytes) -> formatters / Flask API / React UI.
Errors and warnings carry a stable code, line number, pass, description, and suggested fix. See [docs/DIAGNOSTIC_CODES.md](docs/DIAGNOSTIC_CODES.md) for the diagnostic catalog. HTE records are only produced when there are no errors.

## Extra features (for the bonus ranking)

Live assembly, error-line highlighting with click-to-jump, Pass 1 / Pass 2 traces that show each calculation, HTE memory-map view, SIC and SIC/XE CPU simulators (step/back/play, registers, memory, device I/O), in-app test suite with expected vs actual, open/save/export, dark/light theme.

## Known limitations

Besides the 7 required instructions the assembler also accepts LDL STX STL SUB MUL DIV JEQ JGT J AND OR JSUB RSUB LDCH STCH; any other mnemonic is reported as UNSUPPORTED_OPCODE.

Standard SIC mode: no SIC/XE, literals, EQU, ORG, relocation records or I/O instructions in the SIC simulator (SIC/XE mode has all of these except ORG). Operands must be symbols (no numeric or arithmetic operands). `C'...'` cannot contain a quote. Symbols are limited to 6 characters.

## Deliverables checklist

Source code (this folder), test package (`tests/`: sources, hand-calculated `expected/`, `actual/`, `TEST_REPORT.md`, diagnostics), `docs/DEFECT_LOG.md`, `docs/DIAGNOSTIC_CODES.md`. You still need to write the report, slides, task plan, contribution logs, and peer assessments yourselves.


## Test suite summary
| Layer | Files | What it proves |
|---|---|---|
| Valid programs, hand-calculated expected | `tests/valid/01-11`, `tests/expected/` | SYMTAB, object code and HTE match independently derived answers (forward refs, all 7 instructions, indexed, WORD/BYTE C/X, RESB/RESW gaps, 30-byte boundary, >30-byte data, layout robustness) |
| Diagnostic programs | `tests/diagnostics/d1-d7` | Duplicate label, undefined symbol, unsupported opcode, multi-error reporting, bad data directives, missing END, SIC/XE syntax |
| Diagnostic quality | `tests/test_diagnostic_quality.py` | Hints, did-you-mean, source echo, ordering, summary, warnings |
| Invariants | `tests/test_invariants.py` | 400 seeded random programs: LOCCTR, SYMTAB, Text-record size/order/overlap, gaps never emitted |
| Simulator | `tests/test_simulator.py` | Byte-offset indexed addressing, TIX |
| SIC/XE simulator | `tests/test_simulator_xe.py` | 27 hand-derived checks: COPY program with I/O, formats 1-4, all addressing modes, signed arithmetic, shifts, floating point, stop conditions |

Policy (documented for test 09): a BYTE constant longer than 30 bytes is split into 30-byte pieces in
its own Text records; the next statement starts a new Text record.

Run everything: `python tests/run_tests.py && python -m unittest discover -s tests -p "test_*.py"`


## Optional SIC/XE mode (extension - not part of the project scope)
Standard SIC is the default and is what the project requires. SIC/XE is a separate module
(`backend/assembler_xe.py`) selected explicitly, so SIC behaviour is never affected:

```
python backend/assembler.py program.asm                 # standard SIC (default)
python backend/assembler.py program.asm --mode xe       # SIC/XE
```
Web API: `POST /api/assemble` with `{"source": "...", "mode": "xe"}` (omit `mode` for SIC).

| Feature | SIC/XE mode |
|---|---|
| Formats | 1, 2, 3 and 4 (`+` prefix); complete SIC/XE instruction set (42 + 11 + 6 mnemonics) |
| Addressing | simple, immediate `#`, indirect `@`, indexed `,X`, PC-relative (-2048..2047), base-relative (0..4095), direct |
| Directives | START END BYTE WORD RESB RESW BASE NOBASE EQU LTORG |
| Literals | `=C'..'`, `=X'..'`, `=decimal`; pool placed at LTORG / END, duplicates share one entry |
| Expressions | `+ - * /`, parentheses, `*` (LOCCTR); relative/absolute tracking (relative - relative = absolute) |
| Object program | H, T (30-byte records, gaps closed at RESB/RESW), **M** (one per relocatable format-4 operand), E |
| Not supported | control sections / linking (CSECT EXTDEF EXTREF), ORG, USE |

Notes: expressions must not contain spaces; labels are 1-6 characters; EQU operands must use symbols
defined earlier; numbers are decimal, START is hexadecimal.

SIC/XE tests: `tests/xe/x01-x03` (x01 is the textbook COPY program, whose object program is
reproduced exactly) and `tests/test_xe.py` (encodings, +2047/-2048 PC-relative and 4095/4096
base-relative boundaries, literals, EQU, every diagnostic, mode separation).
Run: `python -m unittest tests.test_xe`


## SIC/XE simulator (`backend/simulator_xe.py`)
Select **SIC/XE** in the header, assemble, open the **Simulator** tab (or `POST /api/simulate` with
`{"source": "...", "mode": "xe", "input": "text for device F1"}`; `max_steps` defaults to 20000, capped at 30000).

| Area | Behaviour |
|---|---|
| Registers | A X L B S T (24 bit), F (48-bit float, shown with its decimal value), PC, SW (`<` `=` `>`) |
| Instructions | Every format 1, 2, 3 and 4 instruction the assembler accepts. Standard-SIC encodings (n = i = 0) also run. LPS, SSK, STI, SIO, HIO and SVC are decoded and shown but have no effect |
| Addressing | simple, immediate, indirect, indexed, PC-relative, base-relative, direct; the effective address of every step is reported |
| Floating point | 1 sign / 11 exponent (excess 1024) / 36 fraction bits; ADDF SUBF MULF DIVF COMPF LDF STF FIX FLOAT NORM. Arithmetic is done in doubles and truncated to 36 fraction bits |
| Shifts | `SHIFTL` is circular on 24 bits, `SHIFTR` is arithmetic (sign bit kept) |
| Devices | `TD` always reports ready (SW = `<`). `RD` returns the next byte of the **Input** box for device F1, then `00` once it is used up (the textbook end-of-record marker). `WD` appends to the **Output** console |
| Start / stop | Execution starts at the END address with L = first address after the program, so `RSUB` / `J @RETADR` out of the main routine ends the run ("returned to the caller"). It also stops on: `J` to itself, division by zero, a store to an immediate operand, an unknown opcode, executing empty memory (`000000`), or the step limit |
| Memory view | The program image plus anything written within 4 KB of it; writes elsewhere are still executed but not drawn |

Demo programs in `tests/xe_sim/` (listed under "SIC/XE simulator demo" in the sample menu):
`s01` sum a table using base-relative + indexed addressing, `s02` upper-case filter using RD/WD, `s03` floating point.
The textbook COPY program (`tests/xe/x01`) also runs: with input `HELLO` it writes `HELLOEOF` to device 05.


## Deploy online (Render)

This repository includes a Dockerfile for deploying the React frontend and Flask
backend together as one Render web service.

1. Create a new GitHub repository and upload the contents of this project folder
   (the `Dockerfile` and `render.yaml` should be at the repository root).
2. On Render, choose **New → Blueprint** and connect that GitHub repository.
   Render will detect `render.yaml`; approve creation of the `sic-studio` service.
   Alternatively, choose **New → Web Service**, select the repository, and set
   the Runtime to **Docker**.
3. Wait for the first deployment to finish. Open the `onrender.com` URL.
4. Check `<your-url>/api/health`; it should return JSON with `"status": "ok"`.

The React build and Flask API are served from the same domain, so the frontend's
relative `/api/...` requests work without a separate API URL. The free Render
service may sleep after inactivity and take a short time to wake up on the next visit.
#   R - S I C  
 