. TEST 3 - START 0, 39 contiguous bytes (30 + 9), then a RESW gap, then more data.
TEST3   START   0
MAIN    LDA     A1
        ADD     A2
        ADD     A3
        STA     RES
        LDX     IDX
        ADD     TBL,X
        TIX     CNT
        JLT     MAIN
        COMP    A1
        RSUB
A1      WORD    10
A2      WORD    20
A3      WORD    30
RES     RESW    1
IDX     WORD    0
CNT     WORD    3
TBL     BYTE    C'ABCDE'
        END     MAIN
