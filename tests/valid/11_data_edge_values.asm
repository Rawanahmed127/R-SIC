. TEST 11 - data edge values: WORD max/min/zero, C' ' C'.' (space and period inside a
. character constant are data, not comment), X'00', mixed-case hex, END without operand.
DATA    START   4000
W1      WORD    16777215
W2      WORD    -8388608
W3      WORD    0
C1      BYTE    C'A'
C2      BYTE    C' '
C3      BYTE    C'.'
H1      BYTE    X'00'
H2      BYTE    X'0aB1'
        RSUB
        END
