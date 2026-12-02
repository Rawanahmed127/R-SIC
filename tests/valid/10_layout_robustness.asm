. TEST 10 - layout robustness: TAB separators, lower case, blank lines, comments, CRLF
fmt	start	0

a	lda	b	. load b
	sta	c
	rsub
. data follows
b	word	-1
c	resw	1
	end	a
