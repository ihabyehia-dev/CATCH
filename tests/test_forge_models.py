from dataclasses import FrozenInstanceError

import pytest

from catch.forge.models import (
    FORGE_SCHEMA_VERSION,
    GeneratedModule,
    UnsupportedFunction,
)
from catch.forge.models import TestCandidate as ForgeCandidate
from catch.forge.models import TestKind as ForgeKind


def test_candidate_serialization():
    candidate = ForgeCandidate(
        module_path="calc.py",
        function_name="add",
        qualified_name="add",
        test_name="test_add",
        kind=ForgeKind.CONTRACT,
        line=1,
        code="assert add(1, 2) == 3",
        reason="Documented behavior",
        requires_review=True,
    )

    data = candidate.to_dict()

    assert data["schema_version"] == FORGE_SCHEMA_VERSION
    assert data["id"] == "calc.py::add::test_add"
    assert data["kind"] == "contract"
    assert data["requires_review"] is True


def test_generated_module_serialization():
    module = GeneratedModule(
        module_path="calc.py",
        destination="tests/generated/test_calc.py",
        candidates=(),
        unsupported=(UnsupportedFunction("calc.py", "complex", 5, "Unsupported"),),
        source_code="",
        syntax_valid=True,
        source_sha256="abc",
    )

    data = module.to_dict()

    assert data["candidates"] == []
    assert data["unsupported"][0]["function_name"] == "complex"
    assert data["syntax_valid"] is True
    assert data["collision"] is False


def test_models_are_immutable():
    candidate = ForgeCandidate(
        module_path="calc.py",
        function_name="add",
        qualified_name="add",
        test_name="test_add",
        kind=ForgeKind.CONTRACT,
        line=1,
        code="pass",
        reason="Example",
        requires_review=True,
    )

    with pytest.raises(FrozenInstanceError):
        candidate.test_name = "changed"
