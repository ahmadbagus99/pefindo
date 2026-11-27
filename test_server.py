import copy
from datetime import date
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4
from server import Gateway, ROOT, create_server


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.database = Path(self.temp.name) / 'state.json'
        self.server = create_server('127.0.0.1', 0, self.database, 'test-key')
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = 'http://127.0.0.1:' + str(self.server.server_port)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def call(self, path, payload=None, key='test-key'):
        req = Request(self.base + path, data=None if payload is None else json.dumps(payload).encode(),
                      headers={'Content-Type': 'application/json', 'X-API-Key': key, 'X-CorrelationID': 'test-123'})
        try:
            response = urlopen(req, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            self.assertEqual(response.headers['X-Pefindo-Simulator'], 'true')
            return response.status, json.load(response)

    def search(self, kind='PERSONAL'):
        status, result = self.call('/api/v1/search', {'type': kind, 'id_type': 'NPWP' if kind == 'CORPORATE' else 'KTP',
                                                     'id_no': '1234567890123456', 'name': 'TEST'})
        self.assertEqual(status, 200)
        self.assertIs(result['_gate']['allow'], True) if 'allow' in result['_gate'] else self.fail('allow missing')
        return result

    def test_both_fixtures_exact_report_and_scoring(self):
        for kind, filename in [('PERSONAL', 'individuresponse.json'), ('CORPORATE', 'companyresponse.json')]:
            found = self.search(kind)
            event = str(uuid4())
            payload = {'inquiry_id': int(found['inquiry_id']), 'event_id': event,
                       'ids': [{k: found['data'][0][k] for k in ('id_type', 'id_no', 'id_pefindo')}], 'language': '01'}
            self.assertEqual(self.call('/api/v1/generate-report', payload)[0], 200)
            self.assertEqual(self.call('/api/v1/generate-report', payload)[0], 200)
            status, report = self.call('/api/v1/report/' + event)
            expected = copy.deepcopy(self.server.gateway.templates[kind])
            expected['event_id'] = event
            self.assertEqual(status, 200)
            self.assertEqual(report, expected)
            # Persistent state survives creating a fresh Gateway instance.
            self.assertEqual(Gateway(self.database).report(event)[1], expected)

    def test_all_synthetic_identities(self):
        identities = json.loads((ROOT / 'test-identities.json').read_text())
        self.assertEqual(len(identities), 30)
        gateway = Gateway(self.database)
        for item in identities:
            _, search = gateway.search(item)
            event = str(uuid4())
            gateway.generate({'inquiry_id': search['inquiry_id'], 'event_id': event,
                              'ids': [{k: search['data'][0][k] for k in ('id_type', 'id_no', 'id_pefindo')}]})
            _, report = gateway.report(event)
            for history in report['report']['summary_riwayat_debitur']:
                date.fromisoformat(history['tahun_bulan_data'])
            self.assertEqual(report['event_id'], event)
            self.assertEqual(report['scoring'][-1]['risk_grade'], item['risk_grade'])
            self.assertEqual(report['scoring'][-1]['id_pefindo'], search['data'][0]['id_pefindo'])
            self.assertEqual(report['report']['summary_riwayat_debitur'][-1]['kolektabilitas_terburuk'], str(item['collectibility']))
            self.assertEqual(report['report']['debitur']['nama_debitur'], item['name'])
            self.assertEqual(Gateway(self.database).report(event)[1], report)

    def test_auth_unknown_event_invalid_request(self):
        self.assertEqual(self.call('/api/v1/ping', key='wrong')[0], 401)
        self.assertEqual(self.call('/health', key='')[0], 200)
        self.assertEqual(self.call('/api/v1/ping')[1]['code'], '01')
        self.assertEqual(self.call('/api/v1/report/' + str(uuid4()))[1]['code'], '31')
        self.assertEqual(self.call('/api/v1/search', {'type': 'OTHER'})[0], 400)
        self.assertEqual(self.call('/api/v1/generate-report', {})[0], 400)

    def test_identity_mismatch_and_event_conflict(self):
        first, second = self.search(), self.search('CORPORATE')
        event = str(uuid4())
        def body(found):
            return {'inquiry_id': found['inquiry_id'], 'event_id': event,
                    'ids': [{k: found['data'][0][k] for k in ('id_type', 'id_no', 'id_pefindo')}]}
        invalid = body(first)
        invalid['ids'][0]['id_no'] = 'wrong'
        self.assertEqual(self.call('/api/v1/generate-report', invalid)[0], 400)
        self.assertEqual(self.call('/api/v1/generate-report', body(first))[0], 200)
        self.assertEqual(self.call('/api/v1/generate-report', body(second))[0], 409)


if __name__ == '__main__':
    unittest.main()
