from catch.mutator.operators import collect_mutants


def test_exact_mutation_limit_is_not_truncated():
    source = "def f(x):\n    return x\n"
    mutants, truncated, unsupported = collect_mutants(source, "example.py", max_sites=1)
    assert len(mutants) == 1
    assert truncated is False
    assert unsupported == 0


def test_exceeding_mutation_limit_is_truncated():
    source = "def f(x):\n    return x + 1\n"
    mutants, truncated, unsupported = collect_mutants(source, "example.py", max_sites=1)
    assert len(mutants) == 1
    assert truncated is True
    assert unsupported == 0
