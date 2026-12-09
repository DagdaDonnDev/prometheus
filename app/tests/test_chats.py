"""Separate chats per tab: new chat isolation, switching, search, saving."""

import unittest

from core.you.tabs import Tab, TabManager


def _tab():
    return Tab(id="prometheus", name="Chat", icon="", domains=[], system_prompt="")


class TestChats(unittest.TestCase):
    def test_new_chat_starts_empty(self):
        # Step 1: talk in one chat; Step 2: start a new one — nothing carries over
        t = _tab()
        t.add_message("user", "Tell me about Inception")
        t.add_message("assistant", "A film about dreams.")
        first = t.chat_id
        t.new_chat()
        self.assertEqual(t.history, [])
        self.assertEqual(t.get_ollama_messages(), [])
        self.assertEqual(len(t.chats), 1)
        self.assertEqual(t.chats[0]["id"], first)
        self.assertEqual(t.chats[0]["title"], "Tell me about Inception")

    def test_empty_chat_is_not_saved(self):
        t = _tab()
        t.new_chat()
        t.new_chat()
        self.assertEqual(t.chats, [])

    def test_open_switches_and_keeps_both(self):
        t = _tab()
        t.add_message("user", "first chat")
        a = t.chat_id
        t.new_chat()
        t.add_message("user", "second chat")
        b = t.chat_id
        self.assertTrue(t.open_chat(a))
        self.assertEqual(t.history[0]["content"], "first chat")
        self.assertEqual([c["id"] for c in t.chats], [b])
        self.assertFalse(t.open_chat("missing"))
        ids = {c["id"] for c in t.all_chats()}
        self.assertEqual(ids, {a, b})
        self.assertEqual([c["id"] for c in t.all_chats() if c["current"]], [a])

    def test_delete_and_rename(self):
        t = _tab()
        t.add_message("user", "keep me")
        a = t.chat_id
        t.new_chat()
        t.add_message("user", "delete me")
        t.rename_chat(a, "  Kept  ")
        self.assertEqual(t.chats[0]["title"], "Kept")
        t.delete_chat(t.chat_id)                 # the current one
        self.assertEqual(t.history, [])
        self.assertEqual([c["id"] for c in t.all_chats()], [a])
        t.delete_chat(a)
        self.assertEqual(t.all_chats(), [])

    def test_search_matches_words_in_messages(self):
        t = _tab()
        t.add_message("user", "how do I purify water")
        t.new_chat()
        t.add_message("user", "favourite films")
        t.add_message("assistant", "Inception is a good one")
        self.assertEqual(len(t.all_chats("inception")), 1)
        self.assertEqual(len(t.all_chats("purify WATER")), 1)
        self.assertEqual(t.all_chats("purify films"), [])
        self.assertEqual(len(t.all_chats("")), 2)

    def test_round_trip(self):
        t = _tab()
        t.add_message("user", "one")
        t.new_chat()
        t.add_message("user", "two")
        back = Tab.from_dict(t.to_dict())
        self.assertEqual(back.chat_id, t.chat_id)
        self.assertEqual(back.chat_title, "two")
        self.assertEqual(back.chats, t.chats)

    def test_clear_tab(self):
        m = TabManager.__new__(TabManager)
        t = _tab()
        m.tabs = [t]
        m.save = lambda: None
        t.add_message("user", "old")
        t.new_chat()
        t.add_message("user", "current")
        m.clear_tab("prometheus")
        self.assertEqual(t.history, [])
        self.assertEqual(t.chat_title, "")
        self.assertEqual(len(t.chats), 1)
        m.clear_tab("prometheus", every_chat=True)
        self.assertEqual(t.chats, [])


class TestChatFiles(unittest.TestCase):
    """Old chats in memory/chats/<section>/ (owner, 2026-12-09)."""

    def setUp(self):
        import os
        import tempfile
        self.old = os.getcwd()
        self.tmp = tempfile.mkdtemp()
        os.chdir(self.tmp)

    def tearDown(self):
        import os
        import shutil
        os.chdir(self.old)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _manager(self):
        return TabManager()

    def test_moves_over_and_writes_only_what_changed(self):
        import json
        import os
        from pathlib import Path
        Path("memory").mkdir()
        # an older tabs.json with the chats inside it
        old = {"active_tab_id": "prometheus", "tabs": [{
            "id": "survival", "history": [{"role": "user", "content": "now"}], "chat_id": "cur",
            "chats": [{"id": "20261201-100000-aaaaaa", "title": "Water", "updated": "2026-12-01",
                       "history": [{"role": "user", "content": "how to purify water"}]}]}]}
        Path("memory/tabs.json").write_text(json.dumps(old), encoding="utf-8")
        m = self._manager()
        survival = m.get_tab("survival")
        self.assertEqual([c["title"] for c in survival.chats], ["Water"])
        m.save()
        f = Path("memory/chats/survival/20261201-100000-aaaaaa.json")
        self.assertTrue(f.exists())
        self.assertNotIn("purify", Path("memory/tabs.json").read_text(encoding="utf-8"))
        # nothing changed → not written again
        os.utime(f, (1, 1))
        m.save()
        self.assertEqual(f.stat().st_mtime, 1)
        # read back from the folder alone
        m2 = self._manager()
        self.assertEqual(m2.get_tab("survival").chats[0]["history"][0]["content"], "how to purify water")
        # renamed → written; deleted → file gone
        m2.get_tab("survival").rename_chat("20261201-100000-aaaaaa", "Clean water")
        m2.save()
        self.assertIn("Clean water", f.read_text(encoding="utf-8"))
        m2.get_tab("survival").delete_chat("20261201-100000-aaaaaa")
        m2.save()
        self.assertFalse(f.exists())

    def test_opened_chat_lives_in_tabs_json_and_broken_files_are_left(self):
        from pathlib import Path
        m = self._manager()
        t = m.get_tab("prometheus")
        t.add_message("user", "first chat")
        first = t.chat_id
        t.new_chat()
        t.add_message("user", "second chat")
        m.save()
        f = Path("memory/chats/prometheus") / (first + ".json")
        self.assertTrue(f.exists())
        broken = Path("memory/chats/prometheus/odd.json")
        broken.write_text("{ cut off", encoding="utf-8")
        t.open_chat(first)                       # now the open one: in tabs.json, file removed
        m.save()
        self.assertFalse(f.exists())
        self.assertIn("first chat", Path("memory/tabs.json").read_text(encoding="utf-8"))
        self.assertTrue(broken.exists())        # never ours to delete
        back = self._manager()
        self.assertEqual(back.get_tab("prometheus").chat_title, "first chat")
        self.assertEqual([c["title"] for c in back.get_tab("prometheus").chats], ["second chat"])

    def test_removed_section_takes_its_chats(self):
        from pathlib import Path
        m = self._manager()
        tab = m.add_custom_tab("Radio", "radio", "radios")
        tab.add_message("user", "ham bands")
        tab.new_chat()
        m.save()
        folder = Path("memory/chats") / tab.id
        self.assertEqual(len(list(folder.glob("*.json"))), 1)
        m.remove_custom_tab(tab.id)
        self.assertFalse(folder.exists())


if __name__ == "__main__":
    unittest.main()
