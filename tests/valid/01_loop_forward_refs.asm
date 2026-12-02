. TEST 1 - all 7 required instructions, indexed addressing, forward references,
. 33 contiguous object-code bytes (Text record split) and a trailing RESW gap.
SUM     START   1000
FIRST   LDX     ZERO
        LDA     ZERO
LOOP    ADD     TABLE,X
        TIX     COUNT
        JLT     LOOP
        COMP    LIMIT
        STA     TOTAL
        RSUB
ZERO    WORD    0
COUNT   WORD    5
LIMIT   WORD    100
TABLE   RESW    5
TOTAL   RESW    1
        END     FIRST
