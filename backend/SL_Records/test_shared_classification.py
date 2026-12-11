from django.test import TestCase

from SL_Records import tests as fixtures
from SL_Records.metadata import effective_class
from SL_Records.models import Classification, DataClass, Descriptor, MetadataField
from SL_Records.services import event


class SharedClassificationTests(TestCase):
    setUp = fixtures.RecordsTests.setUp
    document = fixtures.RecordsTests.document

    def parents(self, **kwargs):
        hr = Classification.objects.create(tenant=self.tenant, code="HR", name="Human resources", level="department", **kwargs)
        finance = Classification.objects.create(tenant=self.tenant, code="FIN", name="Finance", level="department", **kwargs)
        return hr, finance

    def create_shared(self, parents, **kwargs):
        return self.client.post("/api/records/configuration/classifications/", {
            "code": "MIN", "name": "Committee minutes", "level": "category",
            "parents": [parent.pk for parent in parents], **kwargs,
        }, format="json")

    def update(self, pk, **kwargs):
        return self.client.patch(f"/api/records/configuration/classifications/{pk}/", kwargs, format="json")

    def test_bounded_location_lookup_matches_full_graph_and_ignores_other_tenants(self):
        from SL_Records.classification import ClassificationGraph, classification_locations
        root = Classification.objects.create(tenant=self.tenant, code="ROOT", name="Root", level="organization")
        first = Classification.objects.create(tenant=self.tenant, code="A", name="A", level="department", parent=root)
        second = Classification.objects.create(tenant=self.tenant, code="B", name="B", level="department", parent=root)
        leaf = Classification.objects.create(tenant=self.tenant, code="LEAF", name="Leaf", level="type", parent=first)
        leaf.additional_parents.add(second)
        foreign = Classification.objects.create(tenant=self.foreign, code="X", name="Foreign", level="department")
        leaf.additional_parents.add(foreign)
        Classification.objects.bulk_create([Classification(tenant=self.tenant, code=f"unrelated-{i}", name="Unrelated", level="type") for i in range(100)])
        self.assertEqual(classification_locations(self.tenant, leaf.pk), ClassificationGraph(self.tenant).locations(leaf.pk))
        self.assertEqual(len(classification_locations(self.tenant, leaf.pk)), 4)
        self.assertEqual(classification_locations(self.foreign, leaf.pk), [])
        document = self.document(classification=leaf)
        response = self.client.get(f"/api/records/documents/{document.pk}/?summary=true")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["classification_locations"], classification_locations(self.tenant, leaf.pk))

    def test_create_one_identity_under_multiple_parents_and_edit_everywhere(self):
        hr, finance = self.parents()
        created = self.create_shared([hr, finance])
        self.assertEqual(created.status_code, 201, created.data)
        pk = created.data["id"]
        self.assertEqual(set(created.data["parents"]), {hr.pk, finance.pk})
        self.assertEqual(Classification.objects.filter(tenant=self.tenant, code="MIN").count(), 1)
        for parent in [hr, finance]:
            page = self.client.get("/api/records/file-plan/", {"parent": parent.pk})
            self.assertEqual([row["id"] for row in page.data["results"]], [pk])
        updated = self.update(pk, name="Shared minutes", code="SHARED-MIN")
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(set(updated.data["parents"]), {hr.pk, finance.pk})
        for parent in [hr, finance]:
            row = self.client.get("/api/records/file-plan/", {"parent": parent.pk}).data["results"][0]
            self.assertEqual((row["id"], row["name"], row["code"]), (pk, "Shared minutes", "SHARED-MIN"))

    def test_remove_parents_and_return_to_root_without_copying_the_category(self):
        hr, finance = self.parents()
        pk = self.create_shared([hr, finance]).data["id"]
        response = self.update(pk, parents=[finance.pk])
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["parent"], finance.pk)
        self.assertEqual(response.data["parents"], [finance.pk])
        self.assertEqual(self.client.get("/api/records/file-plan/", {"parent": hr.pk}).data["count"], 0)
        self.assertEqual(self.update(pk, parents=[]).status_code, 200)
        self.assertEqual(self.client.get("/api/records/file-plan/").data["count"], 3)
        self.assertEqual(Classification.objects.get(pk=pk).additional_parents.count(), 0)

    def test_adding_second_parent_survives_fresh_detail_and_list_reads(self):
        hr, finance = self.parents()
        pk = self.create_shared([hr]).data["id"]
        saved = self.update(pk, parents=[hr.pk, finance.pk])
        self.assertEqual(saved.status_code, 200, saved.data)
        stored = Classification.objects.get(pk=pk)
        self.assertEqual(stored.parent_id, hr.pk)
        self.assertEqual(list(stored.additional_parents.values_list("pk", flat=True)), [finance.pk])
        for _ in range(2):
            detail = self.client.get(f"/api/records/configuration/classifications/{pk}/")
            self.assertEqual(detail.status_code, 200, detail.data)
            self.assertEqual(set(detail.data["parents"]), {hr.pk, finance.pk})
            rows = self.client.get("/api/records/configuration/classifications/", {"page": 1, "page_size": 25}).data["results"]
            row = next(row for row in rows if row["id"] == pk)
            self.assertEqual(set(row["parents"]), {hr.pk, finance.pk})
            unchanged = self.update(pk, name=detail.data["name"], parents=detail.data["parents"])
            self.assertEqual(unchanged.status_code, 200, unchanged.data)

    def test_cycles_through_either_parent_are_rejected_but_diamonds_work(self):
        hr, finance = self.parents()
        shared = self.create_shared([hr, finance])
        self.assertEqual(shared.status_code, 201, shared.data)
        pk = shared.data["id"]
        for parent in [hr, finance]:
            response = self.update(parent.pk, parents=[pk])
            self.assertEqual(response.status_code, 400, response.data)
            parent.refresh_from_db()
            self.assertIsNone(parent.parent_id)
        self.assertEqual(self.update(pk, parents=[pk]).status_code, 400)
        child = Classification.objects.create(tenant=self.tenant, code="CHILD", name="Child", level="type", parent_id=pk)
        self.assertEqual(self.update(pk, parents=[hr.pk, child.pk]).status_code, 400)
        root = Classification.objects.create(tenant=self.tenant, code="ROOT", name="Organization", level="organization")
        for parent in [hr, finance]:
            self.assertEqual(self.update(parent.pk, parents=[root.pk]).status_code, 200)

    def test_foreign_duplicate_and_unauthorized_parents_are_rejected(self):
        hr, _ = self.parents()
        foreign = Classification.objects.create(tenant=self.foreign, code="X", name="Foreign", level="department")
        for ids in [[foreign.pk], [hr.pk, hr.pk], [99999999], [-1]]:
            response = self.client.post("/api/records/configuration/classifications/", {"code": "MIN", "name": "Minutes", "level": "category", "parents": ids}, format="json")
            self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(Classification.objects.filter(tenant=self.tenant, code="MIN").exists())
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.create_shared([hr]).status_code, 403)

    def test_filters_follow_both_parent_links_without_duplicate_documents(self):
        hr, finance = self.parents()
        pk = self.create_shared([hr, finance]).data["id"]
        child = Classification.objects.create(tenant=self.tenant, code="CHILD", name="Child", level="type", parent_id=pk)
        record = self.document(classification=child)
        for parent in [hr, finance]:
            response = self.client.get("/api/records/documents/", {"classification": parent.pk, "include_descendants": "true"})
            self.assertEqual([row["id"] for row in response.data["results"]], [record.pk])
        root = Classification.objects.create(tenant=self.tenant, code="ROOT", name="Root", level="organization")
        for parent in [hr, finance]:
            self.update(parent.pk, parents=[root.pk])
        response = self.client.get("/api/records/documents/", {"classification": root.pk, "include_descendants": "true"})
        self.assertEqual(response.data["count"], 1)

    def test_shared_metadata_defaults_are_explicit_when_parents_disagree(self):
        first = DataClass.objects.create(tenant=self.tenant, code="a", name="A")
        second = DataClass.objects.create(tenant=self.tenant, code="b", name="B")
        hr, finance = self.parents(data_class=first)
        shared = self.create_shared([hr, finance])
        self.assertEqual(shared.status_code, 201, shared.data)
        pk = shared.data["id"]
        self.assertEqual(shared.data["effective_data_class"], first.pk)
        rejected = self.update(finance.pk, data_class=second.pk)
        self.assertEqual(rejected.status_code, 400, rejected.data)
        finance.refresh_from_db()
        self.assertEqual(finance.data_class_id, first.pk)
        self.assertEqual(self.update(pk, data_class=first.pk).status_code, 200)
        self.assertEqual(self.update(finance.pk, data_class=second.pk).status_code, 200)
        document = self.document(classification_id=pk)
        self.assertEqual(effective_class(document), first)
        self.assertEqual(self.update(pk, data_class=None).status_code, 400)

    def test_document_capture_uses_the_same_inherited_template_from_every_parent(self):
        template = DataClass.objects.create(tenant=self.tenant, code="minutes", name="Minutes")
        descriptor = Descriptor.objects.create(tenant=self.tenant, code="meeting", name="Meeting")
        MetadataField.objects.create(tenant=self.tenant, data_class=template, descriptor=descriptor, required=True)
        hr, finance = self.parents(data_class=template)
        pk = self.create_shared([hr, finance]).data["id"]
        response = self.client.post("/api/records/documents/", {"title": "Shared minutes", "classification": pk, "metadata": {"meeting": "Board meeting"}}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        detail = self.client.get(f'/api/records/documents/{response.data["id"]}/')
        self.assertEqual(detail.status_code, 200, detail.data)
        self.assertEqual([field["code"] for field in detail.data["template"]], ["meeting"])
        self.assertEqual({row["id"] for row in detail.data["classification_locations"]}, {hr.pk, finance.pk, pk})

    def test_reader_visibility_compact_lookup_and_history_include_all_parents(self):
        hr, finance = self.parents()
        pk = self.create_shared([hr, finance]).data["id"]
        record = self.document(classification_id=pk)
        hidden = Classification.objects.create(tenant=self.tenant, code="SECRET", name="Secret", level="category", parent=finance)
        self.document(classification=hidden, confidentiality="restricted")
        saved = event(record, self.owner, "edit", "Shared classification")
        self.assertEqual({row["id"] for row in saved.snapshot["classification_locations"]}, {hr.pk, finance.pk, pk})
        self.update(pk, name="New name")
        saved.refresh_from_db()
        self.assertIn("Committee minutes", [row["name"] for row in saved.snapshot["classification_locations"]])
        compact = self.client.get("/api/records/configuration/", {"exclude": "classifications", "classification": pk})
        self.assertEqual({row["id"] for row in compact.data["classifications"]}, {hr.pk, finance.pk, pk})
        self.client.force_authenticate(self.reader)
        roots = self.client.get("/api/records/file-plan/").data["results"]
        self.assertEqual({row["id"] for row in roots}, {hr.pk, finance.pk})
        self.assertTrue(all(row["has_children"] for row in roots))
        rows = self.client.get("/api/records/file-plan/", {"parent": finance.pk}).data["results"]
        self.assertEqual([row["id"] for row in rows], [pk])
        choices = self.client.get("/api/records/choices/classification/", {"selected_many": f"{hr.pk},{finance.pk}", "exclude": pk})
        self.assertEqual({row["id"] for row in choices.data["selected_choices"]}, {hr.pk, finance.pk})
        self.assertNotIn(pk, {row["id"] for row in choices.data["results"]})
