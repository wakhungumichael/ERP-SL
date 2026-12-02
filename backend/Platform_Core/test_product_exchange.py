import io
import json
from unittest import TestCase
from unittest.mock import Mock

from Platform_Core.product_exchange import ProductExchangeError, RecordsExchangeClient


class ProductExchangeClientTests(TestCase):
    instance = "11111111-1111-4111-8111-111111111111"
    document = "22222222-2222-4222-8222-222222222222"

    def response(self, data, status=200):
        response = Mock(status_code=status)
        response.iter_content.return_value = [json.dumps(data).encode()]
        return response

    def test_rejects_unsafe_operator_origins(self):
        for value in ["http://example.test", "https://user:key@example.test", "https://example.test/path", "https://example.test?key=value"]:
            with self.assertRaises(ValueError): RecordsExchangeClient(value, "key", self.instance)

    def test_capture_negotiates_identity_retains_operation_and_never_redirects(self):
        session = Mock()
        session.request.side_effect = [self.response({"contract": "sl.records.exchange", "api_version": "1", "instance_id": self.instance}),
            self.response({"api_version": "1", "instance_id": self.instance, "document_uid": self.document}, 201)]
        client = RecordsExchangeClient("https://records.example.test", "private-test-key", self.instance, session=session)
        result = client.capture(file=io.BytesIO(b"file"), filename="evidence.txt", metadata={"title": "Evidence"}, operation_id="stable-operation")
        self.assertEqual(result["document_uid"], self.document)
        request = session.request.call_args
        self.assertEqual(request.kwargs["headers"]["Idempotency-Key"], "stable-operation")
        self.assertFalse(request.kwargs["allow_redirects"])
        self.assertEqual(request.kwargs["headers"]["Authorization"], "EDRMS private-test-key")

    def test_rejects_wrong_deployment_before_writing(self):
        session = Mock()
        session.request.return_value = self.response({"contract": "sl.records.exchange", "api_version": "1", "instance_id": self.document})
        client = RecordsExchangeClient("https://records.example.test", "private-test-key", self.instance, session=session)
        with self.assertRaises(ProductExchangeError):
            client.capture(file=io.BytesIO(b"file"), filename="a.txt", metadata={}, operation_id="one")
        self.assertEqual(session.request.call_count, 1)

    def test_redirect_and_server_failure_never_expose_remote_body(self):
        for status in [302, 401, 403, 409, 503]:
            session = Mock(); response = self.response({"secret": "never disclose"}, status)
            session.request.return_value = response
            client = RecordsExchangeClient("https://records.example.test", "private-test-key", self.instance, session=session)
            with self.assertRaises(ProductExchangeError) as result: client.capabilities()
            self.assertNotIn("never disclose", str(result.exception))
            response.close.assert_called_once()
