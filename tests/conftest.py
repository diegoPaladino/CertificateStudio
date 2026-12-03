"""Keep UI defaults away from the operator's persistent workspace."""
import shutil

import pytest

from certificate_studio.editor import ROOT


@pytest.fixture(autouse=True)
def isolated_ui_workspace(tmp_path, monkeypatch):
    # from_file executes ui.py again and imports editor.ROOT; from_string uses
    # the cached ui module. Patch both entry points, allowing explicit fixtures
    # to override them with their own synthetic workspaces.
    from certificate_studio import editor, ui

    root = tmp_path / 'ui-workspace'
    for relative in ('templates/early_childhood.json', 'examples/demo_data.json'):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
    monkeypatch.setattr(editor, 'ROOT', root)
    monkeypatch.setattr(ui, 'ROOT', root)
    return root
