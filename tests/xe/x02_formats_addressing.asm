. SIC/XE test 2 - formats 1,2,3,4; immediate, indirect, indexed; relocatable immediate (+LDX #DATA)
. gets an M record; 29 bytes then the next item (3 bytes) does not fit -> new Text record.
FMT     START   100
FIRST   FIX
        TIO
        CLEAR   X
        RMO     S,T
        SHIFTL  A,3
        SVC     5
        TIXR    T
        LDA     #3
        +LDA    #3
        LDA     @PTR
        STA     DATA,X
        +LDX    #DATA
        RSUB
PTR     WORD    0
DATA    RESW    2
        END     FIRST
