import os

from django.urls import reverse

from catalog.templatetags.assets import versioned_static


def test_asset_version_updates_when_file_changes(tmp_path, settings):
    settings.STATICFILES_DIRS = [tmp_path]
    asset = tmp_path / "example.css"
    asset.write_text("body {}")
    original = versioned_static(asset.name)
    assert original == versioned_static(asset.name)
    # Make the update deterministic even on filesystems with coarse timestamps.
    timestamp = asset.stat().st_mtime + 10
    os.utime(asset, (timestamp, timestamp))
    assert versioned_static(asset.name) != original


def test_pages_reference_current_assets(client):
    css = versioned_static("css/custom.css")
    editor = versioned_static("document-editor.js")
    assert "?v=" in css and "?v=" in editor
    for page in ("login", "home", "billing:invoice_create"):
        response = client.get(reverse(page))
        assert css in response.content.decode()
        if page == "billing:invoice_create":
            assert editor in response.content.decode()
