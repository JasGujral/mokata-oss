# Calculator
AC-1 lexer.tokens("12+3*4") == ["12", "+", "3", "*", "4"] (spaces ignored).
AC-2 calc.evaluate("12+3*4") == 24 (* and / bind tighter than + and -).
AC-3 calc.evaluate("8/0") raises ZeroDivisionError.
