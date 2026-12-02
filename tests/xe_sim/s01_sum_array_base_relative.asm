. SIC/XE simulator demo 1 - sum a byte table with indexed + base-relative addressing.
. TABLE is more than 2047 bytes away, so LDCH TABLE,X must use B (set by LDB / BASE).
. Format 2 instructions (CLEAR, ADDR, TIXR) do the loop bookkeeping.
. Expected result: 10+20+30+40+50 = 150 = 000096 stored at RESULT (and left in S).
SUMARR  START   0
FIRST   +LDB    #TABLE
        BASE    TABLE
        CLEAR   A
        CLEAR   S
        CLEAR   X
        LDT     #5
LOOP    LDCH    TABLE,X
        ADDR    A,S
        TIXR    T
        JLT     LOOP
        STS     RESULT
        RSUB
RESULT  RESW    1
GAP     RESB    3000
TABLE   BYTE    X'0A141E2832'
        END     FIRST
