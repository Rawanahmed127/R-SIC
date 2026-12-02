. TEST 2 - WORD (negative), C'' BYTE, X'' BYTE, RESB and RESW gaps in the middle.
DATA    START   2000
BEGIN   LDA     ALPHA
        STA     BETA
        RSUB
ALPHA   WORD    -1
MSG     BYTE    C'HELLO'
BUF     RESB    10
HEXV    BYTE    X'F1A2'
BETA    RESW    2
LAST    BYTE    C'OK'
        END     BEGIN
