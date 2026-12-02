from datetime import timedelta
from django.utils import timezone
from SL_Records import tests as fixtures
from SL_Records.models import RegistryEntry
from Platform_Core.models import WorkflowInboxItem
from django.test import TestCase


class WorkspaceTests(TestCase):
    setUp = fixtures.RecordsTests.setUp
    document = fixtures.RecordsTests.document

    def get(self, **params):
        response = self.client.get('/api/records/workspace/', params)
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def test_personal_counts_and_recent_reapply_document_access(self):
        mine = self.document(title='My draft', owner=self.reader)
        assigned = self.document(title='Assigned', record_status='registered')
        RegistryEntry.objects.create(document=assigned, direction='incoming', assigned_to=self.reader, due_date=timezone.localdate()-timedelta(days=1))
        hidden = self.document(title='Hidden', confidentiality='restricted')
        foreign = self.document(tenant=self.foreign, owner=self.foreign_user)
        self.document(record_status='disposed', owner=self.reader)
        self.client.force_authenticate(self.reader)
        data = self.get(recent=f'{hidden.pk},{mine.pk},{foreign.pk},{assigned.pk}')
        self.assertEqual(data['counts'], {'drafts':1,'assigned':1,'approvals':0,'overdue':1})
        self.assertEqual([r['id'] for r in data['recent']], [mine.pk, assigned.pk])
        self.assertEqual(data['attention'][0]['id'], assigned.pk)
        self.assertTrue(data['attention'][0]['overdue'])
        self.assertNotIn('Hidden', str(data))

    def test_approval_is_personal_and_excludes_previous_votes_and_wrong_role(self):
        document = self.document(record_status='registered')
        item = WorkflowInboxItem.objects.create(tenant=self.tenant, module_slug='records', entity_type='document', entity_id=document.pk,
            title='Review', assigned_user=self.reader, metadata={'records_approvers':[self.reader.pk],'records_votes':[]})
        self.client.force_authenticate(self.reader)
        data = self.get()
        self.assertEqual(data['counts']['approvals'], 1)
        self.assertEqual(data['attention'][0]['href'], f'/workflows/approvals?item={item.pk}')
        item.metadata['records_votes'] = [{'user_id':self.reader.pk}]
        item.save()
        self.assertEqual(self.get()['counts']['approvals'], 0)
        item.metadata = {'records_approvers':[self.approver.pk]}
        item.save()
        self.assertEqual(self.get()['counts']['approvals'], 0)

    def test_queue_deduplicates_and_pages_and_bounds_recent_input(self):
        for i in range(9):
            document = self.document()
            RegistryEntry.objects.create(document=document, direction='incoming', assigned_to=self.owner, due_date=None if i == 0 else timezone.localdate()-timedelta(days=1))
        first = self.get()
        second = self.get(page=2)
        self.assertEqual(first['attention_count'],9)
        self.assertEqual(len(first['attention']),4)
        self.assertEqual(len(self.get(page_size=100)['attention']),9)
        self.assertTrue(all(item['overdue'] for item in first['attention']))
        self.assertFalse({i['id'] for i in first['attention']} & {i['id'] for i in second['attention']})
        for values in [{'recent':'bad'}, {'recent':'9'*600}, {'page':'bad'}]:
            self.assertEqual(self.client.get('/api/records/workspace/',values).status_code,400)

    def test_active_review_draft_is_not_presented_as_an_editing_task(self):
        document = self.document(workflow_status='in_progress')
        data = self.get()
        self.assertEqual(data['counts']['drafts'],1)
        self.assertEqual(data['attention'],[])
