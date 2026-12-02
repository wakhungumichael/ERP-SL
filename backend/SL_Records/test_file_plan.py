from django.test import TestCase
from SL_Records import tests as fixtures
from SL_Records.models import Classification


class FilePlanTests(TestCase):
    setUp = fixtures.RecordsTests.setUp
    document = fixtures.RecordsTests.document

    def test_dropdown_browses_all_levels_with_paging_search_and_selected_label(self):
        root = Classification.objects.create(tenant=self.tenant, code="ROOT", name="Root", level="organization")
        children = Classification.objects.bulk_create([
            Classification(tenant=self.tenant, code=f"C{i:03}", name=f"Child {i:03}", level="department", parent=root)
            for i in range(45)
        ])
        url = "/api/records/file-plan/"
        first = self.client.get(url, {"scope": "all", "page_size": 20, "selected_choice": root.pk})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.data["count"], 46)
        self.assertEqual(len(first.data["results"]), 20)
        self.assertEqual(first.data["selected"]["id"], root.pk)
        second = self.client.get(url, {"scope": "all", "page_size": 20, "page": 2})
        self.assertFalse({r["id"] for r in first.data["results"]} & {r["id"] for r in second.data["results"]})
        found = self.client.get(url, {"scope": "all", "q": "C044", "selected_choice": root.pk})
        self.assertEqual([r["id"] for r in found.data["results"]], [children[-1].pk])
        self.assertEqual(found.data["selected"]["id"], root.pk)
        self.assertEqual(self.client.get(url).data["count"], 1)
        self.assertEqual(self.client.get(url, {"selected_choice": "invalid"}).status_code, 400)

    def test_large_root_is_paged_and_children_are_loaded_independently(self):
        nodes = Classification.objects.bulk_create([Classification(tenant=self.tenant, code=f"F{i:05}", name=f"Folder {i:05}", level="department") for i in range(10000)])
        child = Classification.objects.create(tenant=self.tenant, code="CHILD", name="Child", level="activity", parent=nodes[0])
        response = self.client.get('/api/records/file-plan/', {'page_size': 500})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['count'], 10000)
        self.assertEqual(len(response.data['results']), 100)
        self.assertTrue(response.data['results'][0]['has_children'])
        nested = self.client.get('/api/records/file-plan/', {'parent': nodes[0].pk})
        self.assertEqual([row['id'] for row in nested.data['results']], [child.pk])
        found = self.client.get('/api/records/file-plan/', {'q': 'Folder 09999'})
        self.assertEqual(found.data['count'], 1)

    def test_reader_search_hides_restricted_siblings_and_foreign_locations(self):
        root = Classification.objects.create(tenant=self.tenant, code='ROOT', name='Root', level='organization')
        allowed = Classification.objects.create(tenant=self.tenant, code='OPEN', name='Visible', level='department', parent=root)
        secret = Classification.objects.create(tenant=self.tenant, code='SECRET', name='Secret', level='department', parent=root)
        foreign = Classification.objects.create(tenant=self.foreign, code='FOREIGN', name='Foreign', level='department')
        self.document(classification=allowed)
        self.document(classification=secret, confidentiality='restricted')
        self.client.force_authenticate(self.reader)
        response = self.client.get('/api/records/file-plan/', {'parent': root.pk})
        self.assertEqual([row['id'] for row in response.data['results']], [allowed.pk])
        self.assertEqual(self.client.get('/api/records/file-plan/', {'q': 'Secret'}).data['count'], 0)
        self.assertEqual(self.client.get('/api/records/file-plan/', {'selected': foreign.pk}).data['count'], 0)
        self.assertEqual(self.client.get('/api/records/file-plan/', {'selected': foreign.pk}).data['path'], [])
        self.assertEqual(self.client.get('/api/records/file-plan/', {'selected': secret.pk}).data['path'], [])
        path = self.client.get('/api/records/file-plan/', {'selected': allowed.pk}).data['path']
        self.assertEqual([node['name'] for node in path], ['Root', 'Visible'])
        self.assertEqual(self.client.get('/api/records/file-plan/').data['results'][0]['id'], root.pk)
        all_levels = self.client.get('/api/records/file-plan/', {'scope': 'all', 'selected_choice': secret.pk})
        self.assertEqual({row['id'] for row in all_levels.data['results']}, {root.pk, allowed.pk})
        self.assertIsNone(all_levels.data['selected'])
        foreign_choice = self.client.get('/api/records/file-plan/', {'scope': 'all', 'selected_choice': foreign.pk})
        self.assertIsNone(foreign_choice.data['selected'])

    def test_configuration_pagination_sorting_and_compact_lookup(self):
        Classification.objects.bulk_create([Classification(tenant=self.tenant, code=f"C{i:03}", name=f"Class {i:03}", level="department") for i in range(130)])
        result = self.client.get('/api/records/configuration/classifications/', {'page':2,'page_size':25,'ordering':'-name'})
        self.assertEqual(result.data['count'],130)
        self.assertEqual(len(result.data['results']),25)
        self.assertEqual(result.data['results'][0]['name'],'Class 104')
        self.assertEqual(self.client.get('/api/records/configuration/classifications/', {'page':1,'ordering':'tenant__name'}).status_code,400)
        self.assertEqual(self.client.get('/api/records/configuration/classifications/', {'page':1,'ordering':'--name'}).status_code,400)
        self.assertEqual(self.client.get('/api/records/configuration/', {'exclude':'classifications'}).data['classifications'], [])

    def test_document_sorting_keeps_access_filters(self):
        self.document(title='Alpha')
        self.document(title='Zulu')
        hidden = self.document(title='Secret',confidentiality='restricted')
        self.client.force_authenticate(self.reader)
        response = self.client.get('/api/records/documents/', {'ordering':'-title'})
        self.assertEqual([r['title'] for r in response.data['results']],['Zulu','Alpha'])
        self.assertNotIn(hidden.pk,[r['id'] for r in response.data['results']])
        self.assertEqual(self.client.get('/api/records/file-plan/', {'parent':'invalid'}).status_code,400)

    def test_repository_modified_sort_and_current_filename_follow_visibility(self):
        from django.utils import timezone
        from datetime import timedelta
        from SL_Records.models import Document, DocumentVersion
        alpha = self.document(title="Alpha", current_version=2)
        beta = self.document(title="Beta")
        hidden = self.document(title="Hidden", confidentiality="restricted")
        DocumentVersion.objects.create(document=alpha, number=1, original_name="old.txt", file="unused-old", size_bytes=0, sha256="a"*64, uploaded_by=self.owner)
        DocumentVersion.objects.create(document=alpha, number=2, original_name="current.pdf", file="unused-new", size_bytes=0, sha256="b"*64, uploaded_by=self.owner)
        Document.objects.filter(pk=beta.pk).update(updated_at=timezone.now() - timedelta(days=2))
        self.client.force_authenticate(self.reader)
        response = self.client.get('/api/records/documents/', {'ordering': '-updated_at'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row['id'] for row in response.data['results']], [alpha.pk, beta.pk])
        self.assertEqual(response.data['results'][0]['current_file_name'], 'current.pdf')
        self.assertNotIn(hidden.pk, [row['id'] for row in response.data['results']])
        self.assertEqual(self.client.get('/api/records/documents/', {'ordering': '--updated_at'}).status_code, 400)
