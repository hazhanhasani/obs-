"""Execute the real rollback function against a disposable Git repository."""
import subprocess
from pathlib import Path


def test_failed_upgrade_restores_original_commit(tmp_path):
    script = Path('scripts/update-release.sh').read_text()
    rollback = script[script.index('rollback(){'):script.index('trap rollback ERR')]
    def git(*args):
        return subprocess.check_output(['git', '-C', str(tmp_path), *args], text=True).strip()
    git('init', '-b', 'main')
    git('config', 'user.name', 'Test')
    git('config', 'user.email', 'test@example.invalid')
    (tmp_path / 'version').write_text('old')
    git('add', '.')
    git('commit', '-m', 'old')
    old = git('rev-parse', 'HEAD')
    (tmp_path / 'version').write_text('new')
    git('commit', '-am', 'new')
    result = subprocess.run(['bash', '-c', '''
old="$1"; old_branch=main; backup=unused
say(){ :; }; docker(){ :; }
''' + rollback + '\nrollback', 'test', old], cwd=tmp_path)
    assert result.returncode == 1
    assert git('rev-parse', 'HEAD') == old
    assert (tmp_path / 'version').read_text() == 'old'

def test_backup_heredoc_runs_real_sqlite_and_stops_before_export_on_failure(tmp_path):
    import sqlite3
    script = Path('scripts/update-release.sh').read_text()
    backup_block = script[script.index('db_staging='):script.index('chmod 600 "$backup/"*')]
    backup_block = backup_block.replace('/tmp/streamcore-update-', '$TEST_DIR/streamcore-update-')
    backup_block = backup_block.replace('source="/data/streamcore.sqlite3"', 'source=sys.argv[1] + ".source"')
    # Execute the actual Bash block and real Python/SQLite. Only the Docker CLI
    # transport is substituted; stdin is passed unchanged into the interpreter.
    wrapper = r'''
set -Eeuo pipefail
TEST_DIR="$1"
stamp=test
container=test
backup="$TEST_DIR/backup"
stop(){ echo "$*" >&2; exit 1; }
docker(){
  case "$1" in
    compose) shift 4; "$@" ;;
    cp) echo export >> "$TEST_DIR/exports"; cp "${2#*:}" "$3" ;;
    *) return 99 ;;
  esac
}
'''
    for valid in (True, False):
        case = tmp_path / ('valid' if valid else 'invalid')
        case.mkdir()
        (case / 'backup').mkdir()
        source = case / 'streamcore-update-test.sqlite3.source'
        if valid:
            with sqlite3.connect(source) as db:
                db.execute('CREATE TABLE sample (value TEXT)')
                db.execute('INSERT INTO sample VALUES (?)', ('preserved',))
        else:
            source.write_bytes(b'not a SQLite database')
        result = subprocess.run(['bash', '-c', wrapper + backup_block, 'test', str(case)],
                                capture_output=True, text=True)
        if valid:
            assert result.returncode == 0, result.stderr
            with sqlite3.connect(case / 'backup' / 'database.sqlite3') as db:
                assert db.execute('SELECT value FROM sample').fetchone() == ('preserved',)
                assert db.execute('PRAGMA integrity_check').fetchone() == ('ok',)
            assert not (case / 'streamcore-update-test.sqlite3').exists()
        else:
            assert result.returncode != 0
            assert 'Database backup failed.' in result.stderr
            assert not (case / 'exports').exists()
            assert not (case / 'backup' / 'database.sqlite3').exists()
