. TEST 8 - reserved-storage gaps: program STARTS with RESB (first Text record begins
. after it), RESW followed by RESB (consecutive reservations = ONE gap), a 1-byte RESB gap.
GAPS    START   0200
BUF     RESB    4
FIRST   LDA     A1
        STA     BUF
GAP1    RESW    2
        RESB    3
A1      WORD    5
FLAG    BYTE    X'FF'
        RESB    1
B1      BYTE    C'OK'
        RSUB
        END     FIRST
