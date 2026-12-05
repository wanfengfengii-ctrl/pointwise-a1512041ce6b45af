"""Cue identification-color pairing and authority handover over real loopback HTTP.

Covers the CUE.md workday contract:
- paired release with a shared color and one pair per piece;
- installation recognizes the pair and initial authority stays with alpha;
- unauthorized strokes/clears that would reveal the color return 409 with unchanged version;
- holder-cell precondition, bidirectional transfers, same-number replay and stale old pieces;
- lost reply -> 202 pending, GET has no side effect, same params continue after restart;
- signed proofs keep the actually revealed original mark.
"""
import json
import unittest

from tests.cue_workday import ReplyRelay, prepare_plates
from tests.dual_bench import ALPHA, BETA, PIECE, FlowCase, cell

STAY = 'stay-panel'
CUE = {'stay_piece_id': STAY, 'stay_cell': [0, 0], 'travel_cell': [0, 0], 'color': 'blue'}


def wire_direct(benches):
    """Point each in-process server at the other's current loopback address."""
    a_host, a_port = benches.servers[ALPHA][0].server_address
    b_host, b_port = benches.servers[BETA][0].server_address
    benches.servers[ALPHA][0].peer_url = f'http://{b_host}:{b_port}'
    benches.servers[BETA][0].peer_url = f'http://{a_host}:{a_port}'


def cue_release_body(case, confirmed, cue=None):
    return {**case.dispatch_body(confirmed), 'cue': cue if cue is not None else dict(CUE)}


class CuePairContractTests(FlowCase):
    def test_cue_release_contract_sealed_package_and_activation(self):
        cue, retained, bottom, top, confirmed = prepare_plates(self)
        body = cue_release_body(self, confirmed, cue)
        released = self.post(ALPHA, '/dispatches', body)

        self.assertEqual(set(released), {'request_id', 'dispatch_id', 'dispatch', 'cue_id', 'authority_id'})
        self.assertEqual(released['request_id'], body['request_id'])
        self.assertTrue(released['cue_id'].startswith('alpha:'))
        self.assertTrue(released['authority_id'].startswith('alpha:'))
        self.assertNotEqual(released['cue_id'], released['authority_id'])

        sealed = released['dispatch']['cue']
        self.assertEqual(sealed, {
            'cue_id': released['cue_id'], 'authority_id': released['authority_id'],
            'stay_piece_id': STAY, 'stay_cell': [0, 0], 'travel_cell': [0, 0], 'color': 'blue',
        })
        self.assertEqual(released['dispatch']['format'], 1)
        # The original release receipt can be re-read with the same cue numbers.
        read_back = self.get(ALPHA, f"/dispatches/{released['dispatch_id']}")
        self.assertEqual(read_back, released)
        self.assertEqual(read_back['cue_id'], released['cue_id'])
        self.assertEqual(read_back['authority_id'], released['authority_id'])

        # Same request number + same parameters after a restart returns the first receipt.
        self.benches.reopen(ALPHA)
        self.assertEqual(self.post(ALPHA, '/dispatches', body), released)

        installed = self.install(released)
        self.assertEqual(installed['piece_id'], PIECE)
        self.assertEqual(installed['source_version'], confirmed['version'])
        self.assertEqual(installed['initial_version'], 'beta:elm-panel:1')

        alpha_pairs = self.benches.rows(ALPHA,
            'SELECT cue_id, status, holder_bench, authority_id, stay_piece_id, travel_piece_id FROM cue_pairs')
        beta_pairs = self.benches.rows(BETA,
            'SELECT cue_id, status, holder_bench, authority_id FROM cue_pairs')
        self.assertEqual(alpha_pairs, [(released['cue_id'], 'paired', ALPHA, released['authority_id'], STAY, PIECE)])
        self.assertEqual(beta_pairs, [(released['cue_id'], 'active', ALPHA, released['authority_id'])])

        # The travel piece is closed at alpha and editable at beta; the stay piece keeps repairing at alpha.
        self.assertFalse(self.piece(ALPHA, PIECE)['editable'])
        self.assertTrue(self.piece(ALPHA, STAY)['editable'])
        beta_piece = self.piece(BETA)
        self.assertTrue(beta_piece['editable'])
        self.assertEqual({m['mark_id'] for m in beta_piece['marks']}, {bottom['mark_id'], top['mark_id']})

    def test_cue_release_validation_matrix(self):
        _, _, _, _, confirmed = prepare_plates(self)
        valid = cue_release_body(self, confirmed)

        invalid_cues = [
            ('cue is not an object', []),
            ('cue is a string', 'blue'),
            ('missing key', {'stay_piece_id': STAY, 'stay_cell': [0, 0], 'travel_cell': [0, 0]}),
            ('extra key', {**CUE, 'extra': 1}),
            ('stay cell one coordinate', {**CUE, 'stay_cell': [0]}),
            ('stay cell three coordinates', {**CUE, 'stay_cell': [0, 0, 0]}),
            ('stay cell string coordinate', {**CUE, 'stay_cell': ['0', 0]}),
            ('stay cell boolean coordinate', {**CUE, 'stay_cell': [True, 0]}),
            ('stay cell out of grid', {**CUE, 'stay_cell': [2, 0]}),
            ('travel cell out of grid', {**CUE, 'travel_cell': [0, 2]}),
            ('color absent from palette', {**CUE, 'color': 'green'}),
            ('stay equals travel', {**CUE, 'stay_piece_id': PIECE}),
        ]
        for label, bad_cue in invalid_cues:
            with self.subTest(label=label):
                status, reply = self.benches.post(
                    ALPHA, '/dispatches',
                    {**valid, 'request_id': self.request_id(), 'cue': bad_cue})
                self.assertEqual(status, 422, reply)
                self.assertEqual(self.benches.rows(ALPHA, 'SELECT count(*) FROM cue_pairs'), [(0,)])
                self.assertEqual(self.benches.rows(ALPHA, 'SELECT count(*) FROM dispatches'), [(0,)])

        # Unknown retained piece is an unknown reference -> 404.
        status, reply = self.benches.post(ALPHA, '/dispatches',
                                          {**valid, 'request_id': self.request_id(),
                                           'cue': {**CUE, 'stay_piece_id': 'ghost-panel'}})
        self.assertEqual(status, 404, reply)
        self.assertEqual(reply['error'], 'piece_not_found')

        # The travel cell currently shows yellow, so pairing on yellow at [0,0] is refused at release.
        status, reply = self.benches.post(ALPHA, '/dispatches',
                                          {**valid, 'request_id': self.request_id(),
                                           'cue': {**CUE, 'color': 'yellow'}})
        self.assertEqual(status, 409, reply)
        self.assertEqual(reply['error'], 'cue_travel_color_visible')

        # A malformed transfer request and unknown references use the documented statuses.
        wire_direct(self.benches)
        status, reply = self.benches.post(ALPHA, '/cue-transfers', {'request_id': 'x'})
        self.assertEqual(status, 422, reply)
        status, reply = self.benches.post(ALPHA, '/cue-transfers',
                                          {'request_id': 't-x', 'cue_id': 'alpha:deadbeef',
                                           'authority_id': 'alpha:' + 'a' * 32})
        self.assertEqual(status, 404, reply)
        self.assertEqual(reply['error'], 'cue_not_found')
        self.get(ALPHA, '/cue-transfers/missing-number', expected=404)
        status, reply = self.benches.get(ALPHA, '/cue-transfers/missing-number')
        self.assertEqual(reply['error'], 'cue_transfer_not_found')

    def test_one_pair_per_piece_and_plain_release_of_stay_blocked(self):
        cue, _, _, _, confirmed = prepare_plates(self)
        release_body = cue_release_body(self, confirmed, cue)
        released = self.post(ALPHA, '/dispatches', release_body)
        self.install(released)

        # Same request number with changed parameters -> 409 request_conflict.
        conflict_body = {**release_body, 'cue': {**cue, 'color': 'yellow'}}
        status, reply = self.benches.post(ALPHA, '/dispatches', conflict_body)
        self.assertEqual(status, 409)
        self.assertEqual(reply['error'], 'request_conflict')
        # The original parameters still replay to the first receipt.
        self.assertEqual(self.post(ALPHA, '/dispatches', release_body), released)

        # The paired stay piece cannot go through an ordinary release.
        stay_proof = self.proof(ALPHA, STAY)
        plain = self.dispatch_body(stay_proof)  # piece_id is stay-panel
        self.assertEqual(plain['piece_id'], STAY)
        status, reply = self.benches.post(ALPHA, '/dispatches', plain)
        self.assertEqual(status, 409)
        self.assertEqual(reply['error'], 'cue_pair_participation')

        # Reusing the same stay piece in another cue pair is refused.
        self.benches.open_piece('second-travel')
        self.stroke(piece_id='second-travel')
        second_proof = self.proof(ALPHA, 'second-travel')
        second_cue = {'stay_piece_id': STAY, 'stay_cell': [0, 0],
                      'travel_cell': [0, 0], 'color': 'blue'}
        status, reply = self.benches.post(ALPHA, '/dispatches',
                                          cue_release_body(self, second_proof, second_cue))
        self.assertEqual(status, 409)
        self.assertEqual(reply['error'], 'cue_pair_participation')
        self.assertEqual(self.benches.rows(ALPHA, 'SELECT count(*) FROM cue_pairs'), [(1,)])


class CueWorkdayFlowTests(FlowCase):
    def _plates_and_pair(self):
        cue, retained, bottom, top, confirmed = prepare_plates(self)
        released = self.post(ALPHA, '/dispatches', cue_release_body(self, confirmed, cue))
        installed = self.install(released)
        wire_direct(self.benches)
        return cue, retained, bottom, top, confirmed, released, installed

    def test_blocked_clear_repairs_transfer_roundtrip_and_original_source_proof(self):
        cue, retained, bottom, top, confirmed, released, installed = self._plates_and_pair()
        cue_id = released['cue_id']
        auth0 = released['authority_id']

        # Alpha is offline: beta operates from its local qualification only.
        self.benches.stop(ALPHA)

        before = self.piece(BETA)
        blocked_body = self.stroke_body(BETA, PIECE, layer='finish', color=None)
        status, reply = self.benches.post(BETA, f'/benches/beta/strokes', blocked_body)
        self.assertEqual(status, 409, reply)
        self.assertEqual(reply['error'], 'cue_unauthorized_reveal')
        after = self.piece(BETA)
        self.assertEqual(after['version'], before['version'])
        self.assertEqual([m['mark_id'] for m in after['marks']],
                         [m['mark_id'] for m in before['marks']])
        # The yellow top mark and working version are untouched.
        self.assertEqual(self.proof(BETA)['cells'][0], cell(0, 0, 'yellow', top['mark_id']))

        # A stroke on another cell is outside the paired cell and proceeds.
        added = self.stroke(BETA, x=1, y=0)
        self.assertEqual(added['changed'], True)
        self.assertEqual(self.proof(BETA)['cells'][1], cell(1, 0, 'blue', added['mark_id']))

        # Restart alpha and rewire the peer links (restart assigns a fresh port).
        self.benches.start(ALPHA)
        wire_direct(self.benches)

        # Alpha's stay cell still shows blue -> the outgoing transfer is refused.
        t_blocked = {'request_id': 'cue-t-blocked', 'cue_id': cue_id, 'authority_id': auth0}
        status, reply = self.benches.post(ALPHA, '/cue-transfers', t_blocked)
        self.assertEqual(status, 409, reply)
        self.assertEqual(reply['error'], 'cue_cell_shows_color')
        self.assertEqual(self.benches.rows(ALPHA, 'SELECT count(*) FROM cue_transfers'), [(0,)])

        # Alpha clears the blue stay pen; the cell no longer shows the identification color.
        stay_clear = self.stroke(ALPHA, STAY, layer='base', color=None)
        self.assertTrue(stay_clear['changed'])
        self.assertEqual(self.proof(ALPHA, STAY)['cells'][0], cell(0, 0))

        # First successful handover alpha -> beta.
        t1_body = {'request_id': 'cue-t1', 'cue_id': cue_id, 'authority_id': auth0}
        t1 = self.post(ALPHA, '/cue-transfers', t1_body)
        self.assertEqual(set(t1), {'request_id', 'cue_id', 'from_bench', 'to_bench',
                                   'authority_id', 'next_authority_id'})
        self.assertEqual(t1['request_id'], 'cue-t1')
        self.assertEqual(t1['cue_id'], cue_id)
        self.assertEqual((t1['from_bench'], t1['to_bench']), (ALPHA, BETA))
        self.assertEqual(t1['authority_id'], auth0)
        next_auth = t1['next_authority_id']
        self.assertTrue(next_auth.startswith('beta:'))

        # Transfer won the race: alpha's new blue reveal is refused with no new version.
        stay_before = self.piece(ALPHA, STAY)
        reveal_body = self.stroke_body(ALPHA, STAY, x=0, y=0, layer='base', color='blue')
        status, reply = self.benches.post(ALPHA, f'/benches/alpha/strokes', reveal_body)
        self.assertEqual(status, 409, reply)
        self.assertEqual(reply['error'], 'cue_unauthorized_reveal')
        self.assertEqual(self.piece(ALPHA, STAY)['version'], stay_before['version'])

        # Alpha disconnected again; beta now holds and clears the yellow surface.
        self.benches.stop(ALPHA)
        cleared_yellow = self.stroke(BETA, layer='finish', color=None)
        self.assertTrue(cleared_yellow['changed'])
        visible = self.proof(BETA)['cells'][0]
        # The bottom pen was never repainted, so the revealed mark is the original alpha-carried pen.
        self.assertEqual(visible, cell(0, 0, 'blue', bottom['mark_id']))
        # The signed confirmation sample from alpha is still retrievable at beta with its original body.
        self.assertEqual(self.get(BETA, f"/proofs/{confirmed['proof_id']}"), confirmed)

        # Beta's cell now shows blue, so handing back is refused until it is cleared/covered.
        self.benches.start(ALPHA)
        wire_direct(self.benches)
        t_back_blocked = {'request_id': 'cue-t2-blocked', 'cue_id': cue_id, 'authority_id': next_auth}
        status, reply = self.benches.post(BETA, '/cue-transfers', t_back_blocked)
        self.assertEqual(status, 409, reply)
        self.assertEqual(reply['error'], 'cue_cell_shows_color')

        # Clear the revealed original base pen, then hand back beta -> alpha.
        self.stroke(BETA, layer='base', color=None)
        t2_body = {'request_id': 'cue-t2', 'cue_id': cue_id, 'authority_id': next_auth}
        t2 = self.post(BETA, '/cue-transfers', t2_body)
        self.assertEqual((t2['from_bench'], t2['to_bench']), (BETA, ALPHA))
        self.assertEqual(t2['authority_id'], next_auth)
        alpha_auth = t2['next_authority_id']
        self.assertTrue(alpha_auth.startswith('alpha:'))

        # Alpha holds again and may reveal blue; beta may not, even with the old qualification on a new number.
        alpha_repaint = self.stroke(ALPHA, STAY, layer='base', color='blue')
        self.assertEqual(self.proof(ALPHA, STAY)['cells'][0],
                         cell(0, 0, 'blue', alpha_repaint['mark_id']))
        status, reply = self.benches.post(BETA, '/cue-transfers',
                                          {'request_id': 'cue-old-auth', 'cue_id': cue_id,
                                           'authority_id': next_auth})
        self.assertEqual(status, 409, reply)
        self.assertEqual(reply['error'], 'cue_authority_conflict')
        status, reply = self.benches.post(BETA, f'/benches/beta/strokes',
                                           self.stroke_body(BETA, PIECE, x=0, y=0, layer='base', color='blue'))
        self.assertEqual(status, 409, reply)
        self.assertEqual(reply['error'], 'cue_unauthorized_reveal')

        # Old transfer number replays return the original receipt without changing current authority.
        self.assertEqual(self.post(ALPHA, '/cue-transfers', t1_body), t1)
        self.assertEqual(self.get(ALPHA, '/cue-transfers/cue-t1'), t1)
        self.assertEqual(self.benches.rows(ALPHA, 'SELECT holder_bench, authority_id FROM cue_pairs'),
                         [(ALPHA, alpha_auth)])
        self.assertEqual(self.benches.rows(BETA, 'SELECT holder_bench, authority_id FROM cue_pairs'),
                         [(ALPHA, alpha_auth)])

    def test_hidden_base_repaint_under_yellow_is_legal_for_unauthorized_bench(self):
        _, _, bottom, top, confirmed, released, _ = self._plates_and_pair()
        # Beta is the non-holder right after install; repainting the hidden blue base does not
        # change the actually visible yellow cell, so the pairing guard must not block it.
        repaint = self.stroke(BETA, layer='base', color='blue')
        self.assertNotEqual(repaint['mark_id'], bottom['mark_id'])
        proof = self.proof(BETA)
        self.assertEqual(proof['cells'][0], cell(0, 0, 'yellow', top['mark_id']))
        # Clearing the yellow surface afterwards would reveal the (repainted) blue base while
        # beta still lacks authority, so that clear is refused and the yellow top stays visible.
        before = self.piece(BETA)
        status, reply = self.benches.post(BETA, f'/benches/beta/strokes',
                                           self.stroke_body(BETA, PIECE, layer='finish', color=None))
        self.assertEqual(status, 409, reply)
        self.assertEqual(reply['error'], 'cue_unauthorized_reveal')
        self.assertEqual(self.piece(BETA)['version'], before['version'])
        self.assertEqual(self.proof(BETA)['cells'][0], cell(0, 0, 'yellow', top['mark_id']))

    def test_transfer_waits_for_install_and_succeeds_when_connected(self):
        cue, _, _, _, confirmed = prepare_plates(self)
        released = self.post(ALPHA, '/dispatches', cue_release_body(self, confirmed, cue))
        cue_id, auth0 = released['cue_id'], released['authority_id']
        wire_direct(self.benches)

        # Make alpha's sender cell non-blue first.
        self.stroke(ALPHA, STAY, layer='base', color=None)

        wait_body = {'request_id': 'cue-wait-1', 'cue_id': cue_id, 'authority_id': auth0}
        status, pending = self.benches.post(ALPHA, '/cue-transfers', wait_body)
        self.assertEqual(status, 202, pending)
        self.assertEqual(pending, {'request_id': 'cue-wait-1', 'cue_id': cue_id, 'status': 'pending'})
        self.assertEqual(self.get(ALPHA, '/cue-transfers/cue-wait-1'), pending)

        # Installing the sealed dispatch activates the pairing at beta with the same initial authority.
        self.install(released)
        self.assertEqual(self.benches.rows(BETA, 'SELECT holder_bench, authority_id, status FROM cue_pairs'),
                         [(ALPHA, auth0, 'active')])

        # Same number and parameters continue; conditions are now complete and the handover must happen.
        receipt = self.post(ALPHA, '/cue-transfers', wait_body)
        self.assertEqual(receipt['request_id'], 'cue-wait-1')
        self.assertEqual(receipt['to_bench'], BETA)
        self.assertEqual(receipt['authority_id'], auth0)
        self.assertEqual(self.get(ALPHA, '/cue-transfers/cue-wait-1'), receipt)


class CueLostReplyRelayTests(FlowCase):
    def test_lost_reply_202_reconcile_and_stale_old_piece_does_not_restore_authority(self):
        cue, retained, bottom, top, confirmed = prepare_plates(self)
        released = self.post(ALPHA, '/dispatches', cue_release_body(self, confirmed, cue))
        cue_id, auth0 = released['cue_id'], released['authority_id']
        self.install(released)

        # The outgoing alpha cell must not show blue.
        self.stroke(ALPHA, STAY, layer='base', color=None)

        beta_addr = self.benches.servers[BETA][0].server_address
        with ReplyRelay(beta_addr) as relay:
            relay.drop_reply(1)
            # Restart alpha so its peer path goes through the reply-dropping relay.
            self.benches.stop(ALPHA)
            self.benches.start(ALPHA)
            alpha_server = self.benches.servers[ALPHA][0]
            alpha_server.peer_url = relay.url
            alpha_addr = alpha_server.server_address
            self.benches.servers[BETA][0].peer_url = f'http://{alpha_addr[0]}:{alpha_addr[1]}'

            t1_body = {'request_id': 'cue-lost-t1', 'cue_id': cue_id, 'authority_id': auth0}
            status, pending = self.benches.post(ALPHA, '/cue-transfers', t1_body)
            self.assertEqual(status, 202, pending)
            self.assertEqual(pending['status'], 'pending')

            exchanges = relay.exchanges()
            self.assertEqual(len(exchanges), 1)
            self.assertEqual(exchanges[0].status, 201)
            t1_original = json.loads(exchanges[0].reply)
            next_auth = t1_original['next_authority_id']
            self.assertTrue(next_auth.startswith('beta:'))

            # The pending query is read-only and must not advance the handover.
            self.assertEqual(self.get(ALPHA, '/cue-transfers/cue-lost-t1'), pending)
            self.assertEqual(self.benches.rows(ALPHA, 'SELECT holder_bench, authority_id FROM cue_pairs'),
                             [(ALPHA, auth0)])

            # Reopen-like continuation with the same number and parameters reconciles via idempotent peer call.
            t1_receipt = self.post(ALPHA, '/cue-transfers', t1_body)
            self.assertEqual(t1_receipt, t1_original)
            self.assertEqual(self.get(ALPHA, '/cue-transfers/cue-lost-t1'), t1_original)
            self.assertEqual(self.benches.rows(ALPHA, 'SELECT holder_bench, authority_id FROM cue_pairs'),
                             [(BETA, next_auth)])
            self.assertEqual(self.benches.rows(BETA, 'SELECT holder_bench, authority_id FROM cue_pairs'),
                             [(BETA, next_auth)])

            # Beta holds offline-capable authority: clear yellow and keep the original source pen.
            self.stroke(BETA, layer='finish', color=None)
            self.assertEqual(self.proof(BETA)['cells'][0], cell(0, 0, 'blue', bottom['mark_id']))
            self.stroke(BETA, layer='base', color=None)  # make the travel cell non-blue for the return

            t2_body = {'request_id': 'cue-lost-t2', 'cue_id': cue_id, 'authority_id': next_auth}
            t2 = self.post(BETA, '/cue-transfers', t2_body)
            alpha_auth = t2['next_authority_id']
            self.assertEqual(t2['to_bench'], ALPHA)

            # The in-flight old T1 peer piece arrives late at beta: old receipt is still returnable,
            # but it must not move current authority back to beta.
            stale_peer_body = json.loads(exchanges[0].body)
            status, stale_reply = self.benches.post(BETA, '/cue-peer/handovers', stale_peer_body)
            self.assertEqual(status, 201)
            self.assertEqual(stale_reply, t1_original)
            self.assertEqual(self.benches.rows(BETA, 'SELECT holder_bench, authority_id FROM cue_pairs'),
                             [(ALPHA, alpha_auth)])

            # Re-delivering the first transfer request to alpha likewise returns the old original.
            self.assertEqual(self.post(ALPHA, '/cue-transfers', t1_body), t1_original)
            self.assertEqual(self.benches.rows(ALPHA, 'SELECT holder_bench, authority_id FROM cue_pairs'),
                             [(ALPHA, alpha_auth)])

            # Current holder alpha can reveal blue; beta cannot borrow the old T1 qualification.
            self.stroke(ALPHA, STAY, layer='base', color='blue')
            status, reply = self.benches.post(BETA, f'/benches/beta/strokes',
                                               self.stroke_body(BETA, PIECE, x=0, y=0,
                                                                 layer='base', color='blue'))
            self.assertEqual(status, 409, reply)
            self.assertEqual(reply['error'], 'cue_unauthorized_reveal')


if __name__ == '__main__':
    unittest.main()
