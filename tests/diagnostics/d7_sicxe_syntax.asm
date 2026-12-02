XE      START   1000
        LDA     #5
        LDA     @A
        +JSUB   A
        ADDR    A
A       WORD    1
        END
