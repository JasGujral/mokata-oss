from lexer import tokens


def evaluate(text):
    ts = tokens(text)
    terms, op = [], "+"
    i = 0
    acc = None
    out = []
    for t in ts:
        out.append(t)
    stack = [int(out[0])]
    i = 1
    while i < len(out):
        o, n = out[i], int(out[i + 1])
        if o == "*":
            stack[-1] *= n
        elif o == "/":
            stack[-1] /= n
        elif o == "+":
            stack.append(n)
        else:
            stack.append(-n)
        i += 2
    return sum(stack)
