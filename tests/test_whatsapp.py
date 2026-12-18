from cyp import whatsapp as w

NAME = 'resource-id="com.whatsapp:id/storage_usage_chat_contact_name"'
SIZE = 'resource-id="com.whatsapp:id/storage_usage_chat_used_space"'


def node(text, rid, y):
    return f'<node text="{text}" {rid} bounds="[180,{y - 27}][600,{y + 27}]" />'


def test_pairs_by_row_and_skips_cut_rows():
    xml = "".join([
        node("Cut off top", NAME, 250),                      # size scrolled out of view
        node("Group A", NAME, 1160), node("3.1 GB", SIZE, 1160),
        node("B &amp; C &#129400;", NAME, 1300), node("958.2 MB", SIZE, 1302),
        node("9 kB", SIZE, 2330),                            # name scrolled out of view
    ])
    assert w.parse_chats(xml) == [("Group A", "3.1 GB"), ("B & C \U0001f978", "958.2 MB")]


def test_parse_size():
    assert w.parse_size("3.1 GB") == int(3.1 * (1 << 30))
    assert w.parse_size("958.2\u202fMB") == int(958.2 * (1 << 20))
    assert w.parse_size("0 kB") == 0
    assert w.parse_size("n/a") == 0


def test_locked_whatsapp_raises(monkeypatch):
    from fakeadb import FakeAdb
    import pytest
    monkeypatch.setattr(w.time, "sleep", lambda s: None)
    fake = FakeAdb()
    fake.on_shell(r"uiautomator dump", '<node text="Unlock to use WhatsApp" bounds="[0,0][10,10]" />')
    with pytest.raises(w.WhatsAppLocked):
        w.chat_storage(fake)
    assert not any("input tap" in c[-1] for c in fake.calls)


def test_never_taps_anything_but_open_and_see_all(monkeypatch):
    from fakeadb import FakeAdb
    monkeypatch.setattr(w.time, "sleep", lambda s: None)
    fake = FakeAdb()
    screen = ('<node text="Free up storage" bounds="[180,306][462,360]" />'
              '<node text="See all" resource-id="com.whatsapp:id/storage_usage_see_all_button" bounds="[20,1450][240,1550]" />'
              '<node text="Clear all app data" resource-id="com.whatsapp:id/row_text" bounds="[180,2223][506,2277]" />'
              + node("Group A", NAME, 1160) + node("1.0 GB", SIZE, 1160))
    fake.on_shell(r"uiautomator dump", screen)
    fake.on_shell(r"^wm size", "Physical size: 1080x2400\n")
    rows = w.chat_storage(fake, max_scrolls=3)
    taps = [c[-1] for c in fake.calls if c[-1].startswith("input tap")]
    assert taps == ["input tap 321 333", "input tap 130 1500"]  # open list, See all — never "Clear all app data"
    assert rows == [{"name": "Group A", "size_text": "1.0 GB", "size_bytes": 1 << 30}]
