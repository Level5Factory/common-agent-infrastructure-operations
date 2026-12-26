"""The offload workflow and the setup script of a runner (docs/offload.md), read and run without touching the machine."""
import json
import os
import re
import subprocess

import pytest

from conftest import ROOT, load

offload = load('actions/offload/offload.py')

SETUP = ROOT + '/tools/runner_setup.sh'
FLOW = ROOT + '/examples/offload.yml'
ACTION = ROOT + '/actions/offload/action.yml'


def text(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def test_the_setup_script_is_bash_that_reads():
    assert subprocess.run(['bash', '-n', SETUP]).returncode == 0


def test_the_setup_script_refuses_what_it_does_not_know_before_it_changes_anything():
    r = subprocess.run(['bash', SETUP, '--colour', 'red'], capture_output=True, text=True)
    assert r.returncode == 2 and 'unknown argument: --colour' in r.stderr
    r = subprocess.run(['bash', SETUP, '--help'], capture_output=True, text=True)
    assert r.returncode == 0 and 'sudo bash runner_setup.sh' in r.stdout and 'set -euo' not in r.stdout


def test_the_setup_script_never_takes_a_token():
    s = text(SETUP)
    assert '--token' not in s and not re.search(r'\$\{?\w*TOKEN', s)
    assert 'sha256sum -c' in s and re.search(r'RUNNER_VERSION=\d+\.\d+\.\d+', s) and 'releases/latest' not in s
    assert re.search(r'UV_VERSION=\d', s)                              # what it installs, it installs at a fixed version
    assert 'useradd' in s and 'sudoers' not in s                  # jobs run as a user without sudo


def test_the_workflow_starts_only_by_hand_and_on_either_machine():
    s = text(FLOW)
    on = s[s.index('\non:'):s.index('\npermissions:')]
    assert 'workflow_dispatch:' in on and not re.search(r'\n  (push|pull_request\w*|schedule|issues|issue_comment):', on)
    assert "fromJSON('[\"self-hosted\", \"linux\", \"offload\"]')" in s and "'ubuntu-latest'" in s


def test_the_action_keeps_its_outputs_and_tells_even_when_the_command_fails():
    s = text(ACTION)
    keep = s[s.index('- name: Keep the outputs'):s.index('- name: Tell')]
    tell = s[s.index('- name: Tell'):]
    assert "if: always() && inputs.keep != ''" in keep and 'upload-artifact@' in keep
    assert re.search(r"\n  keep:\n    description: [^\n]*\n    default: ''\n", s)       # the raw log is kept only where asked
    assert 'if: always()' in tell and '"$SCRIPT" tell' in tell


def test_the_command_runs_its_output_is_kept_and_its_failure_is_the_steps(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert offload.run('echo done') == 0
    assert offload.run('echo half; exit 3') == 3
    assert (tmp_path / 'offload-out' / 'output.log').read_text() == 'half\n'
    assert offload.run('false\necho after') == 1                     # a failed line ends it, as GitHub's own bash does
    assert offload.run('false | cat') == 1                            # and so does a failed command in a pipe
    assert capsys.readouterr().out == 'done\nhalf\n'


def test_the_report_shows_no_output_unless_asked(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert offload.report('', 'https://example.org/run/1') == 'Offloaded run: not started (https://example.org/run/1).'
    offload.run('seq 1 9')
    assert '9' not in offload.report('success', 'x')
    said = offload.report('failure', 'https://example.org/run/1', show=5, env={})
    assert said.startswith('Offloaded run: failure (https://example.org/run/1)') and '\n5\n6\n7\n8\n9\n' in said and '\n4\n' not in said


def test_shown_lines_hide_secrets_are_cut_short_and_keep_their_fence(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    offload.run("echo value=planted-sample-value; printf 'x%.0s' $(seq 1 400); echo; echo '````'")
    said = offload.report('failure', 'x', show=3, env={'SAMPLE_PASSWORD': 'planted-sample-value', 'HOME': '/root'})
    assert 'planted-sample-value' not in said and 'value=***' in said and 'x' * 300 + ' ...' in said and 'x' * 301 not in said
    assert '\n`````\n' in said                                        # a fence longer than any run of backticks inside


def test_tell_posts_one_comment_by_the_api(monkeypatch):
    sent = []

    class Connection:
        def __init__(self, host, timeout):
            sent.append(host)

        def request(self, method, path, body, headers):
            sent.append((method, path, headers['Authorization'].split()[0], json.loads(body)))

        def getresponse(self):
            class Answer:
                status = 201

                def read(self):
                    return b'{"html_url": "https://example.org/c/1"}'
            return Answer()

        def close(self):
            sent.append('closed')

    monkeypatch.setattr(offload.http.client, 'HTTPSConnection', Connection)
    env = {'GITHUB_API_URL': 'https://api.example.org', 'GITHUB_REPOSITORY': 'example/app', 'GITHUB_TOKEN': 'abc',
           'TELL': '7', 'RESULT': 'success', 'RUN': 'https://example.org/run/1'}
    assert offload.main(['tell'], env) == 0
    assert sent == ['api.example.org', ('POST', '/repos/example/app/issues/7/comments', 'Bearer',
                                        {'body': 'Offloaded run: success (https://example.org/run/1).'}), 'closed']
    try:
        offload.tell('7', 'x', dict(env, GITHUB_API_URL='http://api.example.org'))
    except ValueError as e:
        assert 'https only' in str(e)
    else:
        raise AssertionError('an API over plain http was used')


def test_tell_needs_numbers(capsys, monkeypatch):
    monkeypatch.setattr(offload, 'tell', lambda number, text, env: 'https://x/1')
    assert offload.main(['tell'], {'TELL': 'all of them'}) == 2 and 'names no issue' in capsys.readouterr().err
    assert offload.main(['tell'], {'TELL': '7', 'SHOW': 'many'}) == 0 and 'no number of lines' in capsys.readouterr().err


def test_a_secret_of_several_lines_is_taken_out_whole_and_line_by_line(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    value = 'BEGIN-planted-sample\nfirst-planted-line\nlast-planted-line'
    offload.run("printf 'BEGIN-planted-sample\\nfirst-planted-line\\nlast-planted-line\\n'; echo only last-planted-line")
    said = offload.report('failure', 'x', show=10, env={'SAMPLE_PRIVATE_KEY': value})
    assert 'planted' not in said and said.count('***') == 2, said


def test_a_process_left_running_does_not_hold_the_step(tmp_path, monkeypatch):
    import time
    monkeypatch.chdir(tmp_path)
    t = time.monotonic()
    assert offload.run('sleep 30 & echo started; exit 4', grace=0.5) == 4
    assert time.monotonic() - t < 10
    assert (tmp_path / 'offload-out' / 'output.log').read_text() == 'started\n'


def test_the_workflow_lets_its_caller_keep_outputs_and_show_lines():
    s = text(FLOW)
    on = s[s.index('\non:'):s.index('\npermissions:')]
    assert '\n      keep:\n' in on and '\n      show:\n' in on
    assert 'keep: ${{ inputs.keep }}' in s and 'show: ${{ inputs.show }}' in s


def test_the_setup_script_runs_as_root_nothing_that_the_jobs_user_can_change():
    s = text(SETUP)
    assert '"$R/bin/installdependencies.sh"' not in s and '"$tmp/root/bin/installdependencies.sh"' in s
    assert 'sudo -u runner -H tar -xzf' in s and 'chown -R runner' not in s     # root writes nothing in the runner's folder
    assert 'sudo -u runner -H mkdir -p "$R"' in s and 'install -d' not in s     # nor makes it, through a link a job left
    assert '/home/runner/.tools' not in s and 'UV_PYTHON_INSTALL_DIR=/opt/offload-python' in s
    assert 'is the system\'s own; left as it is' in s                          # the system's Python is never shadowed


def test_the_command_runs_through_main_and_a_wrong_tell_stops_it_before_it_starts(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert offload.main(['run'], {'COMMAND': 'echo hi; exit 5', 'TELL': '#12', 'SHOW': '3'}) == 5
    assert (tmp_path / 'offload-out' / 'output.log').read_text() == 'hi\n'
    assert offload.main(['run'], {'COMMAND': 'echo again > again.txt', 'TELL': 'twelve'}) == 2
    assert 'names no issue' in capsys.readouterr().err and not (tmp_path / 'again.txt').exists()
    assert offload.main(['run'], {'COMMAND': 'true', 'TELL': ''}) == 0                 # no issue to tell is fine


def test_the_setup_scripts_ssh_ports_survive_a_failing_sshd_and_skip_the_loopback(tmp_path):
    import subprocess
    s = text(SETUP)
    block = s[s.index('ssh_ports=""'):s.index('if [ -n "$ssh_ports" ]')]
    bins = tmp_path / 'bin'
    bins.mkdir()
    for name, body in {'systemctl': 'case "$*" in *"is-active --quiet ssh.socket"*) exit 1;; *"is-active --quiet ssh"*) exit 0;; esac; exit 1',
                       'sshd': 'echo "Missing privilege separation directory" >&2; exit 255',
                       'mkdir': 'exit 0',
                       'ss': 'echo "LISTEN 0 128 0.0.0.0:2222 0.0.0.0:* users:((\\"sshd\\"))"; '
                             'echo "LISTEN 0 128 127.0.0.1:6010 0.0.0.0:* users:((\\"sshd\\"))"'}.items():
        (bins / name).write_text('#!/bin/bash\n' + body + '\n')
        (bins / name).chmod(0o755)
    run = subprocess.run(['bash', '-c', 'set -euo pipefail\n' + block + 'echo "ports=$ssh_ports"'], capture_output=True, text=True,
                         env={'PATH': '%s:/usr/bin:/bin' % bins})
    assert run.returncode == 0 and run.stdout.strip() == 'ports=2222', (run.stdout, run.stderr)


def test_the_setup_script_keeps_the_offload_label_and_takes_pythons_as_x_y():
    s = text(SETUP)
    assert 'LABELS=(offload "${LABELS[@]}")' in s and "^3\\.[0-9]+$" in s


def test_output_without_a_newline_beside_a_background_process_is_kept(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert offload.run("sleep 30 & printf 'result: 42'", grace=1.0) == 0
    assert (tmp_path / 'offload-out' / 'output.log').read_text() == 'result: 42'


def test_the_ports_come_from_ssh_socket_where_it_listens(tmp_path):
    s = text(SETUP)
    block = s[s.index('ssh_ports=""'):s.index('if [ -n "$ssh_ports" ]')]
    bins = tmp_path / 'bin'
    bins.mkdir()
    for name, body in {'systemctl': 'case "$*" in *"is-active --quiet ssh.socket"*) exit 0;; *"show -p Listen"*) '
                                    'echo "[::]:2200 0.0.0.0:2200";; esac; exit 0',
                       'sshd': 'exit 255', 'ss': 'exit 0'}.items():
        (bins / name).write_text('#!/bin/bash\n' + body + '\n')
        (bins / name).chmod(0o755)
    run = subprocess.run(['bash', '-c', 'set -euo pipefail\n' + block + 'echo "ports=$ssh_ports"'], capture_output=True, text=True,
                         env={'PATH': '%s:/usr/bin:/bin' % bins})
    assert run.returncode == 0 and run.stdout.strip() == 'ports=2200', (run.stdout, run.stderr)


def test_at_most_fifty_lines_are_shown_and_a_secret_cut_by_the_window_is_left_out(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    offload.run('seq 1 200')
    said = offload.report('success', 'x', show=500, env={})
    assert '\n151\n' in said and '\n150\n' not in said and '\n200\n' in said
    os.makedirs('offload-out', exist_ok=True)
    secret = 'planted-sample-secret-value'
    with open(offload.LOG, 'w') as f:                  # the 64 KiB window starts at the secret's tenth sign
        f.write(secret + '\n' + 'y' * (65536 + 10 - len(secret) - 1 - 6) + '\nlast\n')
    assert os.path.getsize(offload.LOG) - 65536 == 10
    shown = offload.tail(5, {'SAMPLE_TOKEN': 'unrelated-value'})
    assert not any('secret-value' in line for line in shown) and shown[-1] == 'last'


def test_a_last_line_too_long_for_the_window_is_said_not_shown_empty(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    os.makedirs('offload-out', exist_ok=True)
    with open(offload.LOG, 'w') as f:
        f.write('z' * 70000)
    assert offload.tail(5, {}) == ['(the last line is too long to show)']


def test_a_wrong_show_still_posts_the_result_without_lines(monkeypatch, capsys):
    posted = []
    monkeypatch.setattr(offload, 'tell', lambda number, text, env: posted.append((number, text)) or 'https://x/1')
    assert offload.main(['tell'], {'TELL': '12', 'SHOW': 'ten', 'RESULT': 'failure', 'RUN': 'https://x/run'}) == 0
    assert posted == [('12', 'Offloaded run: failure (https://x/run). (SHOW was no number of lines.)')]
    assert offload.main(['tell'], {'TELL': 'twelve', 'SHOW': 'ten'}) == 2 and posted[1:] == []
    capsys.readouterr()
    assert offload.main(['tell'], {'TELL': '', 'SHOW': 'ten'}) == 2 and posted[1:] == []
    err = capsys.readouterr().err
    assert err.count('SHOW is no number of lines') == 1 and 'TELL names no issue or pull request' in err


def test_the_command_s_status_stands_when_the_log_cannot_be_written_or_closed(tmp_path, monkeypatch, capsys):
    import signal
    monkeypatch.chdir(tmp_path)
    real = open

    class Full:                                         # a full disk: the writes fail, and so does the close
        def __init__(self, f):
            self.f = f

        def write(self, b):
            raise OSError(28, 'No space left on device')

        def flush(self):
            raise OSError(28, 'No space left on device')

        def close(self):
            self.f.close()
            raise OSError(28, 'No space left on device')
    monkeypatch.setattr('builtins.open', lambda path, mode='r', *a, **k: Full(real(path, mode, *a, **k))
                        if str(path).endswith('output.log') and 'w' in mode else real(path, mode, *a, **k))
    before = signal.signal(signal.SIGALRM, lambda *a: pytest.fail('the copy held the step'))
    signal.alarm(30)
    try:
        assert offload.run('head -c 300000 /dev/zero; exit 3', grace=1.0) == 3      # more than a pipe holds
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)
    assert 'the log file did not keep all the output' in capsys.readouterr().err


def test_after_standard_output_fails_it_is_let_go_so_its_buffer_cannot_change_the_status(tmp_path, monkeypatch):
    import io
    import sys
    monkeypatch.chdir(tmp_path)

    class Broken(io.RawIOBase):                       # a reader that has gone, as after `| head -c 1`
        def writable(self):
            return True

        def write(self, b):
            raise BrokenPipeError(32, 'Broken pipe')
    gone = io.TextIOWrapper(io.BufferedWriter(Broken(), buffer_size=16))
    monkeypatch.setattr(sys, 'stdout', gone)
    assert offload.run('seq 1 1000; exit 3', grace=1.0) == 3
    assert sys.stdout is not gone                      # Python flushes sys.stdout at exit, and would fail on it
    also = io.TextIOWrapper(io.BufferedWriter(Broken(), buffer_size=16), write_through=True)
    monkeypatch.setattr(sys, 'stdout', gone)
    monkeypatch.setattr(sys, 'stderr', also)            # as with `2>&1 | head`: the message has nowhere to go
    assert offload.run('seq 1 1000; exit 4', grace=1.0) == 4
    assert sys.stderr is not also
    assert (tmp_path / 'offload-out' / 'output.log').read_text().endswith('1000\n')
