. TEST 6 - RSUB and END written in column 1 (no label), lower-case operands,
. indexed addressing with a space (TAB , x) and a RESW gap at the end.
COL1    START   0100
BEGIN   LDX     ZERO
LP      LDA     TAB , x
        TIX     CNT
        JLT     LP
RSUB
ZERO    WORD    0
CNT     WORD    2
TAB     RESW    2
END     BEGIN
