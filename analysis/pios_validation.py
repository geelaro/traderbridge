"""Frozen research protocol. No persistence or market I/O."""


def independent(sources):
    return len(sources)==4 and all(sources) and len(set(sources))==4
