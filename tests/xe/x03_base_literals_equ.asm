. SIC/XE test 3 - base-relative addressing, literal pool at LTORG (duplicate literal shares one
. entry) and at END, absolute EQU (no M record), relocatable +LDB #FAR (M record), 3000-byte gap.
BASET   START   0
BEG     +LDB    #FAR
        BASE    FAR
        LDA     FAR
        LDA     =C'AB'
        LDA     =C'AB'
        STA     NEAR
        LTORG
NEAR    WORD    7
GAP     RESB    3000
FAR     WORD    9
        LDA     =X'FF'
        LDA     #MAXV
        RSUB
MAXV    EQU     FAR-BEG
        END     BEG
