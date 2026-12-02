. SIC/XE simulator demo 3 - 48-bit floating point.
. (1.5 + 2.25) * 2.0 = 7.5 -> stored at RESF; FIX truncates it to 7 in A -> stored at RESI;
. FLOAT then turns the integer 5 into 5.0 in F.
FLTDEM START   0
FIRST   LDF     ONEHLF
        ADDF    TWOQ
        MULF    TWO
        STF     RESF
        FIX
        STA     RESI
        LDA     #5
        FLOAT
        RSUB
ONEHLF BYTE    X'401C00000000'
TWOQ    BYTE    X'402900000000'
TWO     BYTE    X'402800000000'
RESF    RESB    6
RESI    RESW    1
        END     FIRST
