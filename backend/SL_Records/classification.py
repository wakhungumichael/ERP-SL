"""One classification identity can appear under several file-plan parents."""
from collections import defaultdict, deque

from rest_framework.exceptions import ValidationError

from .models import Classification


def classification_locations(tenant, pk):
    """Load only the selected classification and its tenant-scoped ancestors."""
    seen = {}
    parents = {}
    pending = {pk}
    through = Classification.additional_parents.through
    while pending:
        rows = list(Classification.objects.filter(tenant=tenant, pk__in=pending).values("id", "name", "code", "parent_id"))
        current = {row["id"] for row in rows}
        if not current:
            break
        for row in rows:
            seen[row["id"]] = row
            parents[row["id"]] = {row["parent_id"]} if row["parent_id"] else set()
        for child, parent in through.objects.filter(from_classification_id__in=current, to_classification__tenant=tenant).values_list("from_classification_id", "to_classification_id"):
            parents[child].add(parent)
        pending = set().union(*(parents[key] for key in current)) - seen.keys()
    # Only emit edges to nodes actually found in this tenant, as the complete
    # graph implementation does for shared parents.
    return [{"id": key, "name": seen[key]["name"], "code": seen[key]["code"],
             "parents": sorted(parents[key] & seen.keys())} for key in sorted(seen)]


class ClassificationGraph:
    def __init__(self, tenant):
        self.nodes = {row["id"]: row for row in Classification.objects.filter(tenant=tenant).values("id", "name", "code", "parent_id", "data_class_id")}
        self.parents = {pk: {row["parent_id"]} if row["parent_id"] else set() for pk, row in self.nodes.items()}
        links = Classification.additional_parents.through.objects.filter(from_classification_id__in=self.nodes).values_list("from_classification_id", "to_classification_id")
        for child, parent in links:
            if parent in self.nodes:
                self.parents[child].add(parent)

    def ancestors(self, ids):
        found = set(ids) & self.nodes.keys()
        pending = list(found)
        while pending:
            for parent in self.parents[pending.pop()]:
                if parent not in found:
                    found.add(parent)
                    pending.append(parent)
        return found

    def descendants(self, ids):
        children = defaultdict(set)
        for child, parents in self.parents.items():
            for parent in parents:
                children[parent].add(child)
        found = set(ids) & self.nodes.keys()
        pending = list(found)
        while pending:
            for child in children[pending.pop()]:
                if child not in found:
                    found.add(child)
                    pending.append(child)
        return found

    def defaults(self):
        """Resolve each default once, rejecting cycles and conflicting inheritance."""
        children = defaultdict(set)
        pending = {}
        for child, parents in self.parents.items():
            pending[child] = len(parents)
            for parent in parents:
                children[parent].add(child)
        ready = deque(pk for pk, count in pending.items() if not count)
        resolved = {}
        while ready:
            pk = ready.popleft()
            own = self.nodes[pk]["data_class_id"]
            inherited = {resolved[parent] for parent in self.parents[pk]} - {None}
            if not own and len(inherited) > 1:
                raise ValidationError({"data_class": f'Choose an explicit default metadata class for "{self.nodes[pk]["name"]}"; its parents use different defaults.'})
            resolved[pk] = own or next(iter(inherited), None)
            for child in children[pk]:
                pending[child] -= 1
                if not pending[child]:
                    ready.append(child)
        if len(resolved) != len(self.nodes):
            raise ValidationError({"parents": "A classification cannot be its own parent or be placed below one of its descendants."})
        return resolved

    def locations(self, pk):
        """Compact ancestor nodes and edges, without enumerating exponential paths."""
        ids = self.ancestors([pk])
        return [{"id": key, "name": self.nodes[key]["name"], "code": self.nodes[key]["code"],
                 "parents": sorted(self.parents[key])} for key in sorted(ids)]
