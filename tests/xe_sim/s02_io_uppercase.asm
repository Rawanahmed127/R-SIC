. SIC/XE simulator demo 2 - device I/O. Reads characters from device F1 until a 00 byte,
. converts a-z to upper case and writes every character to device 05.
. Type text in the Input box above the registers, e.g.  Hello, SIC/XE!   ->   HELLO, SIC/XE!
UPPER   START   0
FIRST   CLEAR   S
LOOP    TD      INDEV
        JEQ     LOOP
        RD      INDEV
        COMPR   A,S
        JEQ     DONE
        COMP    #97
        JLT     SKIP
        COMP    #122
        JGT     SKIP
        SUB     #32
SKIP    TD      OUTDEV
        JEQ     SKIP
        WD      OUTDEV
        J       LOOP
DONE    RSUB
INDEV   BYTE    X'F1'
OUTDEV  BYTE    X'05'
        END     FIRST
