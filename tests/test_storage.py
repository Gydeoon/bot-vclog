import sqlite3
import tempfile
import unittest
from pathlib import Path

from storage import SessionStore


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / 'data' / 'voice.sqlite3'
        self.store = SessionStore(self.path)

    def tearDown(self):
        self.store.close()
        self.folder.cleanup()

    def change(self, before, after, now, **kwargs):
        return self.store.transition(1, 2, "O'Brien @everyone", before, after, now, **kwargs)

    def rows(self):
        return self.store.db.execute('SELECT * FROM sessions ORDER BY id').fetchall()

    def test_join_move_leave(self):
        closed, joined = self.change(None, (10, 'General'), 100)
        self.assertIsNone(closed)
        self.assertEqual(joined['joined_at'], 100)
        left, moved = self.change((10, 'General'), (11, 'Other'), 160)
        self.assertEqual((left['joined_at'], left['left_at'], left['end_reason']), (100, 160, 'move'))
        self.assertEqual(moved['joined_at'], 160)
        left, opened = self.change((11, 'Other'), None, 200)
        self.assertIsNone(opened)
        self.assertEqual(left['left_at'], 200)
        self.assertEqual(len(self.rows()), 2)

    def test_same_channel_and_duplicate_join_do_not_add_sessions(self):
        self.change(None, (10, 'General'), 100)
        self.assertEqual(self.change((10, 'General'), (10, 'General'), 110), (None, None))
        self.assertEqual(self.change(None, (10, 'General'), 120), (None, None))
        self.assertEqual(len(self.rows()), 1)

    def test_unknown_join_and_interrupted_leave_are_not_invented(self):
        self.change(None, (10, 'General'), 100, known_join=False)
        row, _ = self.change((10, 'General'), None, 150)
        self.assertIsNone(row['joined_at'])
        self.assertEqual(row['left_at'], 150)
        self.change(None, (10, 'General'), 200)
        self.assertEqual(self.store.interrupt(1, 250, 'connection_lost'), 1)
        row = self.rows()[-1]
        self.assertIsNone(row['left_at'])
        self.assertEqual(row['closed_at'], 250)
        self.assertEqual(row['end_reason'], 'connection_lost')
        self.assertEqual(self.store.interrupt(1, 260, 'connection_lost'), 0)

    def test_unknown_leave_is_still_recorded(self):
        row, _ = self.change((10, 'General'), None, 150)
        self.assertIsNone(row['joined_at'])
        self.assertEqual(row['left_at'], 150)

    def test_mismatched_previous_channel_interrupts_old_session(self):
        self.change(None, (10, 'General'), 100)
        closed, opened = self.change((11, 'Missed'), (12, 'New'), 200)
        self.assertIsNone(closed['left_at'])
        self.assertEqual(closed['end_reason'], 'interrupted')
        self.assertEqual(opened['channel_id'], 12)

    def test_database_reopen_preserves_history_and_user_names(self):
        self.change(None, (10, 'General'), 100)
        self.store.close()
        self.store = SessionStore(self.path)
        self.assertEqual(self.rows()[0]['user_name'], "O'Brien @everyone")
        self.assertEqual(self.store.interrupt(1, 200, 'restart'), 1)
        self.change(None, (10, 'General'), 200, known_join=False)
        self.assertEqual(len(self.rows()), 2)
        self.assertIsNone(self.rows()[1]['joined_at'])

    def test_move_rolls_back_if_new_row_cannot_be_saved(self):
        self.change(None, (10, 'General'), 100)
        with self.assertRaises(sqlite3.IntegrityError):
            self.change((10, 'General'), (11, None), 200)
        self.assertIsNone(self.rows()[0]['closed_at'])
        self.assertEqual(len(self.rows()), 1)

    def test_different_servers_and_users_do_not_close_each_other(self):
        self.change(None, (10, 'General'), 100)
        self.store.transition(1, 3, 'Other', None, (10, 'General'), 100)
        self.store.transition(9, 2, 'Same user', None, (90, 'Elsewhere'), 100)
        self.assertEqual(self.store.interrupt(1, 150, 'shutdown'), 2)
        rows = self.rows()
        self.assertIsNone(rows[-1]['closed_at'])


if __name__ == '__main__':
    unittest.main()
