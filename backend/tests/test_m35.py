import unittest
from fastapi.testclient import TestClient
from imgtidy import server

class SecurityTests(unittest.TestCase):
    def test_auth_and_cors(self):
        client = TestClient(server.app)
        endpoint = '/api/images/folders'
        for headers in ({}, {'x-imgtidy-token': 'wrong'}):
            self.assertEqual(client.get(endpoint, headers=headers).status_code, 403)
        for origin, allowed in [('null', True), ('https://untrusted.example', False)]:
            response = client.options(endpoint, headers={'Origin': origin, 'Access-Control-Request-Method': 'GET', 'Access-Control-Request-Headers': 'x-imgtidy-token'})
            self.assertEqual(response.status_code, 200 if allowed else 400)
            self.assertEqual(response.headers.get('access-control-allow-origin'), origin if allowed else None)
        self.assertEqual(client.get(endpoint, headers={'Origin': 'null'}).status_code, 403)
