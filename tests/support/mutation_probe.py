"""Mutation spike target (03-test-strategy.md §6, P0-S01-T09); mutation_gate.py --probe."""


def add(a, b):  # type: ignore[no-untyped-def]
    return a + b
