import uuid
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('SL_Records', '0016_role_restricted_documents'), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [migrations.CreateModel(
        name='CollaborativeOfficeSession',
        fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('updated_at', models.DateTimeField(auto_now=True)),
            ('key', models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
            ('version', models.PositiveIntegerField()),
            ('revision', models.PositiveIntegerField()),
            ('checkout_at', models.DateTimeField()),
            ('status', models.CharField(default='active', max_length=24)),
            ('committed_version', models.PositiveIntegerField(blank=True, null=True)),
            ('document', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='collaborative_sessions', to='SL_Records.document')),
            ('owner', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='owned_collaborative_sessions', to=settings.AUTH_USER_MODEL)),
            ('participants', models.ManyToManyField(related_name='collaborative_sessions', to=settings.AUTH_USER_MODEL)),
            ('tenant', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='Platform_Core.tenant')),
        ],
    )]
