"""Verified HTTPS for Wazuh APIs, including endpoints with separate TLS names."""
import ipaddress
import re
import ssl

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.ssl_ import create_urllib3_context


def validate_tls_server_name(url, value):
    if not isinstance(value, str):
        raise ValueError('The TLS certificate hostname must be a DNS name or IP address.')
    if not value:
        return ''
    try:
        ipaddress.ip_address(value)
    except ValueError:
        if len(value) > 253 or not all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', label)
            for label in value.split('.')):
            raise ValueError('Enter the DNS name or IP address from the API certificate, without a URL, port or wildcard.')
    return value


class VerifiedTLSAdapter(HTTPAdapter):
    def __init__(self, *, trust_bundle=None, server_name='', **kwargs):
        self._server_name = server_name
        self._context = create_urllib3_context(cert_reqs=ssl.CERT_REQUIRED)
        self._context.check_hostname = True
        self._context.hostname_checks_common_name = False
        # Explicitly supplied leaf certificates may be trust anchors. Keep strict
        # certificate validation, expiry, signature and hostname checks enabled.
        self._context.verify_flags |= ssl.VERIFY_X509_STRICT | ssl.VERIFY_X509_PARTIAL_CHAIN
        self._context.load_verify_locations(cafile=trust_bundle or requests.certs.where())
        super().__init__(**kwargs)

    def build_connection_pool_key_attributes(self, request, verify, cert=None):
        if verify is False:
            raise ValueError('TLS certificate verification cannot be disabled.')
        host, pool = super().build_connection_pool_key_attributes(request, verify, cert)
        pool['ssl_context'] = self._context
        if self._server_name:
            validate_tls_server_name(request.url, self._server_name)
            pool['server_hostname'] = self._server_name
            pool['assert_hostname'] = self._server_name
        return host, pool
