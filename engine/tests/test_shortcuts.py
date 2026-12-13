import pytest

from jarvis.actuators.apps import AppEntry, AppIndex
from jarvis.actuators.youtube import first_video_ids, youtube_search_url

APPS = [
    AppEntry("Google Chrome", "Chrome"),
    AppEntry("Notepad", "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"),
    AppEntry("Settings", "windows.immersivecontrolpanel_cw5n1h2txyewy!microsoft.windows.immersivecontrolpanel"),
    AppEntry("WSL Settings", "{6D80}\\WSL\\wslsettings.exe"),
    AppEntry("EPSON Scan Settings", "{F38B}\\escfg.exe"),
    AppEntry("Spotify", "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"),
    AppEntry("Microsoft Edge", "MSEdge"),
    AppEntry("Visual Studio Code", "Microsoft.VisualStudioCode"),
    AppEntry("Calculator", "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"),
]


@pytest.fixture
def idx():
    return AppIndex(APPS)


@pytest.mark.parametrize(
    "query,expected",
    [
        ("spotify", "Spotify"),
        ("Spotify", "Spotify"),
        ("chrome", "Google Chrome"),
        ("google chrome", "Google Chrome"),
        ("notepad", "Notepad"),
        ("settings", "Settings"),  # exact beats "WSL Settings"
        ("edge", "Microsoft Edge"),
        ("vs code", "Visual Studio Code"),
        ("vscode", "Visual Studio Code"),
        ("calc", "Calculator"),
        ("the spotify app", "Spotify"),
        ("notpad", "Notepad"),  # typo
    ],
)
def test_best_match(idx, query, expected):
    m = idx.match(query)
    assert m.best is not None and m.best.name == expected


def test_no_match_for_nonsense(idx):
    m = idx.match("photoshop")
    assert m.best is None
    assert m.candidates == [] or all(c.name != "Spotify" for c in m.candidates[:1])


def test_candidates_are_ranked(idx):
    m = idx.match("settings")
    assert [c.name for c in m.candidates[:3]][0] == "Settings"
    assert "WSL Settings" in [c.name for c in m.candidates]


def test_empty_index():
    assert AppIndex([]).match("spotify").best is None


HTML = (
    'var ytInitialData = {"contents":{"videoRenderer":{"videoId":"4NRXx6U8ABQ","title":"Blinding Lights"}},'
    '"x":{"videoRenderer":{"videoId":"fHI8X4OXluQ"}},"ad":{"videoId":"4NRXx6U8ABQ"},'
    '"shelf":{"reelItemRenderer":{"videoId":"shortshort1"}}};'
)


def test_first_video_ids_in_order_without_duplicates():
    assert first_video_ids(HTML) == ["4NRXx6U8ABQ", "fHI8X4OXluQ"]


def test_first_video_ids_empty_page():
    assert first_video_ids("<html>nothing</html>") == []


def test_search_url_encodes_query():
    assert youtube_search_url("lofi hip hop & chill") == (
        "https://www.youtube.com/results?search_query=lofi+hip+hop+%26+chill"
    )
