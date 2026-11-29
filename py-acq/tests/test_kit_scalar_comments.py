"""Desired bounded kit grammar, independent of the historical Bash parser."""

import pytest

from acq_py import kit_msb, kit_sbx, kits, kitspec, msb, sbx


HEADER = 'schemaVersion: "hybrid/v1" # schema\nkind: mixin # kind\nname: scalar-kit # name\n'


def test_comments_in_top_fields_and_command_metadata_are_not_data():
    spec = kitspec.parse_spec((HEADER + '''displayName: My kit  # comment
description: "quoted # description" # comment
commands:
  - phase: startup # comment
    user: "1000" # comment
    background: true # comment
    command: # comment
      - git # comment
      - 'status' # comment
''').encode())
    assert [spec.field(k) for k in ('schemaVersion', 'kind', 'name', 'displayName', 'description')] == [
        'hybrid/v1', 'mixin', 'scalar-kit', 'My kit', 'quoted # description',
    ]
    assert spec.commands == (kitspec.Command('startup', '1000', True, ('git', 'status')),)
    assert spec.all_warnings() == []


@pytest.mark.parametrize(('value', 'expected'), [
    ('"a#b"', 'a#b'), ("'x #y'", 'x #y'),
    ('https://example.gov/#frag', 'https://example.gov/#frag'),
    ('plain # comment', 'plain'), ('plain\t# comment', 'plain'),
    ('"x # y" # comment', 'x # y'), ("'it''s # literal' # comment", "it''s # literal"),
    (r'"escaped \" # literal" # comment', r'escaped \" # literal'),
    (r'"even \\" # comment', 'even \\\\'),
    ('plain"quote # comment', 'plain"quote'),
    ('"[literal, argv]" # comment', '[literal, argv]'),
    ('"# literal"#adjacent', '"# literal"#adjacent'),
    ('# only comment', ''), ('"" # empty', ''), ('"héllo # ü" # comment', 'héllo # ü'),
])
def test_hashes_and_comments_have_same_scalar_meaning(value, expected):
    spec = kitspec.parse_spec((f'displayName: {value}\nenvironment:\n  VALUE: {value}\n'
                              f'commands:\n  - phase: startup\n    command:\n      - {value}\n').encode())
    assert spec.field('displayName') == (expected or None)
    assert spec.env == (kitspec.EnvVar('VALUE', expected),)
    assert spec.commands[0].argv == (expected,)


def test_block_bodies_preserve_hashes_and_quotes_with_commented_indicators():
    spec = kitspec.parse_spec(b'''description: | # header comment
  literal # text
  "quotes # text"
commands:
  - phase: startup # comment
    command:
      - sh
      - -c
      - | # header comment
        # shell comment
        echo "# literal" # shell comment
        command: [body, not, argv]
environment:
  OMIT: | # unsupported block
    BODY: # not an env entry
  NEXT: ok # comment
''')
    assert spec.field('description') == 'literal # text "quotes # text"'
    assert spec.commands[0].argv == ('sh', '-c', '# shell comment\necho "# literal" # shell comment\ncommand: [body, not, argv]')
    assert spec.env == (kitspec.EnvVar('NEXT', 'ok'),)
    assert len(spec.all_warnings()) == 1


def test_validation_uses_the_same_commented_top_fields(tmp_path):
    (tmp_path / 'spec.yaml').write_text(HEADER)
    assert kits.validate_kit(str(tmp_path)) == {'valid': True, 'findings': []}


@pytest.mark.parametrize('flow', ['[git, status]', '[] # empty', '[\n      git,\n      status\n    ]',
                                '{argv: git}', '\n      [git, status]'])
def test_flow_argv_is_explicitly_rejected_by_parser_and_validation(tmp_path, flow):
    raw = (HEADER + f'commands:\n  - phase: startup\n    command: {flow}\n').encode()
    with pytest.raises(kitspec.KitSpecError, match='flow.*block list'):
        kitspec.parse_spec(raw)
    (tmp_path / 'spec.yaml').write_bytes(raw)
    result = kits.validate_kit(str(tmp_path))
    assert result['valid'] is False
    assert result['findings'][0]['code'] == 'kit_command_flow_unsupported'
    assert 'block list' in result['findings'][0]['remediation']


@pytest.mark.parametrize('backend', ['msb', 'sbx'])
def test_application_selection_refuses_flow_argv_before_backend_calls(tmp_path, monkeypatch, backend):
    root = tmp_path / 'flow-kit'
    root.mkdir()
    (root / 'spec.yaml').write_text(HEADER + 'commands:\n  - phase: startup\n    command: [git, status]\n')
    monkeypatch.setenv('ACQ_STATE_DIR', str(tmp_path / 'state'))
    monkeypatch.setenv('MSB_HOME', str(tmp_path / 'msb'))
    monkeypatch.setenv('ACQ_SBX_HOME', str(tmp_path / 'sbx'))
    adapter, native = (kit_msb, msb) if backend == 'msb' else (kit_sbx, sbx)
    def unexpected(*args, **kwargs):
        pytest.fail('invalid argv reached the backend')
    monkeypatch.setattr(native, '_run', unexpected)
    selection = kitspec.KitSelection((kitspec.SelectedKit(str(root), 'cli', None),), 0, 0, None)
    with pytest.raises(native.MsbError if backend == 'msb' else native.SbxError, match='flow.*block list'):
        adapter.resolve(selection)


def test_preserved_scalars_reach_msb_execution_and_sbx_translation(monkeypatch):
    spec = kitspec.parse_spec((HEADER + '''displayName: "kit # label" # comment
environment:
  VALUE: 'x #y' # comment
  URL: https://example.gov/#frag # comment
commands:
  - phase: startup # comment
    user: "1000" # comment
    command:
      - echo # comment
      - "a #b" # comment
      - https://example.gov/#frag # comment
''').encode())
    kit = kit_msb.Kit('scalar-kit', 'cli', spec)
    env = kit_msb.merge_env([kit])
    assert 'VALUE=x #y' in env
    assert 'URL=https://example.gov/#frag' in env
    calls = []
    monkeypatch.setattr(msb, 'kit_exec', lambda name, flags, argv: calls.append((name, flags, argv)) or True)
    assert kit_msb.run_command('synthetic', spec.commands[0], env, {}, force=False)
    assert len(calls) == 1
    assert calls[0][2] == ['echo', 'a #b', 'https://example.gov/#frag']
    assert 'VALUE=x #y' in calls[0][1]
    rendered = kit_sbx.render_spec(spec)
    assert "displayName: 'kit # label'" in rendered
    assert "VALUE: 'x #y'" in rendered
    assert "URL: 'https://example.gov/#frag'" in rendered
    assert "'a #b'" in rendered


@pytest.mark.parametrize('item', ['[git, status]', '{argv: git}'])
def test_flow_collection_argv_items_are_also_refused(item):
    with pytest.raises(kitspec.KitSpecError, match='flow.*block list'):
        kitspec.parse_spec(f'commands:\n  - phase: startup\n    command:\n      - {item}\n'.encode())


def test_flow_like_block_body_and_quoted_scalar_argv_are_not_rejected():
    spec = kitspec.parse_spec(b'''commands:
  - phase: startup
    command:
      - "[git, status]" # literal argument
      - '{argv: git}' # literal argument
      - |
        [git, status] # literal body
''')
    assert spec.commands[0].argv == ('[git, status]', '{argv: git}', '[git, status] # literal body')


def test_crlf_scalar_comments_preserve_quoted_whitespace():
    spec = kitspec.parse_spec(b'displayName: " label # text " # c\r\n'
                             b'environment:\r\n  VALUE: " x # y " # c\r\n'
                             b'commands:\r\n  - phase: "startup" # c\r\n'
                             b'    user: \'1000\' # c\r\n    command:\r\n      - " x # y " # c\r\n')
    assert spec.field('displayName') == ' label # text '
    assert spec.env == (kitspec.EnvVar('VALUE', ' x # y '),)
    assert spec.commands == (kitspec.Command('startup', '1000', False, (' x # y ',)),)
