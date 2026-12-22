"""Looking for newer versions, with what the makers publish given by the test."""
import hashlib
import json
import tomllib

import pytest
from conftest import load

fm = load('tools/formats.py')
OLD = '''# A comment

[one]
npm = "one"
version = "0.9.1"

[two]
npm = "two"
version = "1.0.0"

[three]
validator = "acme/three/old/tools/check.py"
sha256 = "0"
version = "0.3"
'''


@pytest.fixture
def published(monkeypatch, tmp_path):
    def offer(one, two, spec):
        pages = {'https://registry.npmjs.org/one/latest': json.dumps({'version': one}), 'https://registry.npmjs.org/two/latest': json.dumps({'version': two}),
                 fm.RAW + 'acme/three/new/SPEC.md': spec, fm.RAW + 'acme/three/new/tools/check.py': 'print()'}
        monkeypatch.setattr(fm, 'get', lambda url: pages[url].encode())
        monkeypatch.setattr(fm, 'head', lambda repository: {'acme/three': 'new'}[repository])
        return fm.update(str(file)), file.read_text()
    file = tmp_path / 'formats.toml'
    file.write_text(OLD)
    return offer


def test_newer_versions_are_written_down_and_the_rest_stays(published):
    news, text = published('0.10.0', '1.0.0', 'x\n**Version:** 0.4.1\n')
    assert news == ['one 0.10.0, was 0.9.1', 'three 0.4.1, was 0.3']
    assert text.startswith('# A comment\n\n[one]\n')
    assert tomllib.loads(text) == {
        'one': {'npm': 'one', 'version': '0.10.0'}, 'two': {'npm': 'two', 'version': '1.0.0'},
        'three': {'validator': 'acme/three/new/tools/check.py', 'sha256': hashlib.sha256(b'print()').hexdigest(), 'version': '0.4.1'}}


def test_nothing_changes_without_a_new_version_even_if_the_code_moved(published):
    assert published('0.9.1', '0.9.9', '**Version 0.3**') == ([], OLD)


def test_a_specification_without_a_version_is_not_guessed(published):
    with pytest.raises(fm.Failed, match='which version'):
        published('0.9.1', '1.0.0', 'Version unknown')


def test_a_version_that_is_no_number_is_refused(published):
    with pytest.raises(fm.Failed, match='not a number'):
        published('2.0.0-beta\nnews=x', '1.0.0', '**Version 0.3**')


def test_the_file_here_names_what_the_tools_need():
    with open(fm.FILE, 'rb') as f:
        entries = tomllib.load(f)
    assert list(entries) == ['openwiki', 'okf', 'ai-xf']
    for entry in entries.values():
        assert fm.number(entry) and ('validator' not in entry or len(entry['sha256']) == 64 and len(entry['validator'].split('/')[2]) == 40)


def test_an_address_that_does_not_answer_is_named(monkeypatch):
    done = type('Done', (), {'returncode': 22, 'stderr': b'404', 'stdout': ''})
    monkeypatch.setattr(fm.subprocess, 'run', lambda *a, **k: done)
    with pytest.raises(SystemExit, match='registry.npmjs.org.*404'):
        fm.main(['update'])
    with pytest.raises(SystemExit, match='formats.py update'):
        fm.main([])
