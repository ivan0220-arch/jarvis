from development_manager.tests.test_testing_dependency_index import (
    SOURCES, DIRECT, INDIRECT, analyze, registry,
)
from development_manager.execution.testing_impact import TestingImpactService


def test_targeted_change():
    service = TestingImpactService(analyze(SOURCES), registry())
    result = service.analyze(("jarvis.core",))

    assert not result.requires_full_suite
    assert result.required_files == (DIRECT, INDIRECT)
    assert result.catalog_complete


def test_unknown_change():
    service = TestingImpactService(analyze(SOURCES), registry())
    result = service.analyze(("jarvis/missing.py",))

    assert result.requires_full_suite
    assert len(result.required_files) == 3


def test_package_change():
    service = TestingImpactService(analyze(SOURCES), registry())
    result = service.analyze(("jarvis.__init__",))

    assert result.requires_full_suite
    assert len(result.required_files) == 3


def test_incomplete_mapping():
    service = TestingImpactService(
        analyze(SOURCES), registry((DIRECT, INDIRECT))
    )

    result = service.analyze(("jarvis.core",))

    assert result.requires_full_suite
    assert not result.catalog_complete


def test_critical_dependent():
    sources = dict(SOURCES)
    sources["jarvis/gateway/__init__.py"] = ""
    sources["jarvis/gateway/api/__init__.py"] = ""
    sources["jarvis/gateway/api/auth.py"] = "from jarvis.core import value"

    service = TestingImpactService(analyze(sources), registry())
    result = service.analyze(("jarvis.core",))

    assert result.requires_full_suite
    assert "Critical dependent affected" in result.full_suite_reasons


def test_critical_components():
    service = TestingImpactService(analyze(SOURCES), registry())

    assert service._critical("development_manager.core.application")
    assert service._critical("development_manager.execution.runtime_supervisor")
    assert service._critical("development_manager.execution.testing_impact")
    assert service._critical("jarvis.gateway.api.auth")
