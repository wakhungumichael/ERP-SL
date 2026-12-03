"""Admin-approved installation queue shared with a separately provisioned host agent.

Only private state/files are written here. No web request runs a shell or Docker.
The singleton database row serializes writes; atomic files survive app replacement.
"""
import hashlib
import json
import os
from pathlib import Path
import time
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import ProductUpdateState
from .product_updates import approved_download, installation_info, verify_notice

TERMINAL = {'succeeded', 'failed', 'rolled_back'}
PHASES = {'queued', 'preparing', 'waiting_for_editors', 'backing_up', 'installing', 'verifying', *TERMINAL, 'recovery_required'}
MESSAGES = {
    'queued': 'Approved. Waiting for the local installer.',
    'preparing': 'Preparing the new application while the current version stays available.',
    'waiting_for_editors': 'Close open Office editors so the installer can make a consistent backup.',
    'backing_up': 'Backing up the database, documents and installation configuration.',
    'installing': 'Installing the update. The application will be briefly unavailable.',
    'verifying': 'Checking the updated application.',
    'succeeded': 'Update installed and health checks passed.',
    'failed': 'The update did not install. The previous application is running.',
    'rolled_back': 'The update failed. The previous application and its backup were restored.',
    'recovery_required': 'Installation stopped and requires operator recovery before another update.',
}


def state_root():
    root = Path(settings.SL_LICENSE_CERTIFICATE_FILE).parent / 'update-installer'
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if root.is_symlink():
        raise ValidationError('The private installer directory is invalid.')
    return root


def read_state(name):
    path = state_root() / name
    if not path.exists():
        return {}
    if path.is_symlink() or path.stat().st_size > 100000:
        raise ValidationError('Installer state is invalid.')
    return json.loads(path.read_text(encoding='utf-8'))


def write_state(name, value):
    target = state_root() / name
    temporary = target.with_name('.' + uuid.uuid4().hex)
    try:
        with temporary.open('x', encoding='utf-8') as out:
            os.chmod(temporary, 0o600)
            json.dump(value, out)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def agent_status():
    agent = read_state('agent.json')
    job = read_state('installation.json')
    online = agent.get('protocol') == 1 and agent.get('ready') is True and 0 <= time.time() - agent.get('seen_at', 0) < 120
    return {'online': online, 'last_seen_at': agent.get('seen_at'),
            'job': {key: job[key] for key in ['id', 'status', 'version', 'requested_at', 'updated_at', 'finished_at', 'message'] if key in job} or None}


def heartbeat(agent_id):
    uuid.UUID(agent_id)
    write_state('agent.json', {'protocol': 1, 'id': agent_id, 'ready': True, 'seen_at': time.time()})


def approve_installation(release_id, actor):
    if settings.SL_PRODUCT_AUTHORITY_ENABLED or not installation_info().get('release'):
        raise ValidationError('Admin installation is available only on a versioned client installation.')
    if not agent_status()['online']:
        raise ValidationError('The local installer is offline. Ask the installation operator to connect it.')
    previous = read_state('installation.json')
    if previous and previous.get('status') not in TERMINAL:
        raise ValidationError('An installation is already active or awaiting recovery.')
    installed = installation_info()['release']['id']
    target, notice = approved_download(release_id)
    job_id = str(uuid.uuid4())
    archive = state_root() / (job_id + '.zip')
    try:
        with target, archive.open('xb') as out:
            os.chmod(archive, 0o600)
            for chunk in iter(lambda: target.read(65536), b''):
                out.write(chunk)
            out.flush(); os.fsync(out.fileno())
        with transaction.atomic():
            state, _ = ProductUpdateState.objects.select_for_update().get_or_create(pk=1)
            previous = read_state('installation.json')
            if previous and previous.get('status') not in TERMINAL:
                raise ValidationError('Another administrator already queued an installation.')
            if installation_info()['release']['id'] != installed:
                raise ValidationError('The installed release changed. Refresh before approving.')
            token = state.available.get('notice')
            if verify_notice(token)['release_id'] != notice['release_id']:
                raise ValidationError('The available release changed. Refresh and review it again.')
            now = timezone.now().isoformat()
            job = {'id': job_id, 'status': 'queued', 'version': notice['version'], 'baseline': installed,
                   'release': notice, 'notice': token, 'approved_by': actor.pk, 'requested_at': now,
                   'updated_at': now, 'message': MESSAGES['queued']}
            write_state('installation.json', job)
        return agent_status()
    except Exception:
        archive.unlink(missing_ok=True)
        raise


def claim_installation(agent_id):
    heartbeat(agent_id)
    with transaction.atomic():
        ProductUpdateState.objects.select_for_update().get_or_create(pk=1)
        job = read_state('installation.json')
        if job.get('status') != 'queued':
            return None
        try:
            notice = verify_notice(job['notice'])
            if installation_info()['release']['id'] != job['baseline'] or notice != job['release']:
                raise ValidationError('The queued installation no longer matches the running release.')
            archive = state_root() / (str(uuid.UUID(job['id'])) + '.zip')
            if archive.is_symlink() or archive.stat().st_size != notice['bytes']:
                raise ValidationError('The approved archive is unavailable.')
            with archive.open('rb') as handle:
                if hashlib.file_digest(handle, 'sha256').hexdigest() != notice['sha256']:
                    raise ValidationError('The approved archive failed verification.')
        except (ValidationError, OSError, ValueError, KeyError):
            now = timezone.now().isoformat()
            job.update(status='failed', updated_at=now, finished_at=now,
                       message='The approved package is no longer valid. Check for updates and approve again.')
            write_state('installation.json', job)
            raise ValidationError(job['message']) from None
        job.update(agent_id=agent_id, status='preparing', updated_at=timezone.now().isoformat(), message=MESSAGES['preparing'])
        write_state('installation.json', job)
        return {**job, 'archive_path': str(archive)}


def installation_progress(job_id, agent_id, phase):
    if phase not in PHASES or phase == 'queued':
        raise ValidationError('Invalid installer phase.')
    with transaction.atomic():
        ProductUpdateState.objects.select_for_update().get_or_create(pk=1)
        job = read_state('installation.json')
        if job.get('id') != str(uuid.UUID(job_id)) or job.get('agent_id') != agent_id:
            raise ValidationError('Installer job ownership changed.')
        if job.get('status') in TERMINAL or job.get('status') == 'recovery_required':
            raise ValidationError('This installation is already finished.')
        if phase == 'succeeded' and (installation_info().get('release') or {}).get('id') != job['release']['release_id']:
            raise ValidationError('The new release is not running.')
        job.update(status=phase, updated_at=timezone.now().isoformat(), message=MESSAGES[phase])
        if phase in TERMINAL:
            job['finished_at'] = job['updated_at']
        write_state('installation.json', job)
    return agent_status()
