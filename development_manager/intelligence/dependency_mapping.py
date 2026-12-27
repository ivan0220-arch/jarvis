from __future__ import annotations

from dataclasses import dataclass

from development_manager.intelligence.project_structure_analysis import (
    ProjectStructure,
)

from development_manager.intelligence.python_import_analysis import (
    ImportKind,
    ResolvedImport,
)


@dataclass(frozen=True, slots=True)
class DependencyGraph:
    modules: tuple[str, ...]
    edges: tuple[tuple[str, str], ...]
    unanalyzed_modules: tuple[str, ...] = ()
    unmapped_targets: tuple[tuple[str, str], ...] = ()

    def _validate_module(self, module):
        if module not in self.modules:
            raise ValueError(f"Unknown module: {module}")

    def dependencies(self, module):
        self._validate_module(module)

        return tuple(sorted({
            target
            for source, target in self.edges
            if source == module
        }))

    def dependents(self, module):
        self._validate_module(module)

        return tuple(sorted({
            source
            for source, target in self.edges
            if target == module
        }))

    def _adjacency(self, reverse=False):
        graph = {
            module: set()
            for module in self.modules
        }

        for source, target in self.edges:
            if reverse:
                graph[target].add(source)
            else:
                graph[source].add(target)

        return graph

    def _reachable(self, module, reverse=False):
        self._validate_module(module)

        graph = self._adjacency(reverse)
        visited = {module}
        pending = list(graph[module])

        while pending:
            current = pending.pop()

            if current in visited:
                continue

            visited.add(current)
            pending.extend(graph[current] - visited)

        visited.discard(module)

        return tuple(sorted(visited))

    def transitive_dependencies(self, module):
        return self._reachable(module)

    def transitive_dependents(self, module):
        return self._reachable(module, reverse=True)

    def cycles(self):
        graph = self._adjacency()
        reversed_graph = self._adjacency(reverse=True)

        visited = set()
        finished = []

        for root in self.modules:
            if root in visited:
                continue

            stack = [(root, False)]

            while stack:
                node, expanded = stack.pop()

                if expanded:
                    finished.append(node)
                    continue

                if node in visited:
                    continue

                visited.add(node)
                stack.append((node, True))

                for child in graph[node]:
                    if child not in visited:
                        stack.append((child, False))

        visited.clear()
        cycles = []

        for root in reversed(finished):
            if root in visited:
                continue

            component = set()
            pending = [root]

            while pending:
                node = pending.pop()

                if node in visited:
                    continue

                visited.add(node)
                component.add(node)

                pending.extend(
                    reversed_graph[node] - visited
                )

            if len(component) > 1:
                cycles.append(tuple(sorted(component)))

            elif root in graph[root]:
                cycles.append((root,))

        return tuple(sorted(cycles))


class DependencyGraphBuilder:
    def build(
        self,
        structure: ProjectStructure,
        imports_by_module: dict[
            str, tuple[ResolvedImport, ...]
        ],
    ) -> DependencyGraph:
        modules = {
            module.name
            for module in structure.modules
        }

        unknown = set(imports_by_module) - modules

        if unknown:
            raise ValueError(
                f"Unknown modules: {sorted(unknown)}"
            )

        edges = set()
        unmapped = set()

        for source, imports in imports_by_module.items():
            for record in imports:
                if not isinstance(record, ResolvedImport):
                    raise TypeError("Invalid resolved import")

                if record.kind != ImportKind.INTERNAL:
                    continue

                if record.target not in modules:
                    unmapped.add((
                        source,
                        record.target or record.requested,
                    ))
                    continue

                edges.add((source, record.target))

        return DependencyGraph(
            modules=tuple(sorted(modules)),
            edges=tuple(sorted(edges)),
            unanalyzed_modules=tuple(sorted(
                modules - set(imports_by_module)
            )),
            unmapped_targets=tuple(sorted(unmapped)),
        )
