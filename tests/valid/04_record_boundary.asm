. TEST 4 - 27 bytes of instructions, then a 5-byte BYTE constant that would make
. 32 bytes: the assembler must close the record at 27 bytes and start a new one.
BOUND   START   4000
S1      LDA     V1
        ADD     V1
        ADD     V1
        ADD     V1
        ADD     V1
        ADD     V1
        ADD     V1
        ADD     V1
        STA     V2
MSG     BYTE    C'ABCDE'
V1      WORD    1
V2      RESW    1
        END     S1
