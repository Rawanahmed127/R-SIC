# SIC Assembler Diagnostics

Every diagnostic returned by the assembler contains:

| Field | Description |
|---|---|
| `code` | Stable `UPPER_SNAKE_CASE` diagnostic identifier |
| `line` | 1-based source line |
| `pass` | Pass that detected the issue (`1` or `2`) |
| `severity` | `error` or `warning` |
| `message` | Explanation of the specific issue |
| `suggestion` | Actionable next step |

Errors prevent HTE output. Warnings are shown without marking an otherwise
valid assembly as failed.

## Program and labels

| Code | Meaning |
|---|---|
| `INVALID_PROGRAM_NAME` | START program name has invalid characters, does not begin with a letter, or exceeds 6 characters |
| `INVALID_LABEL` | A source label has invalid characters or does not begin with a letter |
| `LABEL_TOO_LONG` | A source label exceeds 6 characters |
| `DUPLICATE_LABEL` | Label has already been defined |
| `MISSING_LABEL` | START is missing its required program name |

## Instructions and operands

| Code | Meaning |
|---|---|
| `UNSUPPORTED_OPCODE` | Operation code is not a supported SIC instruction |
| `INVALID_OPERAND` | Instruction operand is not a valid SIC symbol operand |
| `MISSING_OPERAND` | Required instruction or directive operand is absent |
| `UNDEFINED_SYMBOL` | Referenced symbol is not defined |
| `INVALID_INDEX_REGISTER` | Indexed addressing uses a register other than X |
| `INVALID_CONSTANT` | A SIC instruction uses an unsupported literal constant |

## Address and memory

| Code | Meaning |
|---|---|
| `ADDRESS_RANGE` | START address is outside the SIC address range |
| `MEMORY_OVERFLOW` | Allocated program exceeds the 32 KB SIC memory space |
| `INVALID_RESERVATION_SIZE` | RESB or RESW does not have a positive decimal size |
| `INVALID_WORD_VALUE` | WORD is not a decimal integer or does not fit in 24 bits |
| `INVALID_BYTE_VALUE` | BYTE is not a supported ASCII or hexadecimal constant |
| `ADDRESS_OVERLAP` | Generated object-code ranges overlap |

## Directives

| Code | Meaning |
|---|---|
| `INVALID_START_DIRECTIVE` | START address is not valid hexadecimal or exceeds 7FFF |
| `INVALID_END_DIRECTIVE` | END has an invalid operand format or more than one operand |
| `MISSING_END_DIRECTIVE` | Program has no END directive |
| `ENTRY_NOT_INSTRUCTION` | (warning) END names a WORD/BYTE/RESW/RESB label, not an instruction |
| `MISSING_START_DIRECTIVE` | (warning) Program does not begin with START; address 0000 assumed |
| `INVALID_DIRECTIVE` | Directive is not supported by this standard-SIC assembler |
| `INVALID_DIRECTIVE_ORDER` | START is misplaced, or a statement follows END |

## Object program

| Code | Meaning |
|---|---|
| `OBJECT_CODE_GENERATION_ERROR` | Generated object code fails validation |
| `INVALID_TEXT_RECORD` | A generated Text record has invalid fields or length |
| `TEXT_RECORD_OVERFLOW` | A generated Text record exceeds 30 bytes |
| `INVALID_ENTRY_POINT` | END resolves outside the allocated program range |
| `OBJECT_PROGRAM_ERROR` | Generated HTE header or end record is invalid |

## Warnings

| Code | Meaning |
|---|---|
| `UNUSED_LABEL` | Defined label is never referenced |
| `UNREACHABLE_CODE` | Instruction cannot be reached by the static control-flow analysis |

The assembler also reports `SYNTAX_ERROR` for malformed source-line layout.
Static unreachable-code analysis is conservative: it skips that warning when
indexed control-flow makes branch targets dynamic.
There is no expected-project-name input, so a `PROGRAM_NAME_MISMATCH` warning
is not emitted. An HTE header that differs from START is reported as an
`OBJECT_PROGRAM_ERROR`.


## Diagnostic output format
Each diagnostic carries `line`, `source` (the offending statement), `code`, `message`, `pass`,
`severity` and `suggestion`. Suggestions are context-aware: *Did you mean* for misspelled labels
and mnemonics, a SIC/XE callout for `#`, `@`, `+JSUB`, `ADDR`..., a hint to use `BYTE X'..'` for
hex data, and so on. The CLI/GUI end the list with `Summary: N errors, M warnings`.

## Additional codes in SIC/XE mode
| Code | Meaning |
|---|---|
| `DISPLACEMENT_OUT_OF_RANGE` | Format 3 target not reachable by PC-relative (-2048..2047) or base-relative (0..4095), or an absolute value over 4095; hint suggests `+` format 4 or `BASE` |
| `INVALID_REGISTER` | Register name is not A X L B S T F (PC, SW) |
| `INVALID_LITERAL` | Literal is not `=C'..'`, `=X'..'` or `=decimal` |
| `INVALID_EXPRESSION` | Relative symbols multiplied/divided, or result neither absolute nor relative |
| `UNSUPPORTED_DIRECTIVE` | CSECT / EXTDEF / EXTREF / ORG / USE |
