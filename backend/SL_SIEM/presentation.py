"""Product-owned presentation text; raw evidence and source identifiers stay intact."""
import copy
import re


def security_label(value):
    return re.sub(r'\bwazuh\b', 'Security engine', str(value), flags=re.I)


def source_label(source):
    return 'Simulation' if source == 'simulation' else 'Security data'


def report_labels(payload):
    """Render older archives with current labels without altering their facts/hash."""
    result = copy.deepcopy(payload)
    for field in ('title', 'template_title', 'audience'):
        if field in result:
            result[field] = security_label(result[field])
    for field in ('summary', 'limitations'):
        result[field] = [security_label(value) for value in result.get(field, [])]
    return result
