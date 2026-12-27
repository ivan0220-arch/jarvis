from __future__ import annotations

from dataclasses import asdict, dataclass, replace

from development_manager.intelligence.python_source_analysis import (
    PythonSourceAnalyzer,
    SourceAnalysis,
    SyntaxDiagnostic,
)

from development_manager.intelligence.project_structure_analysis import (
    ProjectStructure,
    ProjectStructureAnalyzer,
)

from development_manager.intelligence.python_import_analysis import (
    PythonImportAnalyzer,
    ResolvedImport,
)

from development_manager.intelligence.python_complexity_analysis import (
    PythonComplexityAnalyzer,
    ComplexityReport,
)

from development_manager.intelligence.python_quality_analysis import (
    PythonQualityAnalyzer,
    QualityReport,
)

from development_manager.intelligence.dependency_mapping import (
    DependencyGraph,
    DependencyGraphBuilder,
)


@dataclass(frozen=True, slots=True)
class ModuleAnalysisReport:
    module: str
    source: SourceAnalysis
    imports: tuple[ResolvedImport, ...] = ()
    complexity: ComplexityReport | None = None
    quality: QualityReport | None = None


@dataclass(frozen=True, slots=True)
class CodeAnalysisReport:
    structure: ProjectStructure
    modules: tuple[ModuleAnalysisReport, ...]
    graph: DependencyGraph

    @property
    def successful_modules(self):
        return sum(
            item.source.success
            for item in self.modules
        )

    @property
    def failed_modules(self):
        return tuple(
            item.module
            for item in self.modules
            if not item.source.success
        )

    @property
    def total_lines(self):
        return sum(
            item.source.line_count
            for item in self.modules
        )

    @property
    def quality_findings(self):
        return sum(
            item.quality.finding_count
            for item in self.modules
            if item.quality is not None
        )

    @property
    def high_risk_findings(self):
        return sum(
            item.quality.high_risk_count
            for item in self.modules
            if item.quality is not None
        )

    def to_dict(self):
        return {
            "summary": {
                "module_count": len(self.modules),
                "successful_modules": self.successful_modules,
                "failed_modules": list(self.failed_modules),
                "total_lines": self.total_lines,
                "quality_findings": self.quality_findings,
                "high_risk_findings": self.high_risk_findings,
                "dependency_count": len(self.graph.edges),
            },
            "structure": asdict(self.structure),
            "modules": [
                asdict(item)
                for item in self.modules
            ],
            "graph": asdict(self.graph),
            "cycles": self.graph.cycles(),
        }


class CodeAnalysisEngine:
    def __init__(
        self,
        *,
        max_modules=3000,
        max_total_chars=8_000_000,
        parser=None,
    ):
        for value in (max_modules, max_total_chars):
            if type(value) is not int or value < 1:
                raise ValueError("Invalid project analysis limit")

        self.max_modules = max_modules
        self.max_total_chars = max_total_chars

        self._parser = (
            parser if parser is not None
            else PythonSourceAnalyzer()
        )

        self._complexity = PythonComplexityAnalyzer(
            self._parser
        )

        self._quality = PythonQualityAnalyzer(
            parser=self._parser
        )

    def analyze(self, sources):
        if not isinstance(sources, dict):
            raise TypeError("Sources must be a dictionary")

        if len(sources) > self.max_modules:
            raise ValueError("Too many project modules")

        if any(
            not isinstance(source, str)
            for source in sources.values()
        ):
            raise TypeError("Source must be a string")

        if sum(
            len(source)
            for source in sources.values()
        ) > self.max_total_chars:
            raise ValueError("Project source exceeds limit")

        structure = ProjectStructureAnalyzer.summarize({
            "modules": {
                name: [] for name in sources
            }
        })

        normalized = {}

        for name, source in sources.items():
            single = ProjectStructureAnalyzer.summarize({
                "modules": {name: []}
            })

            normalized[single.modules[0].name] = source

        import_analyzer = PythonImportAnalyzer(
            structure
        )

        reports = []
        imports_by_module = {}

        for module in structure.modules:
            name = module.name
            source = normalized[name]
            line_count = len(source.splitlines())

            try:
                tree = self._parser.parse_tree(source, name)

            except (SyntaxError, ValueError) as exc:
                diagnostic = SyntaxDiagnostic(
                    message=getattr(exc, "msg", str(exc)),
                    line=getattr(exc, "lineno", None),
                    column=getattr(exc, "offset", None),
                )

                reports.append(
                    ModuleAnalysisReport(
                        module=name,
                        source=SourceAnalysis(
                            filename=name,
                            success=False,
                            line_count=line_count,
                            diagnostic=diagnostic,
                        ),
                    )
                )

                continue

            analysis = self._parser.analyze_tree(
                tree, name, line_count
            )

            imports = import_analyzer.analyze(
                name, analysis
            )

            complexity = self._complexity.analyze_tree(
                tree
            )

            quality = self._quality.analyze_tree(
                tree, name, complexity
            )

            imports_by_module[name] = imports

            reports.append(
                ModuleAnalysisReport(
                    module=name,
                    source=analysis,
                    imports=imports,
                    complexity=complexity,
                    quality=quality,
                )
            )

        imports_map = {
            report.module: tuple(sorted({
                "." * item.level + item.module
                for item in report.source.imports
            }))
            for report in reports
        }

        structure = replace(
            structure,
            modules=tuple(
                replace(
                    module,
                    imports=imports_map[module.name],
                )
                for module in structure.modules
            ),
        )

        graph = DependencyGraphBuilder().build(
            structure, imports_by_module
        )

        return CodeAnalysisReport(
            structure=structure,
            modules=tuple(reports),
            graph=graph,
        )
