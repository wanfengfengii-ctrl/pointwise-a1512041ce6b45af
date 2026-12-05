from tests.dual_bench import ALPHA, BETA, PIECE, FlowCase, cell, scenario


class ExhibitionProofTests(FlowCase):
    def enter_exhibition(self):
        self.stroke()
        confirmed = self.proof()
        release = self.dispatch(confirmed)
        installed = self.install(release)
        received = self.proof(BETA, comparison_id=confirmed['proof_id'])
        return confirmed, release, installed, received

    def test_t7_signed_body_and_actual_differences(self):
        confirmed, _, _, received = self.enter_exhibition()
        added = self.stroke(BETA, x=1, color='yellow')
        signed = self.proof(BETA, comparison_id=received['proof_id'])
        expected = [{
            'x': 1, 'y': 0, 'before': {'color': None, 'mark_id': None},
            'after': {'color': 'yellow', 'mark_id': added['mark_id']},
        }]
        self.assertEqual(signed['changes'], expected)
        self.stroke(BETA, x=1, y=1)
        self.benches.reopen(BETA)
        original = self.get(BETA, f'/proofs/{signed["proof_id"]}')
        self.assertEqual(self.get(BETA, f'/proofs/{confirmed["proof_id"]}'), confirmed)
        self.assertEqual(self.get(ALPHA, f'/proofs/{confirmed["proof_id"]}'), confirmed)
        self.assertEqual(self.get(BETA, f'/proofs/{received["proof_id"]}'), received)
        self.assertEqual(original, signed)
        self.assertEqual(original['cells'][3], cell(1, 1))
        latest = self.proof(BETA, comparison_id=signed['proof_id'])
        self.assertEqual([(change['x'], change['y']) for change in latest['changes']], [(1, 1)])
        scenario('T7', {'after_mount': [1, 0, 'yellow'], 'after_signing': [1, 1, 'blue']},
                 expected, signed['changes'], expected, original['changes'],
                 ['mural/proof/differences.py', 'mural/proof/signing.py', 'mural/proof/readback.py'],
                 'Only the first edited cell was touched at signing; the later edit cannot change the original difference.')

    def test_t7_provenance_change(self):
        _, _, _, received = self.enter_exhibition()
        old = received['cells'][0]['mark_id']
        new = self.stroke(BETA)['mark_id']
        signed = self.proof(BETA, comparison_id=received['proof_id'])
        self.assertNotEqual(new, old)
        self.assertEqual(received['cells'][0], cell(0, 0, 'blue', old))
        self.assertEqual(signed['cells'][0], cell(0, 0, 'blue', new))
        self.assertEqual(signed['changes'], [{
            'x': 0, 'y': 0, 'before': {'color': 'blue', 'mark_id': old},
            'after': {'color': 'blue', 'mark_id': new},
        }])

    def test_t7_hidden_change(self):
        self.stroke()
        top = self.stroke(layer='finish', color='yellow')
        self.install(self.dispatch())
        before = self.proof(BETA)
        hidden = self.stroke(BETA, color='yellow')
        after = self.proof(BETA, comparison_id=before['proof_id'])
        self.assertNotEqual(before['version'], after['version'])
        self.assertEqual(after['cells'][0], cell(0, 0, 'yellow', top['mark_id']))
        self.assertEqual(after['changes'], [])
        self.stroke(BETA, layer='finish', color=None)
        self.assertEqual(self.proof(BETA)['cells'][0]['mark_id'], hidden['mark_id'])

    def test_t7_cross_piece(self):
        old = self.proof()
        self.benches.open_piece('other-panel')
        other = self.piece(piece_id='other-panel')
        self.assertEqual(self.piece()['design_revision'], other['design_revision'])
        result = self.post(ALPHA, '/pieces/other-panel/proofs', {
            'version': other['version'], 'comparison_id': old['proof_id'],
        }, 409)
        self.assertEqual(result['error'], 'proof_piece_conflict')
        self.assertEqual(self.benches.rows(ALPHA, 'SELECT count(*) FROM proofs'), [(1,)])

    def test_t7_missing_proof(self):
        error = self.get(ALPHA, '/proofs/never-signed', 404)
        self.assertEqual(error['error'], 'proof_not_found')

    def test_t8_repeat_initialization_preserves_work_and_first_receipts(self):
        source_request = self.stroke_body()
        source_receipt = self.post(ALPHA, '/benches/alpha/strokes', source_request)
        confirmed = self.proof()
        send_request = self.dispatch_body(confirmed)
        release = self.post(ALPHA, '/dispatches', send_request)
        install_request = self.install_body(release)
        mounted = self.post(BETA, '/benches/beta/installations', install_request)
        repair_request = self.stroke_body(BETA, x=1, y=1, color='yellow')
        repair_receipt = self.post(BETA, '/benches/beta/strokes', repair_request)
        exhibition = self.proof(BETA, comparison_id=confirmed['proof_id'])
        alpha_before, beta_before = self.piece(), self.piece(BETA)
        design_counts = [(ALPHA, [(1,)]), (BETA, [(1,)])]
        for _ in range(2):
            self.assertEqual(self.benches.resample(), alpha_before)
        self.benches.reopen(ALPHA)
        self.benches.reopen(BETA)
        self.assertEqual(self.piece(), alpha_before)
        self.assertFalse(self.piece()['editable'])
        self.assertEqual(self.piece(BETA), beta_before)
        self.assertEqual(self.post(ALPHA, '/benches/alpha/strokes', source_request), source_receipt)
        self.assertEqual(self.post(ALPHA, '/dispatches', send_request), release)
        self.assertEqual(self.post(BETA, '/benches/beta/installations', install_request), mounted)
        self.assertEqual(self.post(BETA, '/benches/beta/strokes', repair_request), repair_receipt)
        self.assertEqual(self.get(ALPHA, f'/proofs/{confirmed["proof_id"]}'), confirmed)
        self.assertEqual(self.get(BETA, f'/proofs/{confirmed["proof_id"]}'), confirmed)
        self.assertEqual(self.get(BETA, f'/proofs/{exhibition["proof_id"]}'), exhibition)
        self.assertEqual(self.benches.rows(ALPHA, 'SELECT count(*) FROM dispatches'), [(1,)])
        self.assertEqual(self.benches.rows(BETA, 'SELECT count(*) FROM installations'), [(1,)])
        for bench, expected in design_counts:
            self.assertEqual(self.benches.rows(bench, 'SELECT count(*) FROM designs'), expected)
        self.post(ALPHA, '/benches/alpha/strokes', self.stroke_body(piece_id=PIECE), 409)
