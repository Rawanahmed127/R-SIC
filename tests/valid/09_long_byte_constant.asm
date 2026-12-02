. TEST 9 - BYTE constant longer than 30 bytes (40 chars = 40 bytes).
. Policy: a constant > 30 bytes is split into 30-byte pieces in its own Text records;
. the statement after it starts a new Text record.
BIG     START   0000
        LDA     MSG
MSG     BYTE    C'ABCDEFGHIJABCDEFGHIJABCDEFGHIJABCDEFGHIJ'
        RSUB
        END
