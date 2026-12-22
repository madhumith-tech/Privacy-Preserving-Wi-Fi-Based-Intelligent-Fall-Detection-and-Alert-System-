"""UI architecture, Precision Blue dark theme WCAG AA contrast, Plotly readability, Simple View, and Advanced View tests."""

from __future__ import annotations

import ast
import py_compile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import plotly.graph_objects as go
from fastapi.testclient import TestClient

from backend.api.app import create_app
from frontend.api_client import WiFiSenseAPIClient
from frontend.app import NAV_PAGES, SIMPLE_PAGES
from frontend.components import esc, pill_html
from frontend.theme import COLORS, apply_clinical_plotly_layout
from frontend.views.simple_alerts import compute_remaining_seconds


def _relative_luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))

    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1 = _relative_luminance(fg_hex)
    l2 = _relative_luminance(bg_hex)
    lighter, darker = max(l1, l2), min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


class _TestClientBridge(WiFiSenseAPIClient):
    """Bridges WiFiSenseAPIClient calls directly to FastAPI TestClient without opening sockets."""

    def __init__(self, tc: TestClient, token: str | None = None) -> None:
        super().__init__(base_url="http://testserver", token=token)
        self._tc = tc

    def _get(self, path: str, params=None):
        r = self._tc.get(path, params=params, headers=self._headers())
        r.raise_for_status()
        return r.json()

    def _post(self, path: str, json_body=None):
        r = self._tc.post(path, json=json_body or {}, headers=self._headers())
        r.raise_for_status()
        return r.json()

    def _delete(self, path: str):
        r = self._tc.delete(path, headers=self._headers())
        r.raise_for_status()
        return r.json()


def test_precision_blue_dark_tokens_wcag_aa_and_plotly_layout() -> None:
    cfg_toml = Path(".streamlit/config.toml").read_text(encoding="utf-8")
    assert 'base = "dark"' in cfg_toml
    assert "#090D16" in cfg_toml
    assert "#111827" in cfg_toml
    assert "#F8FAFC" in cfg_toml
    assert "#3B82F6" in cfg_toml

    assert COLORS["bg"] == "#090D16"
    assert COLORS["surface"] == "#111827"
    assert COLORS["surface_elevated"] == "#1E293B"
    assert COLORS["text_primary"] == "#F8FAFC"
    assert COLORS["text_secondary"] == "#94A3B8"
    assert COLORS["text_muted"] == "#64748B"
    assert COLORS["primary"] == "#3B82F6"
    assert COLORS["primary_hover"] == "#2563EB"
    assert COLORS["accent_glow"] == "rgba(59, 130, 246, 0.15)"
    assert COLORS["success"] == "#10B981"
    assert COLORS["warning"] == "#F59E0B"
    assert COLORS["error"] == "#EF4444"
    assert COLORS["info"] == "#06B6D6"

    # WCAG AA (>= 4.5:1) across dark surfaces and primary action buttons
    for bg in ("#090D16", "#111827", "#1E293B"):
        assert _contrast_ratio("#F8FAFC", bg) >= 4.5
        assert _contrast_ratio("#94A3B8", bg) >= 4.5
    assert _contrast_ratio("#FFFFFF", "#2563EB") >= 4.5
    for ink in (COLORS["pastel_green_ink"], COLORS["pastel_amber_ink"], COLORS["pastel_pink_ink"], COLORS["sky_ink"]):
        assert _contrast_ratio(ink, "#111827") >= 4.5

    # Status never shown by color alone -> pill includes symbol + escaped text
    p_ok = pill_html("Active", "green")
    assert "✓" in p_ok and "Active" in p_ok
    p_err = pill_html("<Check>", "pink")
    assert "✕" in p_err and "&lt;Check&gt;" in p_err and "<Check>" not in p_err

    # Readable dark Plotly figure layout
    fig = apply_clinical_plotly_layout(go.Figure(), title="CSI Trace", xaxis_title="Time (s)", yaxis_title="Amp")
    assert fig.layout.paper_bgcolor == "#111827"
    assert fig.layout.plot_bgcolor == "#090D16"
    assert fig.layout.font.color == "#F8FAFC"


def test_navigation_structure_simple_5_and_advanced_9() -> None:
    assert list(SIMPLE_PAGES.keys()) == ["Home", "Alerts", "Activity", "Guardians", "Settings"]
    assert list(NAV_PAGES.keys()) == [
        "Overview",
        "Live Monitoring",
        "Alerts & Reviews",
        "Analytics",
        "Dataset",
        "Models",
        "Users & Guardians",
        "Settings",
        "Audit Logs",
    ]


def test_simple_view_plain_language_and_countdown() -> None:
    # Countdown parses ISO deadline cleanly and clamps expired timers to 0
    now = datetime(2026, 12, 22, 10, 0, 0, tzinfo=timezone.utc)
    future = (now + timedelta(seconds=42)).isoformat()
    past = (now - timedelta(seconds=10)).isoformat()
    assert compute_remaining_seconds(future, now_utc=now) == 42
    assert compute_remaining_seconds(past, now_utc=now) == 0
    assert compute_remaining_seconds("not-a-timestamp", now_utc=now) is None

    # Simple View source modules must avoid CSI / Stage 1 / Stage 2 / classifier jargon in string literals
    banned_jargon = ("stage 1", "stage 2", "subcarrier", "feature extraction", "classifier", "fft", "hampel")
    simple_files = [
        "frontend/views/simple_home.py",
        "frontend/views/simple_alerts.py",
        "frontend/views/simple_activity.py",
        "frontend/views/simple_guardians.py",
        "frontend/views/simple_settings.py",
    ]
    combined_literals: list[str] = []
    for path_str in simple_files:
        tree = ast.parse(Path(path_str).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                s = node.value.lower()
                combined_literals.append(s)
                for bad in banned_jargon:
                    assert bad not in s, f"Technical jargon {bad!r} found in {path_str}: {node.value!r}"
                assert "csi" not in s.split(), f"CSI term found in {path_str}: {node.value!r}"

    joined = "\n".join(combined_literals)
    assert "no cameras" in joined and "no audio" in joined
    assert "research prototype" in joined


def test_all_simple_and_advanced_views_render_cleanly_against_fastapi(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("WIFISENSE_ADMIN_USER", "ui_admin")
    monkeypatch.setenv("WIFISENSE_ADMIN_PASSWORD", "UiAdminPass!99")
    monkeypatch.setenv("WIFISENSE_SECRET_KEY", "ui_test_secret_key_32_bytes_minimum")
    monkeypatch.setenv("WIFISENSE_TOTP_ENCRYPTION_KEY", "ui_test_totp_key_distinct_32bytes")

    ds = tmp_path / "datasets"
    ds.mkdir(parents=True, exist_ok=True)
    app = create_app(
        db_path=tmp_path / "ui.db",
        config_path="config/default_config.yaml",
        models_dir="trained_models",
        datasets_dir=ds,
        evaluation_dir="evaluation",
    )
    tc = TestClient(app)
    tok = tc.post("/auth/login", json={"username": "ui_admin", "password": "UiAdminPass!99"}).json()["access_token"]
    bridge = _TestClientBridge(tc, token=tok)

    # Empty state render pass across all 5 Simple + 9 Advanced pages (no uncaught exceptions)
    for name, fn in SIMPLE_PAGES.items():
        fn(bridge, "admin")
    for name, fn in NAV_PAGES.items():
        fn(bridge, "admin")

    # Seed a simulated replay event (raises alert + pending "Are you okay?" confirmation) and re-render
    rep = bridge.trigger_simulated_replay(seed=101, duration_seconds=45.0)
    assert len(rep["alerts_raised"]) >= 1
    ev_after = bridge.events(limit=10)["events"][0]
    assert ev_after["person_response_status"] == "pending"
    rem = compute_remaining_seconds(ev_after["person_response_deadline_utc"])
    assert rem is not None and rem > 0
    for name, fn in SIMPLE_PAGES.items():
        fn(bridge, "admin")
    for name, fn in NAV_PAGES.items():
        fn(bridge, "admin")

    # Compile-check all frontend modules
    for p in Path("frontend").rglob("*.py"):
        py_compile.compile(str(p), doraise=True)
    assert esc("<script>") == "&lt;script&gt;"
