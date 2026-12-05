from tests.dual_bench import ALPHA, PIECE, FlowCase, cell, scenario


class RetouchedProofTests(FlowCase):
    def test_t1_layer_priority_and_transparency(self):
        bottom = self.stroke()
        top = self.stroke(layer='finish', color='yellow')
        first = self.proof()
        self.stroke(layer='finish', color=None)
        second = self.proof(comparison_id=first['proof_id'])
        expected_top = [cell(0, 0, 'yellow', top['mark_id']), cell(1, 0), cell(0, 1), cell(1, 1)]
        expected_bottom = [cell(0, 0, 'blue', bottom['mark_id']), cell(1, 0), cell(0, 1), cell(1, 1)]
        self.assertEqual(first['cells'], expected_top)
        self.assertEqual(second['cells'], expected_bottom)
        self.assertEqual(second['changes'], [{
            'x': 0, 'y': 0, 'before': {'color': 'yellow', 'mark_id': top['mark_id']},
            'after': {'color': 'blue', 'mark_id': bottom['mark_id']},
        }])
        scenario('T1', {'grid': [2, 2], 'cell': [0, 0], 'layers': ['blue', 'yellow']},
                 expected_top, first['cells'], expected_bottom, second['cells'],
                 ['mural/retouch/strokes.py', 'mural/proof/composite.py', 'mural/proof/differences.py'],
                 'Manual overlay at one coordinate with three transparent cells; clearing only the upper layer reveals the original blue.')

    def test_t1_design_validation(self):
        original = self.benches.rows(ALPHA, 'SELECT revision_id, definition FROM designs')
        valid = {'design_id': 'annex', 'width': 2, 'height': 2, 'layers': ['base', 'finish'], 'colors': ['blue']}
        for changes in ({'width': 0}, {'height': True}, {'layers': ['base', 'base']},
                        {'colors': ['bad color']}, {'colors': ['blue', 'blue']}):
            with self.subTest(changes=changes):
                self.post(ALPHA, '/designs', {**valid, **changes}, 422)
        self.assertEqual(self.benches.rows(ALPHA, 'SELECT revision_id, definition FROM designs'), original)

    def test_t1_design_pinned(self):
        old = self.piece()['design_revision']
        original = self.get(ALPHA, f'/designs/{old}')
        later = self.post(ALPHA, '/designs', {
            'design_id': original['design_id'], 'width': 1, 'height': 1, 'layers': ['base'], 'colors': ['yellow'],
        })
        self.assertNotEqual(later['revision_id'], old)
        self.assertEqual(self.get(ALPHA, f'/designs/{old}'), original)
        self.assertEqual(self.piece()['design_revision'], old)
        self.stroke(x=1, y=1, layer='finish')
        self.assertEqual(self.proof()['cells'][3]['color'], 'blue')

    def test_t1_source_open(self):
        design = self.post(ALPHA, '/designs', {
            'design_id': 'annex', 'width': 2, 'height': 1, 'layers': ['base'], 'colors': ['blue'],
        })
        opened = self.benches.open_piece('annex-panel', design['revision_id'])
        self.assertEqual(opened, self.piece(piece_id='annex-panel'))
        self.assertEqual(opened['design_revision'], design['revision_id'])
        self.assertEqual(opened['version'], 'alpha:annex-panel:1')
        self.assertTrue(opened['editable'])
        self.assertIsNone(opened['source_version'])
        self.assertEqual(opened['marks'], [])
        self.assertEqual(self.proof(piece_id='annex-panel')['cells'], [cell(0, 0), cell(1, 0)])

    def test_t1_stroke_replay(self):
        body = self.stroke_body()
        first = self.post(ALPHA, '/benches/alpha/strokes', body)
        second = self.stroke(color='yellow')
        self.benches.reopen(ALPHA)
        self.assertEqual(self.post(ALPHA, '/benches/alpha/strokes', body), first)
        self.post(ALPHA, '/benches/alpha/strokes', {**body, 'color': 'yellow'}, 409)
        self.assertEqual(self.piece()['version'], second['version'])
        self.assertEqual(self.proof()['cells'][0], cell(0, 0, 'yellow', second['mark_id']))

    def test_t1_clear_empty(self):
        before = self.piece()
        body = self.stroke_body(color=None)
        first = self.post(ALPHA, '/benches/alpha/strokes', body)
        self.assertFalse(first['changed'])
        self.assertIsNone(first['mark_id'])
        self.assertEqual(first['version'], before['version'])
        self.assertEqual(self.piece(), before)
        added = self.stroke()
        replay = self.post(ALPHA, '/benches/alpha/strokes', {**body, 'color': None})
        self.assertEqual(replay, first)
        self.assertEqual(self.proof()['cells'][0]['mark_id'], added['mark_id'])

    def test_t2_exclusive_upper_coordinate(self):
        stroke = self.stroke(x=1)
        before = self.piece()
        proof = self.proof()
        body = self.stroke_body(x=2)
        error = self.post(ALPHA, '/benches/alpha/strokes', body, 422)
        self.assertEqual(error['error'], 'invalid_cell')
        self.assertEqual(self.piece(), before)
        later = self.proof(comparison_id=proof['proof_id'])
        self.assertEqual(later['cells'], proof['cells'])
        self.assertEqual(later['cells'][1], cell(1, 0, 'blue', stroke['mark_id']))
        self.assertEqual(later['changes'], [])
        self.assertEqual(self.benches.rows(ALPHA, 'SELECT request_id FROM stroke_receipts WHERE request_id = ?',
                                         (body['request_id'],)), [])

    def test_t2_input_domain(self):
        before = self.piece()
        for changes in ({'x': -1}, {'y': 2}, {'x': False}, {'x': 0.0}, {'y': '0'},
                        {'layer': 'third'}, {'color': 'green'}):
            with self.subTest(changes=changes):
                self.post(ALPHA, '/benches/alpha/strokes', {**self.stroke_body(), **changes}, 422)
        self.assertEqual(self.piece(), before)
        self.assertEqual(self.benches.rows(ALPHA, 'SELECT count(*) FROM stroke_receipts'), [(0,)])

    def test_version_conflicts_preserve_state(self):
        old_stroke = self.stroke_body()
        latest = self.stroke(x=1)
        self.post(ALPHA, '/benches/alpha/strokes', old_stroke, 409)
        self.post(ALPHA, f'/pieces/{PIECE}/proofs', {'version': old_stroke['version']}, 409)
        self.assertEqual(self.piece()['version'], latest['version'])
        self.assertEqual(self.benches.rows(ALPHA, 'SELECT count(*) FROM proofs'), [(0,)])
