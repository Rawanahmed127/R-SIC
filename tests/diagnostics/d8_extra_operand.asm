EXTRA   START   1000
FIRST   LDA     VALUE, EXTRA
        LDA     VALUE,Y
        STA     VALUE,X,Y
        STA     VALUE,
        LDA     VALUE
        LDA     VALUE,X
VALUE   WORD    1
        END     FIRST
