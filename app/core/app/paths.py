"""
Project paths — one place that knows where things live on disk.

PROJECT_DIR   the folder with main.py
setup_dir()   prometheus_setup/ — downloads, Piper, dumps. It may sit inside
              app/, next to it, or next to the prometheus folder that holds
              Prometheus.exe and app/ (…/prometheus_setup beside …/prometheus);
              whichever exists is used, inside first.
"""

from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent.parent


def setup_places(project: Path = None) -> list:
    """Every place prometheus_setup may be: inside app/, beside it, beside the prometheus folder."""
    project = project or PROJECT_DIR
    return [project / "prometheus_setup", project.parent / "prometheus_setup",
            project.parent.parent / "prometheus_setup"]


def setup_dir(project: Path = None) -> Path:
    """
    The prometheus_setup folder in use: the first one that has something in it
    (an empty one left behind after moving it — owner, 2026-12-10: "wikipedia is
    now adjacent to the prometheus folder in prometheus_setup" — doesn't count),
    else the first that exists, else inside app/ for new downloads.
    """
    places = setup_places(project)
    for place in places:
        if place.is_dir() and any(place.iterdir()):
            return place
    for place in places:
        if place.is_dir():
            return place
    return places[0]


def find_setup_file(name: str, project: Path = None):
    """The folder (of all the prometheus_setup places) holding `name` or a
    half-downloaded `name.part` — so a moved dump is found, not downloaded again."""
    places = setup_places(project)
    for place in places:                       # a finished download first…
        if (place / name).exists():
            return place
    for place in places:                       # …then one to carry on
        if (place / (name + ".part")).exists():
            return place
    return None
