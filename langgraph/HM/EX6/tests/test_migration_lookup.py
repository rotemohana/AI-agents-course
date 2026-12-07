"""Offline checks for selecting read-only EX5 migration references."""
import pytest
from tests.test_integration import resolve_ex5_migrations


def test_resolution_priority_and_fallback(tmp_path, monkeypatch):
    root=tmp_path/'EX6'; root.mkdir()
    local=root/'EX5'/'migrations'; local.mkdir(parents=True)
    sibling=tmp_path/'EX5'/'migrations'; sibling.mkdir(parents=True)
    override=tmp_path/'custom'/'migrations'; override.mkdir(parents=True)
    monkeypatch.setenv('EX5_MIGRATIONS_DIR',str(override))
    assert resolve_ex5_migrations(root)==override.resolve()
    monkeypatch.delenv('EX5_MIGRATIONS_DIR')
    assert resolve_ex5_migrations(root)==local.resolve()
    local.rmdir()
    assert resolve_ex5_migrations(root)==sibling.resolve()
    monkeypatch.setenv('EX5_MIGRATIONS_DIR',str(tmp_path/'missing'))
    assert resolve_ex5_migrations(root)==sibling.resolve()
    sibling.rmdir()
    with pytest.raises(RuntimeError,match='EX5 migrations not found'):
        resolve_ex5_migrations(root)


def test_default_symlink_cannot_escape_to_arbitrary_directory(tmp_path, monkeypatch):
    root=tmp_path/'EX6'; (root/'EX5').mkdir(parents=True)
    other=tmp_path/'other'; other.mkdir()
    link=root/'EX5'/'migrations'
    # Simulate a local symlink that resolves outside the allowed locations.
    original_resolve = type(root).resolve
    def resolve(path, *args, **kwargs):
        if path == link: return original_resolve(other)
        return original_resolve(path, *args, **kwargs)
    monkeypatch.setattr(type(root), 'resolve', resolve)
    monkeypatch.delenv('EX5_MIGRATIONS_DIR',raising=False)
    with pytest.raises(RuntimeError,match='EX5 migrations not found'):
        resolve_ex5_migrations(root)
    monkeypatch.setenv('EX5_MIGRATIONS_DIR',str(other))
    assert resolve_ex5_migrations(root)==other.resolve()


def test_sibling_reference_must_not_resolve_elsewhere(tmp_path, monkeypatch):
    root=tmp_path/'EX6'; root.mkdir()
    sibling=tmp_path/'EX5'/'migrations'; sibling.parent.mkdir()
    other=tmp_path/'other'; other.mkdir()
    original_resolve=type(root).resolve
    def resolve(path, *args, **kwargs):
        if path == sibling: return original_resolve(other)
        return original_resolve(path, *args, **kwargs)
    monkeypatch.setattr(type(root),'resolve',resolve)
    monkeypatch.delenv('EX5_MIGRATIONS_DIR',raising=False)
    with pytest.raises(RuntimeError,match='EX5 migrations not found'):
        resolve_ex5_migrations(root)
