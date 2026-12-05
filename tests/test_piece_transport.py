from copy import deepcopy

from tests.dual_bench import ALPHA, BETA, PIECE, FlowCase, cell, scenario


class PieceTransportTests(FlowCase):
    def test_t3_dispatch_install_and_source_isolation(self):
        bottom = self.stroke()
        top = self.stroke(layer='finish', color='yellow')
        confirmed = self.proof()
        release = self.dispatch(confirmed)
        mounted = self.install(release)
        received = self.proof(BETA, comparison_id=confirmed['proof_id'])
        expected = [cell(0, 0, 'yellow', top['mark_id']), cell(1, 0), cell(0, 1), cell(1, 1)]
        self.assertEqual(confirmed['cells'], expected)
        self.assertEqual(received['cells'], expected)
        self.assertEqual(received['changes'], [])
        self.assertEqual(mounted['source_version'], confirmed['version'])
        self.assertEqual(received['version'], mounted['initial_version'])
        self.assertEqual(self.get(BETA, f'/proofs/{confirmed["proof_id"]}'), confirmed)
        self.post(ALPHA, '/benches/alpha/strokes', self.stroke_body(), 409)
        self.assertFalse(self.piece()['editable'])
        self.assertEqual({mark['mark_id'] for mark in self.piece(BETA)['marks']}, {bottom['mark_id'], top['mark_id']})
        scenario('T3', {'piece': PIECE, 'bottom': bottom['mark_id'], 'top': top['mark_id']},
                 expected, confirmed['cells'], expected, received['cells'],
                 ['mural/proof/composite.py', 'mural/dispatch/release.py', 'mural/receiving/mounts.py'],
                 'The upper yellow mark wins before and after mounting; its identity is the original stroke receipt number for the mark.')

    def test_t3_layer_carry(self):
        lower = self.stroke()
        upper = self.stroke(layer='finish', color='yellow')
        release = self.dispatch()
        self.install(release)
        self.assertEqual(self.proof(BETA)['cells'][0], cell(0, 0, 'yellow', upper['mark_id']))
        self.stroke(BETA, layer='finish', color=None)
        self.assertEqual(self.proof(BETA)['cells'][0], cell(0, 0, 'blue', lower['mark_id']))

    def test_t3_origin_scope(self):
        self.stroke()
        release = self.dispatch()
        body = self.install_body(release)
        corrupt = deepcopy(body)
        paint = corrupt['dispatch']['marks'][0]
        paint['mark_id'] = 'another-piece:' + paint['mark_id'].split(':', 1)[1]
        rejection = self.post(BETA, '/benches/beta/installations', corrupt, 409)
        self.assertEqual(rejection['error'], 'mark_piece_conflict')
        self.get(BETA, f'/pieces/{PIECE}', 404)
        self.install_lookup(release, expected=404)
        self.assertEqual(self.benches.rows(BETA, 'SELECT count(*) FROM installations'), [(0,)])
        self.assertEqual(self.install(release)['slot'], body['slot'])

    def test_t3_dispatch_replay(self):
        self.stroke()
        confirmed = self.proof()
        request = self.dispatch_body(confirmed)
        first = self.post(ALPHA, '/dispatches', request)
        self.benches.reopen(ALPHA)
        self.assertEqual(self.post(ALPHA, '/dispatches', request), first)
        self.assertEqual(self.get(ALPHA, f'/dispatches/{first["dispatch_id"]}'), first)
        self.post(ALPHA, '/dispatches', {**request, 'destination_bench': ALPHA}, 409)
        self.post(ALPHA, '/dispatches', {**request, 'request_id': self.request_id()}, 409)
        self.assertEqual(self.benches.rows(ALPHA, 'SELECT count(*) FROM dispatches'), [(1,)])

    def test_t4_same_color_repaint_makes_proof_stale(self):
        first = self.stroke()
        old = self.proof()
        second = self.stroke()
        self.assertNotEqual(first['mark_id'], second['mark_id'])
        self.assertNotEqual(first['version'], second['version'])
        error = self.post(ALPHA, '/dispatches', self.dispatch_body(old), 409)
        self.assertEqual(error['error'], 'stale_proof')
        self.assertTrue(self.piece()['editable'])
        self.assertEqual(self.benches.rows(ALPHA, 'SELECT count(*) FROM dispatches'), [(0,)])
        current = self.proof(comparison_id=old['proof_id'])
        self.assertEqual(current['cells'][0], cell(0, 0, 'blue', second['mark_id']))
        release = self.dispatch(current)
        self.assertEqual(release['dispatch']['confirmed_proof'], current)
        self.assertEqual(self.install(release)['source_version'], second['version'])

    def test_t4_hidden_change_makes_proof_stale(self):
        self.stroke()
        top = self.stroke(layer='finish', color='yellow')
        old = self.proof()
        hidden = self.stroke(color='yellow')
        self.assertNotEqual(old['version'], hidden['version'])
        self.post(ALPHA, '/dispatches', self.dispatch_body(old), 409)
        self.assertTrue(self.piece()['editable'])
        current = self.proof(comparison_id=old['proof_id'])
        self.assertEqual(current['cells'][0]['mark_id'], top['mark_id'])
        self.assertEqual(current['changes'], [])
        self.install(self.dispatch(current))
        self.stroke(BETA, layer='finish', color=None)
        self.assertEqual(self.proof(BETA)['cells'][0], cell(0, 0, 'yellow', hidden['mark_id']))

    def test_t5_wrong_bench_then_designated_install(self):
        release = self.dispatch()
        body = self.install_body(release)
        self.benches.queue('right', BETA, '/benches/beta/installations', body)
        self.benches.queue('wrong', ALPHA, '/benches/beta/installations', body)
        status, refused = self.benches.deliver('wrong')
        self.assertEqual(status, 409)
        self.assertEqual(refused['error'], 'wrong_bench')
        self.install_lookup(release, ALPHA, 404)
        self.assertEqual(self.benches.rows(ALPHA, 'SELECT slot FROM installations'), [])
        status, installed = self.benches.deliver('right')
        self.assertEqual(status, 201)
        self.assertEqual(installed, self.install_lookup(release))

    def test_t5_occupied_slot(self):
        first = self.dispatch()
        mounted = self.install(first)
        second_piece = 'second-panel'
        self.benches.open_piece(second_piece)
        self.stroke(piece_id=second_piece)
        second = self.dispatch(self.proof(piece_id=second_piece))
        before = self.piece(BETA)
        rejected = self.post(BETA, '/benches/beta/installations', self.install_body(second), 409)
        self.assertEqual(rejected['error'], 'occupied_slot')
        self.assertEqual(self.install_lookup(first), mounted)
        self.install_lookup(second, expected=404)
        self.get(BETA, f'/pieces/{second_piece}', 404)
        self.assertEqual(self.piece(BETA), before)
        self.assertEqual(self.install(second, 'wall-right')['piece_id'], second_piece)

    def test_t5_rejection_replay(self):
        release = self.dispatch()
        body = self.install_body(release)
        rejection = self.post(ALPHA, '/benches/alpha/installations', body, 409)
        self.benches.reopen(ALPHA)
        self.assertEqual(self.post(ALPHA, '/benches/alpha/installations', body, 409), rejection)
        conflict = self.post(ALPHA, '/benches/alpha/installations', {**body, 'slot': 'elsewhere'}, 409)
        self.assertEqual(conflict['error'], 'request_conflict')
        self.assertEqual(self.post(ALPHA, '/benches/alpha/installations', body, 409), rejection)
        self.assertEqual(self.benches.rows(ALPHA, 'SELECT count(*) FROM rejections'), [(1,)])
        self.assertEqual(self.benches.rows(ALPHA, 'SELECT count(*) FROM installations'), [(0,)])
        installed = self.post(BETA, '/benches/beta/installations', body)
        self.assertEqual(installed['request_id'], body['request_id'])

    def test_t6_lost_install_reply_after_repair(self):
        release = self.dispatch()
        body = self.install_body(release)
        self.benches.queue('mount', BETA, '/benches/beta/installations', body)
        self.assertIsNone(self.benches.deliver('mount', withhold=True))
        observed_first = self.install_lookup(release)
        repair = self.stroke(BETA, x=1)
        self.benches.reopen(BETA)
        status, replay = self.benches.deliver('mount')
        self.assertEqual((status, replay), self.benches.withheld['mount'])
        self.assertEqual(replay, observed_first)
        self.assertNotEqual(replay['initial_version'], repair['version'])
        self.assertEqual(self.piece(BETA)['version'], repair['version'])
        self.assertEqual(self.proof(BETA)['cells'][1], cell(1, 0, 'blue', repair['mark_id']))
        self.assertEqual(self.benches.rows(BETA, 'SELECT dispatch_id, slot FROM installations'),
                         [(release['dispatch_id'], body['slot'])])

    def test_t6_request_conflict(self):
        release = self.dispatch()
        body = self.install_body(release)
        first = self.post(BETA, '/benches/beta/installations', body)
        conflict = self.post(BETA, '/benches/beta/installations', {**body, 'slot': 'wall-right'}, 409)
        self.assertEqual(conflict['error'], 'request_conflict')
        self.assertEqual(self.post(BETA, '/benches/beta/installations', body), first)
        self.assertEqual(self.benches.rows(BETA, 'SELECT slot FROM installations'), [(_slot := body['slot'],)])
        self.assertEqual(self.install_lookup(release)['slot'], _slot)

    def test_t6_duplicate_dispatch(self):
        release = self.dispatch()
        mounted = self.install(release)
        conflict = self.post(BETA, '/benches/beta/installations', self.install_body(release, 'wall-right'), 409)
        self.assertEqual(conflict['error'], 'dispatch_already_installed')
        self.assertEqual(self.install_lookup(release), mounted)
        self.assertEqual(self.benches.rows(BETA, 'SELECT count(*) FROM installations'), [(1,)])

    def test_installation_rolls_back_on_confirmed_proof_conflict(self):
        self.stroke()
        first = self.dispatch()
        self.install(first)
        self.benches.open_piece('other-panel')
        self.stroke(piece_id='other-panel')
        second = self.dispatch(self.proof(piece_id='other-panel'))
        altered = deepcopy(second)
        altered['dispatch']['confirmed_proof']['proof_id'] = first['dispatch']['confirmed_proof']['proof_id']
        rejected = self.post(BETA, '/benches/beta/installations', self.install_body(altered, 'wall-right'), 409)
        self.assertEqual(rejected['error'], 'proof_content_conflict')
        self.get(BETA, '/pieces/other-panel', 404)
        self.install_lookup(second, expected=404)
        self.assertEqual(self.benches.rows(BETA, 'SELECT count(*) FROM installations'), [(1,)])
        self.assertEqual(self.install(second, 'wall-right')['piece_id'], 'other-panel')
