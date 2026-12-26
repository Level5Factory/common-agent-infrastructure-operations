"""Offload (docs/offload.md), an action for GitHub Actions: run a long command on the machine of this job, and tell an
issue or pull request how it ended, so that whoever started it hears of it without waiting or polling.

    offload.py run     runs $COMMAND with `bash -eo pipefail -c` from the repository's root; its output goes to the job's
                       log and to offload-out/output.log, and its status is the step's.  That file is the raw output, with
                       nothing hidden: it is kept as the artifact only where the input `keep` names it
    offload.py tell    writes a comment on issue or pull request $TELL: the outcome $RESULT and the run's address $RUN.
                       Its last $SHOW lines of output too, where $SHOW is more than 0: GitHub hides secrets only in the
                       job's log, so these lines are posted only where asked, each cut short, with the values of the
                       environment's tokens, keys and passwords taken out (by the names of its variables only)

It posts with GitHub's REST API and the job's own token ($GITHUB_TOKEN), so the machine needs no other tool.  The
standard library only."""
import json
import os
import re
import subprocess
import sys
import threading
import http.client
import urllib.parse

OUT = 'offload-out'
LOG = os.path.join(OUT, 'output.log')
LINE = 300                       # signs of one shown line
MOST = 50                        # lines shown at most
GRACE = 5.0                      # seconds the output is still copied after bash has ended
SECRET = re.compile(r'TOKEN|SECRET|PASSWORD|PASSWD|KEY|CREDENTIAL', re.I)


def run(command, grace=GRACE):
    """The command's status. Its output is copied line by line to the log file and to standard output, by a thread, so that
    a process the command leaves running in the background, which keeps the pipe open, cannot hold the step: once bash
    has ended, its output is copied for `grace` seconds more, and the step ends with bash's status."""
    os.makedirs(OUT, exist_ok=True)
    log = open(LOG, 'wb', buffering=0)  # unbuffered: a full disk fails at the write, and nothing waits for the close
    lock, failed = threading.Lock(), {}
    try:
        p = subprocess.Popen(['bash', '-eo', 'pipefail', '-c', command], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

        done = threading.Event()

        def copy():
            # chunks as they come, not lines: output without a newline still reaches the log while a background process
            # keeps the pipe open; once the step has ended, nothing more is written
            while not done.is_set():
                chunk = p.stdout.read1(65536)
                if not chunk:
                    return
                with lock:
                    if done.is_set():
                        return
                    for name, out in (('the log file', log), ('standard output', sys.stdout.buffer)):
                        try:                     # a full disk or a closed stream: the pipe is still drained,
                            _put(out, chunk)     # so the command never blocks on its output
                        except (OSError, ValueError) as e:
                            failed.setdefault(name, e)   # the first error of each, not one a chunk
                            if out is not log:   # what stays in its buffer must not fail the exit, and the status
                                sys.stdout = open(os.devnull, 'w')
        t = threading.Thread(target=copy, daemon=True)
        t.start()
        status = p.wait()
        t.join(grace)
        with lock:
            done.set()
    finally:
        try:
            log.close()
        except OSError as e:
            failed.setdefault('the log file', e)
    for name, error in failed.items():
        try:                            # standard error may be the stream that failed
            print('offload: %s did not keep all the output: %s' % (name, error), file=sys.stderr)
        except (OSError, ValueError):
            sys.stderr = open(os.devnull, 'w')
    return status


def _put(out, data):
    view = memoryview(data)
    while view:                         # an unbuffered file may take part of it
        n = out.write(view)
        view = view[n if n is not None else len(view):]
    out.flush()


def tail(count, env=os.environ):
    """The last `count` lines of the output, each cut short, with every secret value of the environment taken out."""
    try:
        with open(LOG, 'rb') as f:
            start = max(0, os.path.getsize(LOG) - 65536)
            f.seek(start)
            data = f.read().decode('utf-8', 'replace')
    except OSError:
        return ['(no output was kept)']
    if start:
        data = data.partition('\n')[2]          # the first line read may start inside a secret: it is left out
        if not data:
            return ['(the last line is too long to show)']
    # the whole text first, so that a value of several lines (a key, a JSON credential) is taken out whole; then each of
    # its lines alone, for output that shows only a part of it
    values = [v for k, v in env.items() if SECRET.search(k) and len(v) >= 6]
    hidden = sorted(set(values + [ln.strip() for v in values for ln in v.splitlines() if len(ln.strip()) >= 6]),
                    key=len, reverse=True)
    for v in hidden:
        data = data.replace(v, '***')
    return [line if len(line) <= LINE else line[:LINE] + ' ...' for line in data.splitlines()[-count:]]


def report(result, address, show=0, env=os.environ):
    """The text of the comment: how the run ended and where it is, and its last lines where `show` asks for them."""
    text = 'Offloaded run: %s (%s).' % (result or 'not started', address)
    if show > 0:
        lines = tail(min(show, MOST), env)
        fence = '`' * max(3, 1 + max((len(m) for m in re.findall('`+', '\n'.join(lines))), default=0))
        text += ' Its last lines:\n\n%s\n%s\n%s\n' % (fence, '\n'.join(lines), fence)
    return text


def tell(number, text, env=os.environ):
    """Posts the comment over HTTPS, and gives its address."""
    api = urllib.parse.urlsplit(env.get('GITHUB_API_URL', 'https://api.github.com'))
    if api.scheme != 'https':
        raise ValueError('the API is reached by https only, not %r' % api.scheme)
    path = '%s/repos/%s/issues/%s/comments' % (api.path.rstrip('/'), env['GITHUB_REPOSITORY'], number)
    conn = http.client.HTTPSConnection(api.netloc, timeout=60)
    try:
        conn.request('POST', path, body=json.dumps({'body': text}), headers={
            'Authorization': 'Bearer ' + env['GITHUB_TOKEN'], 'Accept': 'application/vnd.github+json',
            'Content-Type': 'application/json', 'User-Agent': 'offload'})
        answer = conn.getresponse()
        data = answer.read()
        if answer.status >= 300:
            raise RuntimeError('the comment was refused: HTTP %d' % answer.status)
        return json.loads(data)['html_url']
    finally:
        conn.close()


def settings(env):
    """TELL (a number, with or without '#', or empty) and SHOW (a number of lines), or a message that says what is wrong:
    checked before the command runs, so that a long run does not end with no comment."""
    number = env.get('TELL', '').strip().lstrip('#')
    if number and not number.isdigit():
        return 'TELL names no issue or pull request: %r' % env.get('TELL')
    show = env.get('SHOW', '0').strip() or '0'
    if not show.isdigit():
        return 'SHOW is no number of lines: %r' % show
    return number, int(show)


def main(argv, env=os.environ):
    got = settings(env)
    shown_none = settings(dict(env, SHOW='0'))
    if isinstance(got, str) and argv == ['tell'] and not isinstance(shown_none, str):
        # only SHOW is wrong: the comment still goes, with no lines, so that whoever waits for it hears
        print(got, file=sys.stderr)
        number = shown_none[0]
        if not number:
            print('TELL names no issue or pull request', file=sys.stderr)
            return 2
        text = report(env.get('RESULT', ''), env.get('RUN', ''), 0, env) + ' (SHOW was no number of lines.)'
        print(tell(number, text, env))
        return 0
    if isinstance(got, str):
        print(got, file=sys.stderr)
        return 2
    number, show = got
    if argv == ['run']:
        return run(env['COMMAND'])
    if argv == ['tell']:
        if not number:
            print('TELL names no issue or pull request', file=sys.stderr)
            return 2
        print(tell(number, report(env.get('RESULT', ''), env.get('RUN', ''), show, env), env))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
