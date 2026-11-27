#!/usr/bin/env python3
"""Standalone fixture-backed Pefindo Gateway simulator (Python standard library)."""
import argparse
import copy
from contextlib import contextmanager
import hmac
import json
import os
from pathlib import Path
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parent


class Gateway:
    def __init__(self, database, fixtures=ROOT / 'fixtures'):
        self.database = str(database)
        self.scenarios = {(row['type'], row['id_no']): row for row in json.loads((ROOT / 'test-identities.json').read_text())}
        self.templates = {
            'PERSONAL': json.loads((fixtures / ('individuresponse.json' if (fixtures / 'individuresponse.json').exists() else 'synthetic-individual.json')).read_text()),
            'CORPORATE': json.loads((fixtures / ('companyresponse.json' if (fixtures / 'companyresponse.json').exists() else 'synthetic-company.json')).read_text()),
        }
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS inquiries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
                    identity_json TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS reports (
                    event_id TEXT PRIMARY KEY, inquiry_id INTEGER NOT NULL,
                    FOREIGN KEY(inquiry_id) REFERENCES inquiries(id));
            ''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.database)
        db.execute('PRAGMA foreign_keys=ON')
        try:
            with db:
                yield db
        finally:
            db.close()

    def search(self, body):
        kind = body.get('type')
        expected = {'PERSONAL': 'KTP', 'CORPORATE': 'NPWP'}
        if kind not in expected or body.get('id_type') != expected[kind]:
            raise ValueError('type/id_type harus PERSONAL/KTP atau CORPORATE/NPWP.')
        for field in ('id_no', 'name'):
            if not isinstance(body.get(field), str) or not body[field].strip():
                raise ValueError(field + ' wajib diisi.')
        # Search echoes the requested identity so Creatio can select its fixture.
        # The report itself remains the supplied sample; this does not search a bureau.
        scoring = self.templates[kind]['scoring']
        identity = {
            'id_pefindo': str(scoring[-1]['id_pefindo']),
            'id_type': body['id_type'], 'id_no': body['id_no'],
            'nama_debitur': body['name'], 'similarity_score': 100,
        }
        scenario = self.scenarios.get((kind, body['id_no']))
        stored_identity = dict(identity)
        if scenario:
            identity['id_pefindo'] = scenario['id_pefindo']
            stored_identity = dict(identity, _scenario=scenario)
        with self.connect() as db:
            inquiry = db.execute('INSERT INTO inquiries(kind,identity_json) VALUES (?,?)',
                                 (kind, json.dumps(stored_identity))).lastrowid
        return 200, {
            'code': '01', 'status': 'success', 'message': 'Fixture search matched.',
            'inquiry_id': str(inquiry), 'data': [identity],
            '_gate': {'allow': True, 'similarity': 100, 'threshold': 90,
                      'status': 'PASS', 'rule': 'FIXTURE', 'reason': 'Simulation', 'billed': 0},
        }

    def generate(self, body):
        try:
            inquiry_id = int(body['inquiry_id'])
        except (KeyError, TypeError, ValueError):
            raise ValueError('inquiry_id wajib berupa angka dari Search.')
        event = body.get('event_id') or str(uuid4())
        try:
            event = str(UUID(str(event)))
        except ValueError:
            raise ValueError('event_id harus UUID.')
        ids = body.get('ids')
        if not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], dict):
            raise ValueError('ids harus berisi satu identitas hasil Search.')
        with self.connect() as db:
            row = db.execute('SELECT identity_json FROM inquiries WHERE id=?', (inquiry_id,)).fetchone()
            if row is None:
                raise ValueError('inquiry_id tidak ditemukan. Lakukan Search dahulu.')
            identity = json.loads(row[0])
            if any(str(ids[0].get(k, '')) != str(identity[k]) for k in ('id_type', 'id_no', 'id_pefindo')):
                raise ValueError('Identitas tidak sesuai inquiry_id.')
            db.execute('INSERT OR IGNORE INTO reports(event_id,inquiry_id) VALUES (?,?)', (event, inquiry_id))
            existing = db.execute('SELECT inquiry_id FROM reports WHERE event_id=?', (event,)).fetchone()[0]
            if existing != inquiry_id:
                return 409, {'code': 'CONFLICT', 'message': 'event_id sudah dipakai inquiry lain.'}
        # Preserve the original multi-step Gateway contract, ready for Get Report.
        return 200, {'code': '01', 'status': 'success', 'message': 'Fixture report ready.',
                     'inquiry_id': str(inquiry_id), 'event_id': event}

    def report(self, event):
        try:
            event = str(UUID(event))
        except ValueError:
            raise ValueError('event_id harus UUID.')
        with self.connect() as db:
            row = db.execute('SELECT i.kind, i.identity_json FROM reports r JOIN inquiries i ON i.id=r.inquiry_id '
                             'WHERE r.event_id=?', (event,)).fetchone()
        if row is None:
            return 200, {'code': '31', 'status': 'not_found', 'message': 'Report tidak ditemukan.', 'event_id': event}
        response = copy.deepcopy(self.templates[row[0]])
        scenario = json.loads(row[1]).get('_scenario')
        if scenario:
            response = self.scenario_report(response, scenario)
        response['event_id'] = event
        return 200, response

    @staticmethod
    def scenario_report(template, scenario):
        # Retain report field structure, but replace original sample personal data.
        def blank(value):
            if isinstance(value, dict):
                return {key: blank(item) for key, item in value.items()}
            if isinstance(value, list):
                return []
            return None
        report = blank(template['report'])
        report['debitur'] = dict(report.get('debitur') or {},
                                 nama_debitur=scenario['name'], id_no=scenario['id_no'],
                                 id_pefindo=scenario['id_pefindo'])
        histories, scoring = [], []
        for period in ['2026-09-30', '2026-10-31', '2026-11-27']:
            histories.append({'tahun_bulan_data': period[:7],
                              'kolektabilitas_terburuk': str(scenario['collectibility']),
                              'jml_hari_tunggakan_terburuk': scenario['days_past_due']})
            scoring.append({'id_pefindo': scenario['id_pefindo'], 'period': period,
                            'risk_grade': scenario['risk_grade'], 'score': scenario['score'],
                            'pod': scenario['pod'], 'risk_desc': scenario['scenario'],
                            'risk_grade_desc': scenario['scenario'], 'reason_code': ['DUMMY'],
                            'reason_desc': ['Data sintetis untuk pengujian: ' + scenario['scenario']]})
        report['summary_riwayat_debitur'] = histories
        report['fasilitas'] = [{'id_pelapor': '99001', 'id_jenis_kredit': 'F01-P01',
                                'plafon': scenario['plafond'], 'baki_debet': scenario['plafond'] // 2,
                                'id_kolektabilitas': str(scenario['collectibility']),
                                'tanggal_mulai': '2026-01-01', 'tanggal_jatuh_tempo': '2027-12-31'}]
        return {'code': '01', 'status': 'success', 'message': 'Synthetic test report.',
                'event_id': None, 'report': report, 'scoring': scoring}


class Handler(BaseHTTPRequestHandler):
    server_version = 'PefindoFixture/1.0'

    def log_message(self, *_args):
        pass  # Do not log identity payloads or report data.

    def reply(self, status, body):
        raw = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Pefindo-Simulator', 'true')
        correlation = self.headers.get('X-CorrelationID', '')
        if correlation and len(correlation) <= 100 and all(c.isascii() and (c.isalnum() or c in '_-') for c in correlation):
            self.send_header('X-CorrelationID', correlation)
        self.end_headers()
        self.wfile.write(raw)

    def dispatch(self):
        path = self.path.split('?', 1)[0].rstrip('/')
        if path == '/health' and self.command == 'GET':
            return self.reply(200, {'status': 'ok', 'simulator': True})
        configured = self.server.api_key
        if configured and not hmac.compare_digest(self.headers.get('X-API-Key', '').encode(), configured.encode()):
            return self.reply(401, {'code': 'UNAUTHORIZED', 'message': 'X-API-Key tidak sesuai.'})
        try:
            if path == '/api/v1/ping' and self.command == 'GET':
                status, response = 200, {'code': '01', 'status': 'success', 'message': 'Pefindo simulator ready.'}
            elif path.startswith('/api/v1/report/') and self.command == 'GET':
                status, response = self.server.gateway.report(path.removeprefix('/api/v1/report/'))
            elif path in ('/api/v1/search', '/api/v1/generate-report') and self.command == 'POST':
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 65536:
                    raise ValueError('Body JSON harus berisi data, maksimal 64 KB.')
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError('Body harus berupa JSON object.')
                action = self.server.gateway.search if path.endswith('/search') else self.server.gateway.generate
                status, response = action(body)
            else:
                status, response = 404, {'code': 'NOT_FOUND', 'message': 'Endpoint tidak ditemukan.'}
        except (ValueError, UnicodeError) as error:
            status, response = 400, {'code': 'INVALID_REQUEST', 'message': str(error)}
        except Exception:
            status, response = 500, {'code': 'INTERNAL_ERROR', 'message': 'Simulator gagal memproses request.'}
        self.reply(status, response)

    do_GET = dispatch
    do_POST = dispatch


def create_server(host, port, database, api_key=''):
    server = ThreadingHTTPServer((host, port), Handler)
    server.gateway = Gateway(database)
    server.api_key = api_key
    return server


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', default=os.getenv('HOST', '127.0.0.1'))
    parser.add_argument('--port', type=int, default=int(os.getenv('PORT', '8091')))
    parser.add_argument('--database', default=os.getenv('DATABASE', str(ROOT / 'state.sqlite3')))
    args = parser.parse_args()
    server = create_server(args.host, args.port, args.database, os.getenv('PEFINDO_MOCK_API_KEY', ''))
    print(f'Pefindo simulator listening on {args.host}:{server.server_port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
