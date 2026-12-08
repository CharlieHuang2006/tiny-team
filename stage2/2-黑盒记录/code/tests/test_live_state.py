"""S2-11 item 3: the Mac's msg_id must survive a session.

`bb_live` numbers messages from the state file.  A tool that starts at 1 again
(the S2-10 bug) makes the second session reuse ids the card has seen, so this
pins the property at the only place that can hold it.
"""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import bb_live as L          # noqa: E402


def state(**kw):
    st = dict(offset=0, consumed=0, prefix_sha256="00" * 32, next_msg_id=1,
              pending=[])
    st.update(kw)
    return st


class MsgIdTest(unittest.TestCase):
    def test_a_new_state_starts_at_one(self):
        path = os.path.join(tempfile.mkdtemp(), "s.json")
        self.assertEqual(L.load_state(path)["next_msg_id"], 1)

    def test_the_id_continues_after_a_restart(self):
        path = os.path.join(tempfile.mkdtemp(), "s.json")
        st = L.load_state(path)
        st["next_msg_id"] = 42
        L.save_state(path, st)
        again = L.load_state(path)
        self.assertEqual(again["next_msg_id"], 42)

    def test_pending_ids_are_kept_so_a_resend_reuses_them(self):
        path = os.path.join(tempfile.mkdtemp(), "s.json")
        st = L.load_state(path)
        st["pending"] = [dict(id=7, payload_b64="YQ==", t_host=1, src=0)]
        L.save_state(path, st)
        again = L.load_state(path)
        self.assertEqual([p["id"] for p in again["pending"]], [7])


if __name__ == "__main__":
    unittest.main()
