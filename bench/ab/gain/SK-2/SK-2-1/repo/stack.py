class Stack:
    def __init__(self):
        self._xs = []

    def push(self, x):
        self._xs.append(x)

    def pop(self):
        return self._xs.pop() if self._xs else None

    def peek(self):
        return self._xs[-1]
