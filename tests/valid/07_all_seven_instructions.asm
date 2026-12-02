. TEST 7 - every required instruction (LDA STA LDX ADD COMP TIX JLT) used once,
. indexed addressing, a backward jump (JLT LOOP), a RESW gap after 39 bytes of code/data.
ALLSEV  START   2000
START1  LDX     ZERO
LOOP    LDA     TABLE,X
        ADD     ONE
        STA     SUM
        COMP    LIMIT
        TIX     COUNT
        JLT     LOOP
        STA     TABLE,X
        RSUB
ZERO    WORD    0
ONE     WORD    1
LIMIT   WORD    100
COUNT   WORD    3
SUM     RESW    1
TABLE   RESW    3
        END     START1
