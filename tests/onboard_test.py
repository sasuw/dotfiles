#!/usr/bin/env python3
"""Exercise the onboarding stage scripts against disposable fixtures.

Every run gets its own HOME, XDG directories and Git configuration inside the
fixture. envmaker and the Stow probe are replaced by small fakes that replay
output captured from the real programs (tests/fixtures/onboard/current, with
PROVENANCE.md and the capture script), so the suite needs no Stow, no network
and no real envmaker. The scripts' own logic runs for real: option handling,
questions, summaries, the registry file, Git in the personal repository, and
the refusals. mark_personal_includes.sh has its own cases in
tests/explicit_destinations_test.py.

RealEnvmakerTests run the same entry points against a real envmaker checkout and
Stow 2.4.1 in a disposable HOME. They need ONBOARD_REAL_ENVMAKER=DIR and
/opt/stow-2.4.1, and are skipped otherwise.
"""

import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
ONBOARD = next((p for p in (ROOT / 'export/public/onboard', ROOT / 'onboard') if p.is_dir()),
               ROOT / 'onboard')
FIXTURES = ROOT / 'tests/fixtures/onboard/current'
PIN_ASSIGNMENT = re.compile(r'^readonly ENVMAKER_REV=([0-9a-f]{40})$', re.MULTILINE)
STAGES = ['01_check_requirements.sh', '02_install_stow.sh', '03_preview.sh', '04_apply.sh',
          '05_add_personal.sh', 'mark_personal_includes.sh', 'onboard.sh']
# Adjacent literals preserve the registry field while avoiding a bare-name export collision.
LOCATION_FIELD = 'check' 'out'

FAKE_ENVMAKER = r'''#!/usr/bin/env bash
# A stand-in for envmaker.sh that replays captured output. The test picks the
# plan to serve ($FAKE_STATE/plan) and what envmaker recorded ($FAKE_STATE/ls).
set -eu
state=${FAKE_STATE:?}
fixtures=${FAKE_FIXTURES:?}
root=${FAKE_ROOT:?}
printf '%s\n' "$*" >>"$state/calls"
dry=0
json=0
source_arg=''
while [ $# -gt 0 ]; do
  case $1 in
    --[j]son) echo 'unknown option: --json' >&2; exit 2 ;;
    --source) source_arg=$2; shift 2 ;;
    --dry-run) dry=1; shift ;;
    -*) shift ;;
    *) break ;;
  esac
done
function_name=${1:-}
[ $# -eq 0 ] || shift
if [ "${FAKE_REQUIRE_JSON:-0}" = 1 ] && [ "$json" != 1 ]; then
  echo 'text output requires --json' >&2
  exit 2
fi
serve() { sed "s#@ROOT@#$root#g" -- "$fixtures/$1"; }
fail_with() { # fail_with CAPTURE: its stderr and exit status
  serve "$1.stderr" >&2
  exit "$(cat "$fixtures/$1.rc")"
}
named_rc() { # named_rc CAPTURE: the captured exit status; 0 when there is no capture
  if [ -f "$fixtures/$1.rc" ]; then cat "$fixtures/$1.rc"; else printf 0; fi
}
named() { # named FILE DEFAULT
  if [ -f "$state/$1" ]; then cat "$state/$1"; else printf '%s' "$2"; fi
}
plan_name=$(named plan first)
ls_name=$(named ls initial)
case $function_name in
  plan)
    [ -z "${FAKE_PLAN_FAIL:-}" ] || { echo 'Dotfile parts directory not found' >&2; exit 1; }
    serve "plan.$plan_name.json"
    ;;
  ls)
    serve "ls.$ls_name.json"
    ;;
  execstow)
    if [ "$dry" = 1 ]; then
      [ "${FAKE_REJECT:-}" != dry ] || fail_with reject.dry_run
      [ "$(named_rc "dry_run.$plan_name")" = 0 ] || fail_with "dry_run.$plan_name"
      [ -z "${FAKE_DRY_FAIL:-}" ] || { echo 'dry run refused' >&2; exit 1; }
      serve dry_run.first.json
    else
      [ -z "${FAKE_REJECT:-}" ] || fail_with reject.apply
      [ "$(named_rc "apply.$plan_name")" = 0 ] || fail_with "apply.$plan_name"
      if [ -n "${FAKE_APPLY_STALE:-}" ]; then serve apply.first.json; exit 0; fi
      if [ "$ls_name" = "$plan_name" ]; then
        serve apply.noop.json
      else
        printf '%s' "$plan_name" >"$state/ls"
        serve "apply.$plan_name.json"
      fi
    fi
    ;;
  init)
    [ -z "$source_arg" ] || { echo 'init PATH does not accept --source' >&2; exit 1; }
    git init -q -b main "$1"
    serve init.stdout
    ;;
  listdirs)
    config=${XDG_CONFIG_HOME:-$HOME/.config}/envmaker/config
    if [ -f "$config" ]; then cp -- "$config" "$state/listdirs.config.$$"; fi
    [ -z "${FAKE_LISTDIRS_REJECT:-}" ] || fail_with "listdirs.$FAKE_LISTDIRS_REJECT"
    serve listdirs.ok.txt
    ;;
  *) echo "fake envmaker: unsupported $function_name" >&2; exit 2 ;;
esac
'''

FAKE_PROBE = r'''#!/usr/bin/perl
# Replays the captured stow_probe.pl: success for the version the fake Stow
# names, the captured mismatch otherwise.
my ($exe, $version) = @ARGV;
my $dir = $ENV{FAKE_FIXTURES};
sub slurp { open(my $fh, '<', $_[0]) or die "cannot read $_[0]"; local $/; my $s = <$fh>; $s }
open(my $in, '<', $exe) or do { print STDERR "Cannot load $exe\n"; exit 2 };
local $/;
my $text = <$in>;
if ($text =~ /^# version \Q$version\E$/m) {
  print slurp("$dir/probe.ok.json");
  exit 0 + slurp("$dir/probe.ok.rc");
}
print STDERR slurp("$dir/probe.mismatch.stderr");
exit 0 + slurp("$dir/probe.mismatch.rc");
'''

TOOLS = ('bash env dirname basename head tail sed cut tr mktemp grep mkdir rm cat ln mv cp wc id '
         'date sort uniq tar make curl git zsh perl hostname find readlink xargs realpath jq '
         'cmp ls true false').split()


class EnvmakerPinTests(unittest.TestCase):
    def assert_readme_pin(self, readme, revision):
        links = re.findall(r'https://github\.com/sasuw/envmaker/blob/([^/\s)]+)/', readme)
        self.assertEqual(links, [revision] * 3)
        assignments = re.findall(r'^ENVMAKER_REV=([0-9a-f]{40})$', readme, re.MULTILINE)
        self.assertEqual(assignments, [revision])
        checkouts = [shlex.split(line) for line in readme.splitlines()
                     if line.lstrip().startswith('git -C "$HOME/envmaker" checkout ')]
        self.assertEqual(checkouts, [['git', '-C', '$HOME/envmaker', 'checkout',
                                      '--quiet', '--detach', '$ENVMAKER_REV', '&&']])

    def test_readme_uses_the_onboarding_pin(self):
        revisions = PIN_ASSIGNMENT.findall((ONBOARD / 'lib/onboard_lib.sh').read_text())
        self.assertEqual(len(revisions), 1)
        revision = revisions[0]
        readme = (ONBOARD.parent / 'README.md').read_text()
        self.assert_readme_pin(readme, revision)
        other = '0' * 40
        for token, replacement in ((f'/blob/{revision}/', f'/blob/{other}/'),
                                   (f'ENVMAKER_REV={revision}', f'ENVMAKER_REV={other}'),
                                   ('"$ENVMAKER_REV"', f'"{other}"')):
            with self.subTest(token=token), self.assertRaises(AssertionError):
                self.assert_readme_pin(readme.replace(token, replacement, 1), revision)


class OnboardTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='dotfiles-onboard-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.root)
        self.home = self.root / 'home'
        self.state = self.root / 'fake-state'
        self.envmaker = self.root / 'envmaker'
        self.opt = self.root / 'opt'
        for directory in (self.home, self.state, self.envmaker / 'bin', self.opt):
            directory.mkdir(parents=True)
        self.write(self.envmaker / 'envmaker.sh', FAKE_ENVMAKER, 0o755)
        self.write(self.envmaker / 'bin/stow_probe.pl', FAKE_PROBE, 0o755)
        self.xdg_config = self.home / '.config'
        self.registry = self.xdg_config / 'envmaker/config'
        self.generic = self.home / 'dotfiles'
        self.stow_root = self.opt / 'stow-2.4.1'
        self.env = {
            'PATH': os.environ.get('PATH', '/usr/bin:/bin'),
            'TMPDIR': str(self.root),
            'LC_ALL': 'C',
            'HOME': str(self.home), 'ZDOTDIR': str(self.home),
            'XDG_CONFIG_HOME': str(self.xdg_config),
            'XDG_STATE_HOME': str(self.home / '.local/state'),
            'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_AUTHOR_NAME': 'Test', 'GIT_COMMITTER_NAME': 'Test',
            'GIT_AUTHOR_EMAIL': 'test@example.invalid',
            'GIT_COMMITTER_EMAIL': 'test@example.invalid',
            'ENVMAKER_DIR': str(self.envmaker),
            'ONBOARD_STOW_ROOT': str(self.stow_root),
            'FAKE_STATE': str(self.state),
            'FAKE_FIXTURES': str(FIXTURES),
            'FAKE_ROOT': str(self.root),
        }
        self.git(self.envmaker, '-c', 'init.defaultBranch=main', 'init', '-q')
        self.git(self.envmaker, 'add', '.')
        self.git(self.envmaker, 'commit', '-qm', 'Fixture envmaker')
        self.envmaker_rev = self.git(self.envmaker, 'rev-parse', 'HEAD').strip()
        self.make_generic(self.generic)

    # -- fixtures ---------------------------------------------------------

    @staticmethod
    def write(path, text, mode=0o644):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(mode)

    def make_generic(self, repo):
        """A tiny generic checkout that carries the onboarding scripts."""
        shutil.copytree(ONBOARD, repo / 'onboard')
        lib = repo / 'onboard/lib/onboard_lib.sh'
        # Pin the disposable copy to the synthetic Git commit. The real-program
        # cases and README checks use the shipped pin without substitutions.
        lib_contents, replacements = PIN_ASSIGNMENT.subn(
            f'readonly ENVMAKER_REV={self.envmaker_rev}', lib.read_text())
        self.assertEqual(replacements, 1)
        lib.write_text(lib_contents)
        self.write(repo / 'common/zsh/.zshrc', '# zshrc\n')
        self.write(repo / 'parts/.gitkeep', '')

    def install_stow(self, version='2.4.1'):
        self.write(self.stow_root / 'bin/stow', f'#!/usr/bin/env perl\n# version {version}\n',
                   0o755)

    def tool_dir(self, *without):
        """A directory holding symlinks to the tools the scripts use, minus WITHOUT."""
        directory = self.root / 'tools'
        directory.mkdir(exist_ok=True)
        for name in TOOLS:
            found = shutil.which(name)
            link = directory / name
            if found and name not in without and not link.exists():
                link.symlink_to(found)
        return directory

    def run_script(self, name, *args, env=None, tools=None, base=None):
        environment = dict(self.env, **(env or {}))
        if tools is not None:
            environment['PATH'] = str(tools)
        script = (base or self.generic) / 'onboard' / name
        bash = shutil.which('bash')
        return subprocess.run([bash, str(script), *args], env=environment, cwd=self.home,
                              stdin=subprocess.DEVNULL, text=True, capture_output=True,
                              timeout=120)

    def ok(self, name, *args, **kwargs):
        result = self.run_script(name, *args, **kwargs)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def fails(self, name, *args, **kwargs):
        result = self.run_script(name, *args, **kwargs)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def calls(self):
        path = self.state / 'calls'
        return path.read_text().splitlines() if path.exists() else []

    def register(self, *lines):
        self.write(self.registry, '\n'.join(lines) + '\n')

    def scenario(self, plan=None, ls=None):
        """Choose the captured plan envmaker serves and the state it recorded."""
        if plan is not None:
            (self.state / 'plan').write_text(plan)
        if ls is not None:
            (self.state / 'ls').write_text(ls)

    def recorded(self):
        path = self.state / 'ls'
        return path.read_text() if path.exists() else 'initial'

    def git(self, repo, *args):
        return subprocess.run(['git', '-C', str(repo), *args], env=self.env, text=True,
                              capture_output=True, check=True).stdout

    # -- every script -----------------------------------------------------

    def test_every_script_has_help_and_rejects_unknown_options(self):
        for name in STAGES:
            with self.subTest(script=name):
                self.assertTrue(os.access(ONBOARD / name, os.X_OK), 'executable')
                result = self.ok(name, '--help')
                self.assertIn('Usage:', result.stdout)
                result = self.fails(name, '--no-such-option')
                self.assertEqual(result.returncode, 2)
                self.assertIn('unknown option', result.stderr)

    def test_scripts_parse(self):
        for name in (*STAGES, 'lib/onboard_lib.sh'):
            with self.subTest(script=name):
                subprocess.run(['bash', '-n', str(ONBOARD / name)], check=True)
        with self.subTest(case='fresh install: dry run defers later stages'):
            self.fresh_dry_run_defers_before_later_stage_probes()

    # -- stage 1 ----------------------------------------------------------

    def test_check_passes_and_lists_tools(self):
        result = self.ok('01_check_requirements.sh')
        self.assertIn('ok       git', result.stdout)
        self.assertIn('Stage 1 done.', result.stdout)
        self.assertEqual(self.ok('01_check_requirements.sh', '--status').returncode, 0)

    def test_check_accepts_a_linked_worktree_at_the_pin(self):
        worktree = self.root / 'linked-envmaker'
        self.git(self.envmaker, 'worktree', 'add', '--detach', str(worktree), self.envmaker_rev)
        self.ok('01_check_requirements.sh', '--status', env={'ENVMAKER_DIR': str(worktree)})

    def test_check_names_a_missing_tool_and_installs_nothing(self):
        tools = self.tool_dir('jq')
        result = self.fails('01_check_requirements.sh', tools=tools)
        self.assertIn('MISSING  jq', result.stdout)
        self.assertIn('install the missing tools', result.stderr)
        status = self.fails('01_check_requirements.sh', '--status', tools=tools)
        self.assertIn('missing: jq', status.stdout)

    def test_check_clones_envmaker_only_when_asked(self):
        # The local remote's default branch has advanced past the pinned commit.
        self.git(self.envmaker, 'commit', '--allow-empty', '-qm', 'Newer envmaker')
        target = self.root / 'clone-target'
        env = {'ENVMAKER_DIR': str(target), 'ENVMAKER_URL': str(self.envmaker)}
        # No terminal and no --yes: the question stops the stage, nothing is cloned.
        result = self.fails('01_check_requirements.sh', env=env)
        self.assertIn('needs your answer', result.stderr)
        self.assertFalse(target.exists())
        result = self.ok('01_check_requirements.sh', '--dry-run', '--yes', env=env)
        self.assertIn('would run: git clone', result.stdout)
        self.assertIn(f'would run: git -C {target} checkout --quiet --detach {self.envmaker_rev}',
                      result.stdout)
        self.assertFalse(target.exists())
        self.ok('01_check_requirements.sh', '--yes', env=env)
        self.assertTrue((target / 'envmaker.sh').is_file())
        self.assertEqual(self.git(target, 'rev-parse', 'HEAD').strip(), self.envmaker_rev)
        self.assertEqual(self.git(target, 'rev-parse', '--abbrev-ref', 'HEAD').strip(),
                         'HEAD')
        self.ok('01_check_requirements.sh', '--status', env=env)

    def test_a_wrong_envmaker_revision_stops_the_stages_and_driver(self):
        self.install_stow()
        self.git(self.envmaker, 'commit', '--allow-empty', '-qm', 'Wrong envmaker')
        actual = self.git(self.envmaker, 'rev-parse', 'HEAD').strip()
        self.write(self.envmaker / 'untracked', 'keep me')
        before = self.git(self.envmaker, 'status', '--porcelain', '--branch')
        paths = (
            ('01_check_requirements.sh', '--yes'),
            ('01_check_requirements.sh', '--status'),
            ('02_install_stow.sh', '--yes'),
            ('02_install_stow.sh', '--status'),
            ('03_preview.sh',),
            ('04_apply.sh', '--yes'),
            ('04_apply.sh', '--status'),
            ('05_add_personal.sh', '--yes'),
            ('onboard.sh', '--yes'),
        )
        for script, *args in paths:
            with self.subTest(script=script, args=args):
                result = self.fails(script, *args, env={'ENVMAKER_REV': actual})
                diagnostic = result.stdout + result.stderr
                self.assertIn(f'expected HEAD {self.envmaker_rev}', diagnostic)
                self.assertIn(f'found {actual}', diagnostic)
                if script == 'onboard.sh':
                    self.assertIn('Stopped in stage 1', result.stdout)
        status = self.ok('onboard.sh', 'status')
        self.assertIn(f'1  todo  01_check_requirements.sh: envmaker', status.stdout)
        self.assertEqual(self.git(self.envmaker, 'rev-parse', 'HEAD').strip(), actual)
        self.assertEqual(self.git(self.envmaker, 'status', '--porcelain', '--branch'), before)
        self.assertEqual((self.envmaker / 'untracked').read_text(), 'keep me')
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.registry.exists())

    def test_an_occupied_path_must_have_its_own_resolvable_head(self):
        nested = self.envmaker / 'not-a-checkout'
        self.write(nested / 'envmaker.sh', '#!/bin/sh\n')
        self.write(self.root / 'file', '')
        (self.root / 'dangling').symlink_to(self.root / 'missing')
        unborn = self.root / 'unborn'
        unborn.mkdir()
        self.git(unborn, 'init', '-q')
        for target in (nested, self.root / 'file', self.root / 'dangling', unborn):
            for flag in ('--yes', '--status'):
                with self.subTest(target=target.name, flag=flag):
                    result = self.fails('01_check_requirements.sh', flag, env={
                        'ENVMAKER_DIR': str(target), 'GIT_DIR': str(self.envmaker / '.git'),
                    })
                    self.assertIn(f'cannot resolve envmaker HEAD at {target}',
                                  result.stderr + result.stdout)
                    self.assertNotIn('Clone ', result.stdout)

    def test_a_clone_without_the_pin_stops_on_checkout_failure(self):
        remote = self.root / 'unrelated-remote'
        self.write(remote / 'envmaker.sh', '#!/bin/sh\n')
        self.git(remote, 'init', '-q')
        self.git(remote, 'add', '.')
        self.git(remote, 'commit', '-qm', 'Unrelated envmaker')
        target = self.root / 'clone-target'
        env = {'ENVMAKER_DIR': str(target), 'ENVMAKER_URL': str(remote)}
        result = self.fails('onboard.sh', '--yes', env=env)
        self.assertIn(f'cannot check out envmaker revision {self.envmaker_rev}', result.stderr)
        self.assertIn('Stopped in stage 1', result.stdout)
        self.assertFalse((target / 'envmaker.sh').exists())
        self.assertEqual(self.calls(), [])

    def test_check_refuses_the_old_single_repository_config(self):
        self.register('dotfiles_dir="$HOME/dotfiles"')
        result = self.fails('01_check_requirements.sh')
        self.assertIn('dotfiles_dir', result.stdout)
        self.assertIn('Move from existing Stow links', result.stdout)
        self.fails('01_check_requirements.sh', '--status')

    # -- stage 2 ----------------------------------------------------------

    def test_stow_installed_is_skipped(self):
        self.install_stow()
        self.assertIn('Stage 2 done.', self.ok('02_install_stow.sh').stdout)
        self.assertIn('Stow 2.4.1 at', self.ok('02_install_stow.sh', '--status').stdout)

    def test_stow_dry_run_shows_the_plan_and_changes_nothing(self):
        result = self.ok('02_install_stow.sh', '--dry-run')
        self.assertIn('download', result.stdout)
        self.assertIn('Dry run: nothing downloaded or installed.', result.stdout)
        self.assertIn("make install   (you can already write", result.stdout)
        self.assertFalse(self.stow_root.exists())
        self.fails('02_install_stow.sh', '--status')

    def test_stow_wrong_version_and_foreign_directory_stop(self):
        self.install_stow(version='2.3.0')
        result = self.fails('02_install_stow.sh')
        self.assertIn('fails the version/module probe', result.stderr)
        shutil.rmtree(self.stow_root)
        self.write(self.stow_root / 'something', 'x')
        result = self.fails('02_install_stow.sh')
        self.assertIn('holds no Stow', result.stderr)

    def test_stow_refuses_a_download_that_does_not_match_the_pin(self):
        archive = self.root / 'fake.tar.gz'
        archive.write_bytes(b'not the real archive')
        result = self.fails('02_install_stow.sh', '--yes',
                            env={'ONBOARD_STOW_URL': archive.as_uri()})
        self.assertIn('checksum mismatch', result.stderr)
        self.assertIn('Nothing was installed', result.stderr)
        self.assertFalse(self.stow_root.exists())
        leftovers = [p for p in self.root.iterdir() if p.name.startswith('onboard-stow.')]
        self.assertEqual(leftovers, [])

    # -- stage 3 ----------------------------------------------------------

    def test_preview_summarizes_and_changes_nothing(self):
        self.scenario(plan='added')
        result = self.ok('03_preview.sh')
        self.assertIn('packages selected  2', result.stdout)
        self.assertIn('links in total     2 (generic: 2)', result.stdout)
        self.assertIn('2 to add, 0 to remove, 0 to update', result.stdout)
        self.assertNotIn('~/.zshrc', result.stdout)
        self.assertEqual(self.recorded(), 'initial')
        result = self.ok('03_preview.sh', '--list')
        self.assertIn('~/.zshrc  <-  generic', result.stdout)
        self.assertIn('~/.bashrc  <-  generic', result.stdout)
        self.fails('03_preview.sh', '--status')

    def test_preview_uses_the_checkout_until_a_stack_is_registered(self):
        self.ok('03_preview.sh')
        self.assertTrue(all(f'--source generic={self.generic}' in call for call in self.calls()),
                        self.calls())
        (self.state / 'calls').unlink()
        self.register('source.generic="$HOME/dotfiles"')
        self.ok('03_preview.sh')
        self.assertTrue(all('--source' not in call for call in self.calls()), self.calls())

    def test_json_option_is_used_for_preview_and_apply(self):
        wrapper = self.envmaker / 'envmaker.sh'
        wrapper.write_text(FAKE_ENVMAKER.replace(
            "    --[j]son) echo 'unknown option: --json' >&2; exit 2 ;;",
            '    --json) json=1; shift ;;'))
        self.git(self.envmaker, 'add', 'envmaker.sh')
        self.git(self.envmaker, 'commit', '-qm', 'Fixture with JSON option')
        self.envmaker_rev = self.git(self.envmaker, 'rev-parse', 'HEAD').strip()
        lib = self.generic / 'onboard/lib/onboard_lib.sh'
        lib.write_text(PIN_ASSIGNMENT.sub(f'readonly ENVMAKER_REV={self.envmaker_rev}',
                                          lib.read_text()))
        self.env['FAKE_REQUIRE_JSON'] = '1'
        self.ok('03_preview.sh')
        self.ok('04_apply.sh', '--yes')
        self.assertTrue(all(call.startswith('--json ') for call in self.calls()), self.calls())

    def test_preview_shows_why_it_stops(self):
        result = self.fails('03_preview.sh', env={'FAKE_PLAN_FAIL': '1'})
        self.assertIn('Dotfile parts directory not found', result.stderr)
        result = self.fails('03_preview.sh', env={'FAKE_DRY_FAIL': '1'})
        self.assertIn('dry run refused', result.stderr)
        result = self.fails('03_preview.sh', env={'FAKE_REJECT': 'dry'})
        self.assertIn('Target conflict; preserving replacement', result.stderr)
        self.assertIn('envmaker refused the dry run', result.stderr)

    # -- stage 4 ----------------------------------------------------------

    def test_apply_asks_then_applies_then_reports_nothing_to_do(self):
        result = self.fails('04_apply.sh')
        self.assertIn('needs your answer', result.stderr)
        self.assertEqual(self.recorded(), 'initial')
        self.fails('04_apply.sh', '--status')
        result = self.ok('04_apply.sh', '--yes')
        self.assertIn('Apply these changes to your home directory? [Y/n] y (--yes)', result.stdout)
        self.assertIn('1 to add, 0 to remove, 0 to update', result.stdout)
        self.assertIn('links applied', result.stdout)
        self.assertIn('envmaker records 1 links, all current', result.stdout)
        self.assertIn('exec zsh', result.stdout)
        self.assertNotIn('DOTFILE_DIR', result.stdout)
        self.assertEqual(self.recorded(), 'first')
        self.assertIn('1 links applied and current', self.ok('04_apply.sh', '--status').stdout)
        result = self.ok('04_apply.sh')
        self.assertIn('none; everything is applied already', result.stdout)
        self.assertIn('Nothing to apply.', result.stdout)

    def test_apply_dry_run_and_refusal_change_nothing(self):
        result = self.ok('04_apply.sh', '--dry-run')
        self.assertIn('Dry run: nothing applied.', result.stdout)
        self.assertEqual(self.recorded(), 'initial')
        # The captured refusal of a regular file where a link belongs.
        result = self.fails('04_apply.sh', '--yes', env={'FAKE_REJECT': 'apply'})
        self.assertIn('Target conflict; preserving replacement', result.stderr)
        self.assertIn('Nothing it does not own was changed', result.stderr)
        self.assertEqual(self.recorded(), 'initial')
        result = self.fails('04_apply.sh', '--yes', env={'FAKE_REJECT': 'dry'})
        self.assertIn('envmaker refused the dry run', result.stderr)
        self.assertEqual(self.recorded(), 'initial')

    def test_apply_stops_on_an_interrupted_operation(self):
        # Captured: an apply stopped before Stow ran. Real ls reports pending
        # with no generation, and real envmaker refuses the preview.
        self.install_stow()
        self.scenario(plan='pending', ls='pending')
        result = self.fails('04_apply.sh', '--yes')
        self.assertIn('recover inspect', result.stderr)
        self.assertNotIn('Unfinished stack operation', result.stderr)
        self.assertEqual(self.recorded(), 'pending')
        status = self.fails('04_apply.sh', '--status')
        self.assertIn('an earlier apply was interrupted', status.stdout)
        self.assertRegex(self.ok('onboard.sh', 'status').stdout, r'4\s+todo')
        result = self.fails('onboard.sh', '--yes')
        self.assertIn('Stopped in stage 4', result.stdout)
        self.assertIn('recover inspect', result.stderr)
        self.fails('03_preview.sh')

    def test_apply_applies_only_the_difference(self):
        self.ok('04_apply.sh', '--yes')
        self.scenario(plan='added')
        result = self.ok('04_apply.sh', '--yes')
        self.assertIn('1 to add, 0 to remove, 0 to update', result.stdout)
        self.assertEqual(self.recorded(), 'added')
        self.scenario(plan='first')
        result = self.ok('04_apply.sh', '--yes')
        self.assertIn('0 to add, 1 to remove, 0 to update', result.stdout)
        self.assertEqual(self.recorded(), 'first')

    def test_a_file_added_after_the_first_apply_is_not_skipped(self):
        # Onboarding review, finding 1: a recorded generation is
        # no proof that the current plan is applied.
        self.install_stow()
        self.ok('onboard.sh', '--yes')
        self.assertEqual(self.recorded(), 'first')
        self.scenario(plan='added')
        status = self.fails('04_apply.sh', '--status')
        self.assertIn('1 link changes are not applied yet', status.stdout)
        self.assertRegex(self.ok('onboard.sh', 'status').stdout, r'4\s+todo')
        result = self.ok('onboard.sh', '--yes')
        self.assertNotIn('Stage 4: done', result.stdout)
        self.assertIn('1 to add, 0 to remove, 0 to update', result.stdout)
        self.assertEqual(self.recorded(), 'added')
        self.assertIn('2 links applied and current', self.ok('04_apply.sh', '--status').stdout)
        self.assertIn('Stage 4: done', self.ok('onboard.sh', '--yes').stdout)

    def test_a_file_moved_inside_one_source_is_applied(self):
        # Finding 2: the target and the source ID are unchanged, the source file is not.
        self.scenario(plan='added', ls='added')
        self.ok('04_apply.sh', '--status')
        self.scenario(plan='moved')
        status = self.fails('04_apply.sh', '--status')
        self.assertIn('1 link changes are not applied yet', status.stdout)
        result = self.ok('04_apply.sh', '--yes')
        self.assertIn('0 to add, 0 to remove, 1 to update', result.stdout)
        self.assertNotIn('Nothing to apply', result.stdout)
        self.assertEqual(self.recorded(), 'moved')
        self.assertIn('Nothing to apply.', self.ok('04_apply.sh').stdout)

    def test_apply_does_not_claim_success_when_the_record_differs_from_the_plan(self):
        self.scenario(plan='added', ls='first')
        result = self.fails('04_apply.sh', '--yes', env={'FAKE_APPLY_STALE': '1'})
        self.assertIn('still differ from the plan', result.stderr)
        self.assertNotIn('Stage 4 done', result.stdout)

    def test_an_unowned_recorded_link_is_not_reported_as_done(self):
        # Captured: .bashrc was replaced by a regular file and its source was
        # removed. envmaker keeps the record, with owned false, and refuses the
        # restow without touching the file.
        self.install_stow()
        self.scenario(plan='unowned', ls='unowned')
        status = self.fails('04_apply.sh', '--status')
        self.assertIn('1 link changes are not applied yet', status.stdout)
        self.assertRegex(self.ok('onboard.sh', 'status').stdout, r'4\s+todo')
        preview = self.fails('03_preview.sh')
        self.assertIn('0 to add, 1 to remove, 0 to update', preview.stdout)
        self.assertIn('Target conflict; preserving replacement', preview.stderr)
        result = self.fails('onboard.sh', '--yes')
        self.assertNotIn('Stage 4: done', result.stdout)
        self.assertNotIn('All set', result.stdout)
        self.assertIn('Target conflict; preserving replacement', result.stderr)
        self.assertEqual(self.recorded(), 'unowned')
        result = self.fails('04_apply.sh', '--yes')
        self.assertIn('Target conflict; preserving replacement', result.stderr)

    def test_a_recorded_link_envmaker_owns_again_is_current(self):
        self.scenario(plan='moved', ls='moved')
        self.assertIn('2 links applied and current', self.ok('04_apply.sh', '--status').stdout)

    # -- stage 5 ----------------------------------------------------------

    def test_personal_dry_run_and_question(self):
        result = self.ok('05_add_personal.sh', '--dry-run')
        self.assertIn('~/dotfiles-personal', result.stdout)
        self.assertIn('Dry run: nothing created.', result.stdout)
        self.assertFalse((self.home / 'dotfiles-personal').exists())
        result = self.fails('05_add_personal.sh')
        self.assertIn('needs your answer', result.stderr)
        self.assertFalse((self.home / 'dotfiles-personal').exists())
        # The default answer of an optional stage is no.
        result = self.ok('05_add_personal.sh', '--yes', env={'ONBOARD_PERSONAL_DEFAULT': 'n'})
        self.assertIn('Skipped.', result.stdout)
        self.assertFalse((self.home / 'dotfiles-personal').exists())
        self.fails('05_add_personal.sh', '--status')

    def test_personal_sets_everything_up_once(self):
        self.scenario(plan='stack')
        result = self.ok('05_add_personal.sh', '--yes')
        self.assertEqual(self.recorded(), 'stack')
        personal = self.home / 'dotfiles-personal'
        self.assertEqual(self.registry.read_text().splitlines(), [
            'source.generic="$HOME/dotfiles"',
            'source.personal="$HOME/dotfiles-personal"',
            'writer.default_source=personal'])
        log = subprocess.run(['git', '-C', str(personal), 'log', '--format=%s', '--name-only'],
                             env=self.env, text=True, capture_output=True, check=True).stdout
        self.assertIn('Mark the personal includes as private', log)
        self.assertIn('zz-personal-paths.sh', log)
        self.assertIn('Stage 5 done.', result.stdout)
        # The stack is registered, so envmaker is called without --source afterwards.
        self.assertTrue(any('execstow restow' in call and '--source' not in call
                            for call in self.calls()), self.calls())
        self.assertIn('registered at ~/dotfiles-personal',
                      self.ok('05_add_personal.sh', '--status').stdout)
        before = self.registry.read_text()
        head = subprocess.run(['git', '-C', str(personal), 'rev-parse', 'HEAD'], env=self.env,
                              text=True, capture_output=True, check=True).stdout
        result = self.ok('05_add_personal.sh', '--yes')
        self.assertIn('already private and committed', result.stdout)
        self.assertEqual(self.registry.read_text(), before)
        self.assertEqual(subprocess.run(['git', '-C', str(personal), 'rev-parse', 'HEAD'],
                                        env=self.env, text=True, capture_output=True,
                                        check=True).stdout, head)

    def test_personal_keeps_an_existing_registry_and_other_default(self):
        self.register('source.generic="$HOME/dotfiles"', 'source.company="/srv/company"',
                      'writer.default_source=company')
        self.ok('05_add_personal.sh', '--yes', '--dir', str(self.root / 'mine'))
        self.assertEqual(self.registry.read_text().splitlines(), [
            'source.generic="$HOME/dotfiles"', 'source.company="/srv/company"',
            'writer.default_source=company', f'source.personal="{self.root / "mine"}"'])
        self.assertTrue((self.root / 'mine/.git').is_dir())

    def test_personal_recognizes_the_registry_the_way_envmaker_does(self):
        # Onboarding review, finding 3: envmaker trims whitespace
        # around keys and values, so this line already registers `generic`.
        original = '  source.generic = "$HOME/dotfiles"\n'
        self.write(self.registry, original)
        self.scenario(plan='stack')
        self.ok('05_add_personal.sh', '--yes')
        text = self.registry.read_text()
        self.assertEqual(text, original + 'source.personal="$HOME/dotfiles-personal"\n'
                         'writer.default_source=personal\n')
        # envmaker checked the proposed registry before the repository existed:
        # the same lines, with a scaffold in place of the new repository.
        validated = [path.read_text() for path in self.state.glob('listdirs.config.*')]
        self.assertEqual(len(validated), 1)
        self.assertTrue(validated[0].startswith(original), validated)
        self.assertRegex(validated[0], r'source\.personal="[^"]*/scaffold"\n'
                         r'writer\.default_source=personal\n$')
        personal = self.home / 'dotfiles-personal'
        self.assertIn('Mark the personal includes as private',
                      self.git(personal, 'log', '--format=%s'))
        self.assertEqual(self.recorded(), 'stack')

    def test_personal_keeps_a_registry_without_a_final_newline(self):
        original = 'source.generic="$HOME/dotfiles"'
        self.write(self.registry, original)
        self.scenario(plan='stack')
        self.ok('05_add_personal.sh', '--yes')
        self.assertEqual(self.registry.read_text(),
                         original + '\nsource.personal="$HOME/dotfiles-personal"\n'
                         'writer.default_source=personal\n')

    def test_personal_adds_the_default_only_when_the_registry_has_none(self):
        original = ('# my sources\n\n  writer.default_source = company  \n'
                    f'envmaker.{LOCATION_FIELD}=/unavailable\n'
                    'source.generic="$HOME/dotfiles"\n'
                    f'dotfiles_release.{LOCATION_FIELD}=/also-unavailable\n')
        self.write(self.registry, original)
        result = self.ok('05_add_personal.sh', '--yes')
        self.assertIn('writer.default_source is already set (company); left as it is',
                      result.stdout)
        self.assertEqual(self.registry.read_text(),
                         original + 'source.personal="$HOME/dotfiles-personal"\n')

    def test_personal_changes_nothing_when_envmaker_rejects_the_stack(self):
        original = 'source.generic="$HOME/dotfiles"\n'
        self.write(self.registry, original)
        result = self.fails('05_add_personal.sh', '--yes', env={'FAKE_LISTDIRS_REJECT': 'duplicate'})
        self.assertIn('Duplicate source ID: generic', result.stderr)
        self.assertIn('Nothing was created or changed', result.stderr)
        self.assertEqual(self.registry.read_text(), original)
        self.assertFalse((self.home / 'dotfiles-personal').exists(),
                         'not even the repository was created')
        self.assertEqual(self.recorded(), 'initial')

    def test_personal_refuses_a_path_the_config_cannot_hold(self):
        # A line feed would split the source.personal line after it was checked
        # as one line: the registry would be broken and a setup commit made.
        original = 'source.generic="$HOME/dotfiles"\n'
        self.write(self.registry, original)
        for label, name in (('line feed', 'personal\ncheckout'), ('carriage return', 'a\rb'),
                            ('tab', 'a\tb'), ('double quote', 'a"b')):
            with self.subTest(label):
                target = self.home / name
                for flags in ((), ('--dry-run',)):
                    result = self.fails('05_add_personal.sh', '--yes', '--dir', str(target), *flags)
                    self.assertIn('Nothing was created or changed', result.stderr)
                self.assertFalse(target.exists(), 'the directory was not created')
                self.assertEqual(self.registry.read_text(), original)
                self.assertEqual(self.calls(), [], 'envmaker was not called')

    def test_personal_refuses_an_unregistered_generic_path_with_a_line_feed(self):
        generic = self.home / 'generic\ncheckout'
        self.generic.rename(generic)
        for flags in ((), ('--dry-run',)):
            result = self.fails('05_add_personal.sh', '--yes', *flags, base=generic)
            self.assertIn('control character', result.stderr)
            self.assertFalse(self.registry.exists())
            self.assertFalse((self.home / 'dotfiles-personal').exists())
            self.assertEqual(self.calls(), [], 'envmaker was not called')

    def test_personal_accepts_a_path_with_a_space(self):
        self.write(self.registry, 'source.generic="$HOME/dotfiles"\n')
        self.ok('05_add_personal.sh', '--yes', '--dir', str(self.home / 'my personal'))
        self.assertIn('source.personal="$HOME/my personal"\n', self.registry.read_text())
        self.assertTrue((self.home / 'my personal' / '.git').is_dir())

    def test_personal_checks_the_registry_even_when_it_adds_nothing(self):
        # Every key is present, but envmaker cannot use the registry: no setup
        # commit may be made.
        registered = self.home / 'registered-personal'
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(registered)], env=self.env,
                       check=True)
        original = ('source.generic="$HOME/no-such-checkout"\n'
                    'source.personal="$HOME/registered-personal"\nwriter.default_source=personal\n')
        self.write(self.registry, original)
        result = self.fails('05_add_personal.sh', '--yes', env={'FAKE_LISTDIRS_REJECT': 'missing'})
        self.assertIn('Source directory not found (generic)', result.stderr)
        self.assertIn('Nothing was created or changed', result.stderr)
        self.assertEqual(self.registry.read_text(), original)
        self.assertFalse((registered / 'common').exists())
        head = subprocess.run(['git', '-C', str(registered), 'rev-parse', '--verify', 'HEAD'],
                              env=self.env, capture_output=True)
        self.assertNotEqual(head.returncode, 0, 'nothing was committed')
        self.assertEqual(self.recorded(), 'initial')

    def test_personal_refuses_every_spelling_of_the_old_mode(self):
        for line in ('dotfiles_dir="$HOME/dotfiles"', '  dotfile_dir = "$HOME/dotfiles"  ',
                     '$HOME/dotfiles', '/srv/dotfiles'):
            with self.subTest(line=line):
                self.register(line)
                result = self.fails('05_add_personal.sh', '--yes')
                self.assertIn('old mode', result.stderr)
                self.assertEqual(self.registry.read_text(), line + '\n')
                self.assertFalse((self.home / 'dotfiles-personal').exists())
                self.assertIn('old single-repository mode',
                              self.fails('01_check_requirements.sh').stdout)
                self.fails('01_check_requirements.sh', '--status')

    def test_personal_refuses_a_directory_the_registry_does_not_use(self):
        # Finding 4: writer.default_source=personal resolves through the registry.
        registered = self.home / 'registered-personal'
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(registered)], env=self.env,
                       check=True)
        original = ('source.generic="$HOME/dotfiles"\nsource.personal="$HOME/registered-personal"\n'
                    'writer.default_source=personal\n')
        self.write(self.registry, original)
        new = self.home / 'new-personal'
        result = self.fails('05_add_personal.sh', '--yes', '--dir', str(new))
        self.assertIn('already points source.personal at', result.stderr)
        self.assertIn('~/registered-personal', result.stderr)
        self.assertIn('Nothing was changed', result.stderr)
        self.assertFalse(new.exists())
        self.assertEqual(self.registry.read_text(), original)
        self.assertFalse((registered / 'common').exists())
        status = self.fails('05_add_personal.sh', '--status', '--dir', str(new))
        self.assertIn('already points source.personal at', status.stdout)

    def test_personal_uses_the_registered_repository_without_dir(self):
        registered = self.home / 'registered-personal'
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(registered)], env=self.env,
                       check=True)
        original = ('source.generic="$HOME/dotfiles"\nsource.personal="$HOME/registered-personal"\n'
                    'writer.default_source=personal\n')
        self.write(self.registry, original)
        self.fails('05_add_personal.sh', '--status')
        self.ok('05_add_personal.sh', '--yes')
        self.assertEqual(self.registry.read_text(), original)
        self.assertFalse((self.home / 'dotfiles-personal').exists())
        self.assertIn('Mark the personal includes as private',
                      self.git(registered, 'log', '--format=%s'))
        self.assertIn('registered at ~/registered-personal',
                      self.ok('05_add_personal.sh', '--status').stdout)
        # The same directory spelled another way is the same directory.
        self.ok('05_add_personal.sh', '--yes', '--dir', f'{registered}/')
        self.assertEqual(self.registry.read_text(), original)

    def test_personal_stops_on_foreign_directories_and_the_old_config(self):
        (self.home / 'dotfiles-personal').mkdir()
        (self.home / 'dotfiles-personal/file').write_text('x')
        result = self.fails('05_add_personal.sh', '--yes')
        self.assertIn('is no Git repository', result.stderr)
        self.assertFalse(self.registry.exists())
        self.register('dotfiles_dir="$HOME/dotfiles"')
        result = self.fails('05_add_personal.sh', '--yes')
        self.assertIn('dotfiles_dir', result.stderr)

    # -- the whole run ----------------------------------------------------

    def fresh_dry_run_defers_before_later_stage_probes(self):
        for flag in ('-n', '--dry-run'):
            for override in ('', str(self.root / 'absent-envmaker')):
                with self.subTest(flag=flag, override=override):
                    target = Path(override) if override else self.home / 'envmaker'
                    marker = self.root / 'later-stage-probed'
                    for name in ('02_install_stow.sh', '04_apply.sh', '05_add_personal.sh'):
                        self.write(self.generic / 'onboard' / name,
                                   f'#!/usr/bin/env bash\nprintf probed > {shlex.quote(str(marker))}\n'
                                   'exit 99\n', 0o755)
                    result = self.ok('onboard.sh', flag, '--yes',
                                     env={'ENVMAKER_DIR': override})
                    self.assertIn('would run: git clone', result.stdout)
                    self.assertIn(f'{LOCATION_FIELD} --quiet --detach {self.envmaker_rev}', result.stdout)
                    self.assertIn('Later stages are deferred', result.stdout)
                    self.assertIn('onboard.sh check', result.stdout)
                    self.assertIn('onboard.sh --dry-run', result.stdout)
                    self.assertFalse(marker.exists())
                    self.assertFalse(target.exists())
                    self.assertFalse(self.stow_root.exists())
                    self.assertFalse(self.registry.exists())
                    self.assertFalse((self.home / '.local').exists())
                    self.assertFalse((self.home / '.zshrc').exists())
                    self.assertEqual(self.calls(), [])

    def fresh_dry_run_keeps_stage_one_errors(self):
        absent = str(self.root / 'absent-envmaker')
        result = self.fails('onboard.sh', '-n', '--yes', tools=self.tool_dir('j' 'q'),
                            env={'ENVMAKER_DIR': absent})
        self.assertIn('MISSING  j' 'q', result.stdout)
        self.assertIn('Stopped in stage 1', result.stdout)
        dangling = self.root / 'dangling'
        dangling.symlink_to(self.root / 'missing')
        result = self.fails('onboard.sh', '--dry-run', '--yes',
                            env={'ENVMAKER_DIR': str(dangling)})
        self.assertIn('Stopped in stage 1', result.stdout)
        self.assertNotIn('Later stages are deferred', result.stdout)
        result = self.fails('onboard.sh', '--dry-run', env={'ENVMAKER_DIR': absent})
        self.assertIn('needs your answer', result.stderr)

    def fresh_status_and_explicit_stages_keep_their_prerequisites(self):
        env = {'ENVMAKER_DIR': str(self.root / 'absent-envmaker')}
        result = self.ok('onboard.sh', 'status', env=env)
        for stage in (1, 2, 4, 5):
            self.assertRegex(result.stdout, rf'{stage}\s+todo')
        for name, args in (('onboard.sh', ('--dry-run', 'stow')),
                           ('onboard.sh', ('-n', '2')),
                           ('02_install_stow.sh', ('--dry-run',))):
            with self.subTest(name=name, args=args):
                result = self.fails(name, *args, env=env)
                self.assertIn('no envmaker at', result.stderr)
                self.assertNotIn('Later stages are deferred', result.stdout)

    def test_onboard_status_and_unknown_stage(self):
        # Fresh-install cases first, each labelled: a failure names its case
        # and does not hide the checks after it.
        with self.subTest(case='fresh install: status and explicit stages'):
            self.fresh_status_and_explicit_stages_keep_their_prerequisites()
        with self.subTest(case='fresh install: stage 1 errors still stop'):
            self.fresh_dry_run_keeps_stage_one_errors()
        result = self.ok('onboard.sh', 'status')
        self.assertRegex(result.stdout, r'1\s+done')
        self.assertRegex(result.stdout, r'2\s+todo')
        self.assertRegex(result.stdout, r'4\s+todo')
        self.assertRegex(result.stdout, r'5\s+todo')
        result = self.fails('onboard.sh', 'nonsense')
        self.assertEqual(result.returncode, 2)
        self.assertIn('unknown stage', result.stderr)

    def test_onboard_runs_what_is_open_and_skips_what_is_done(self):
        self.install_stow()
        result = self.ok('onboard.sh', '--yes')
        self.assertIn('Stage 1: done', result.stdout)
        self.assertIn('Stage 2: done', result.stdout)
        self.assertIn('links applied', result.stdout)
        self.assertNotIn('Stage 5', result.stdout)
        self.assertFalse((self.home / 'dotfiles-personal').exists())
        self.assertIn('exec zsh', result.stdout)
        result = self.ok('onboard.sh', '--yes')
        self.assertIn('Stage 4: done', result.stdout)
        self.assertNotIn('Apply these changes', result.stdout)

    def test_onboard_dry_run_changes_nothing_and_says_so(self):
        self.install_stow()
        result = self.ok('onboard.sh', '--dry-run')
        self.assertIn('Dry run: nothing was changed.', result.stdout)
        self.assertIn('Stage 2: done', result.stdout)
        self.assertTrue(any('plan' in call for call in self.calls()))
        self.assertTrue(any('--dry-run execstow' in call for call in self.calls()))
        self.assertNotIn('All set', result.stdout)
        self.assertEqual(self.recorded(), 'initial')

    def test_onboard_stops_at_the_first_failing_stage(self):
        result = self.fails('onboard.sh', '--yes',
                            env={'ONBOARD_STOW_URL': (self.root / 'missing.tar.gz').as_uri()})
        self.assertIn('Stopped in stage 2 (02_install_stow.sh)', result.stdout)
        self.assertEqual(self.recorded(), 'initial')

    def test_onboard_named_stages_and_list_only_for_the_preview(self):
        result = self.ok("onboard.sh", "--list", "preview")
        self.assertIn('~/.zshrc  <-  generic', result.stdout)
        self.ok('onboard.sh', '--list', 'apply', '--yes')
        self.assertEqual(self.recorded(), 'first')

    def test_onboard_personal_can_be_named(self):
        self.install_stow()
        self.ok('onboard.sh', '--yes', 'personal')
        self.assertTrue((self.home / 'dotfiles-personal/.git').is_dir())


class FixtureTests(unittest.TestCase):
    """The captures are what PROVENANCE.md says they are."""

    UUID = re.compile(rb'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}')
    RECOVERY = 'recover.pending.txt'
    # Invented values for exercising the scrubber and detecting leaks.
    BOOT = b'00000000-0000-4000-8000-000000000001'
    DEVICE = b'00000000-0000-4000-8000-000000000002'
    SCRUBBED = (b' {\n  "parents_before" : {"":"1:1001"},\n'
                b'  "parents_before_filesystem" : {"devices":{"1":"@FS_UUID@", "2":"@FS_UUID@"},'
                b' "boot_id" : "@BOOT_ID@"}\n}\n')

    def assert_recovery_is_scrubbed(self, contents):
        try:
            journal = json.loads(contents)
        except (ValueError, RecursionError):
            raise self.failureException(f'{self.RECOVERY}: malformed recovery JSON') from None
        self.assertTrue(isinstance(journal, dict), f'{self.RECOVERY}: expected a JSON object')
        context = journal.get('parents_before_filesystem')
        field = f'{self.RECOVERY}: parents_before_filesystem'
        self.assertTrue(isinstance(context, dict), field)
        self.assertTrue(context.get('boot_id') == '@BOOT_ID@', f'{field}.boot_id')
        devices = context.get('devices')
        self.assertTrue(isinstance(devices, dict) and bool(devices), f'{field}.devices')
        self.assertTrue(all(value in ('', None, '@FS_UUID@') for value in devices.values()),
                        f'{field}.devices value')
        self.assertTrue('@FS_UUID@' in devices.values(), f'{field}.devices missing placeholder')

    def check_pinned_fixtures_are_scrubbed(self):
        self.assert_recovery_is_scrubbed((FIXTURES / self.RECOVERY).read_bytes())
        for path in FIXTURES.rglob('*'):
            if path.is_file():
                self.assertFalse(bool(self.UUID.search(path.read_bytes())),
                                 f'{path.relative_to(FIXTURES)}: UUID-shaped token')

    def check_recovery_guard_rejects_unscrubbed_or_malformed_json(self):
        cases = (
            ('boot_id', self.SCRUBBED.replace(b'@BOOT_ID@', self.BOOT)),
            ('devices value', self.SCRUBBED.replace(b'"2":"@FS_UUID@"', b'"8":"' + self.DEVICE + b'"')),
            ('malformed recovery JSON', self.SCRUBBED[:-3] + self.BOOT),
        )
        for field, contents in cases:
            with self.subTest(field=field):
                with self.assertRaisesRegex(self.failureException, field) as result:
                    self.assert_recovery_is_scrubbed(contents)
                self.assertFalse(bool(self.UUID.search(str(result.exception).encode())),
                                 'fixture check diagnostic leaked a UUID-shaped token')

    def publish_example(self, staged, destination):
        script = FIXTURES.parent / 'capture_onboard_fixtures.sh'
        return subprocess.run(
            ['bash', '-c', 'source "$1" && publish_captures "$2" "$3" /example/root',
             'capture-fixture', str(script), str(staged), str(destination)],
            env={'PATH': os.environ.get('PATH', os.defpath), 'LC_ALL': 'C'},
            input=b'', stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)

    def check_capture_scrubs_staged_files(self):
        contents = (self.SCRUBBED.replace(b'@BOOT_ID@', self.BOOT)
                .replace(b'"1:1001"', b'"7:11"')
                .replace(b'"1":"@FS_UUID@"', b'"7":"' + self.BOOT + b'"')
                .replace(b'"2":"@FS_UUID@"', b'"8":"' + self.DEVICE + b'"'))
        with tempfile.TemporaryDirectory() as directory:
            staged = Path(directory) / 'staged'
            staged.mkdir()
            (staged / 'recover.pending.rc').write_bytes(b'0\n')
            (staged / 'probe.stderr').write_bytes(b'/example/root/probe\n')
            cases = (
                ('two devices', contents, self.SCRUBBED),
                ('absent context', b'{"parents_before":{}}\n', None),
                ('null context', b'{"parents_before":{},"parents_before_filesystem":null}\n', None),
                ('empty context', b'{"parents_before":{},"parents_before_filesystem":{}}\n', None),
                ('empty map', b'{"parents_before":{},"parents_before_filesystem":{"devices":{}}}\n', None),
                ('empty values', b'{"parents_before":{},"parents_before_filesystem":'
                                 b'{"boot_id":"","devices":{"1":"","2":null}}}\n', None),
            )
            for label, recovery, expected in cases:
                with self.subTest(case=label):
                    destination = Path(directory) / label
                    (staged / self.RECOVERY).write_bytes(recovery)
                    result = self.publish_example(staged, destination)
                    self.assertEqual(result.returncode, 0)
                    self.assertTrue((destination / self.RECOVERY).read_bytes() == (expected or recovery),
                                    f'{self.RECOVERY}: published bytes differ')
                    self.assertEqual((destination / 'probe.stderr').read_bytes(), b'@ROOT@/probe\n')

    def check_capture_refuses_invalid_streams_before_creating_destination(self):
        raw = self.SCRUBBED.replace(b'@BOOT_ID@', self.BOOT).replace(b'@FS_UUID@', self.DEVICE)
        cases = (
            ('missing', None, b'', b'missing successful recovery capture'),
            ('malformed', raw[:-3], b'', b'malformed recovery JSON'),
            ('bad boot', raw.replace(self.BOOT, b'unexpected-id'), b'', b'boot_id'),
            ('bad second device', raw.replace(b'"2":"' + self.DEVICE + b'"', b'"2":[]'),
             b'', b'devices value'),
            ('other recovery field', raw[:-2] + b', "other":"' + self.BOOT + b'"}\n',
             b'', b'UUID-shaped token remains'),
            ('other stream', raw, self.DEVICE, b'UUID-shaped token remains'),
        )
        for label, recovery, stderr, diagnostic in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as directory:
                staged = Path(directory) / 'staged'
                staged.mkdir()
                (staged / 'recover.pending.rc').write_bytes(b'0\n')
                if recovery is not None:
                    (staged / self.RECOVERY).write_bytes(recovery)
                (staged / 'probe.stderr').write_bytes(stderr)
                destination = Path(directory) / 'out'
                result = self.publish_example(staged, destination)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(destination.exists())
                self.assertFalse(bool(self.UUID.search(result.stdout + result.stderr)),
                                 'capture diagnostic leaked a UUID-shaped token')
                self.assertTrue(diagnostic in result.stderr, 'missing failure diagnostic')

    def test_every_capture_lists_its_command_and_status(self):
        rows = [line.split('\t') for line in (FIXTURES / 'capture.tsv').read_text().splitlines()[1:]]
        self.assertGreaterEqual(len(rows), 20)
        for name, status, _command in rows:
            with self.subTest(capture=name):
                self.assertEqual((FIXTURES / f'{name}.rc').read_text().strip(), status)

    def test_captures_hold_no_path_of_the_capturing_machine(self):
        for path in FIXTURES.iterdir():
            if path.name in ('PROVENANCE.md',):
                continue
            with self.subTest(capture=path.name):
                text = path.read_text()
                self.assertNotRegex(text, r'(?<![\w.@-])/home/')
                self.assertNotIn('linuxbrew', text)
                self.assertNotRegex(text, r'/tmp/onboard-capture')

        for check in (
            self.check_pinned_fixtures_are_scrubbed,
            self.check_recovery_guard_rejects_unscrubbed_or_malformed_json,
            self.check_capture_scrubs_staged_files,
            self.check_capture_refuses_invalid_streams_before_creating_destination,
        ):
            with self.subTest(check=check.__name__):
                check()

    def test_a_moved_file_differs_only_in_its_source_entry(self):
        # What the plan and `ls` say about the same target after the file moved
        # inside one source: the target and the source ID are equal.
        recorded = {t['target']: t['owner'] for t in
                    json.loads((FIXTURES / 'ls.added.json').read_text())['targets']}
        planned = {t['target']: t['owner'] for t in
                   json.loads((FIXTURES / 'plan.moved.json').read_text())['targets']}
        self.assertEqual(recorded.keys(), planned.keys())
        self.assertEqual(recorded['.bashrc']['source_id'], planned['.bashrc']['source_id'])
        self.assertNotEqual(recorded['.bashrc']['source_entry'], planned['.bashrc']['source_entry'])
        self.assertEqual(recorded['.zshrc'], planned['.zshrc'])


REAL_ENVMAKER = os.environ.get('ONBOARD_REAL_ENVMAKER', '')
REAL_STOW = Path('/opt/stow-2.4.1/bin/stow')


@unittest.skipUnless(REAL_ENVMAKER and (Path(REAL_ENVMAKER) / 'envmaker.sh').is_file()
                     and REAL_STOW.is_file(),
                     'set ONBOARD_REAL_ENVMAKER=DIR and install Stow 2.4.1 to run these')
class RealEnvmakerTests(unittest.TestCase):
    """The reviewed failures, reproduced with the real envmaker and Stow."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='dotfiles-onboard-real-')).resolve()
        self.addCleanup(shutil.rmtree, self.root)
        self.home = self.root / 'home'
        self.generic = self.home / 'dotfiles'
        for directory in ('common/base', 'common/replacement', 'parts', 'rules'):
            (self.generic / directory).mkdir(parents=True)
        (self.generic / 'parts/.gitkeep').write_text('')
        (self.generic / 'rules/.gitkeep').write_text('')
        (self.generic / 'common/base/.zshrc').write_text('# zshrc\n')
        shutil.copytree(ONBOARD, self.generic / 'onboard')
        self.registry = self.home / '.config/envmaker/config'
        self.env = {
            'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'LC_ALL': 'C',
            'HOME': str(self.home), 'ZDOTDIR': str(self.home), 'TMPDIR': str(self.root),
            'XDG_CONFIG_HOME': str(self.home / '.config'),
            'XDG_STATE_HOME': str(self.home / '.local/state'),
            'XDG_DATA_HOME': str(self.home / '.local/share'),
            'XDG_CACHE_HOME': str(self.home / '.cache'),
            'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_AUTHOR_NAME': 'Test', 'GIT_COMMITTER_NAME': 'Test',
            'GIT_AUTHOR_EMAIL': 'test@example.invalid',
            'GIT_COMMITTER_EMAIL': 'test@example.invalid',
            'ENVMAKER_DIR': REAL_ENVMAKER,
        }

    def run_script(self, name, *args):
        return subprocess.run(['bash', str(self.generic / 'onboard' / name), *args], env=self.env,
                              cwd=self.home, stdin=subprocess.DEVNULL, text=True,
                              capture_output=True, timeout=300)

    def ok(self, name, *args):
        result = self.run_script(name, *args)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def fails(self, name, *args):
        result = self.run_script(name, *args)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def test_a_new_file_and_a_moved_file_are_applied(self):
        self.ok('onboard.sh', '--yes')
        self.assertTrue((self.home / '.zshrc').is_symlink())
        (self.generic / 'common/base/.bashrc').write_text('# bashrc\n')
        self.assertIn('1 link changes are not applied yet', self.fails('04_apply.sh', '--status').stdout)
        result = self.ok('onboard.sh', '--yes')
        self.assertNotIn('Stage 4: done', result.stdout)
        self.assertTrue((self.home / '.bashrc').is_symlink())
        self.assertIn('Stage 4: done', self.ok('onboard.sh', '--yes').stdout)
        os.rename(self.generic / 'common/base/.bashrc', self.generic / 'common/replacement/.bashrc')
        self.assertIn('0 to add, 0 to remove, 1 to update', self.ok('04_apply.sh', '--dry-run').stdout)
        result = self.ok('04_apply.sh', '--yes')
        self.assertNotIn('Nothing to apply', result.stdout)
        self.assertTrue((self.home / '.bashrc').exists(), 'the link must not dangle')
        self.assertIn('Nothing to apply.', self.ok('04_apply.sh').stdout)

    def test_a_regular_file_in_the_way_stops_the_run_and_stays(self):
        (self.home / '.zshrc').write_text('mine\n')
        result = self.fails('onboard.sh', '--dry-run')
        self.assertIn('Target conflict; preserving replacement', result.stderr)
        self.assertFalse((self.home / '.zshrc').is_symlink())
        self.assertEqual((self.home / '.zshrc').read_text(), 'mine\n')

    def test_registry_lines_are_recognized_as_envmaker_does(self):
        self.ok('onboard.sh', '--yes')
        metadata = f'envmaker.{LOCATION_FIELD}="{Path(REAL_ENVMAKER).resolve()}"\n'
        for source in ('  source.generic = "$HOME/dotfiles"\n', 'source.generic="$HOME/dotfiles"'):
            original = metadata + source
            with self.subTest(original=original):
                self.registry.parent.mkdir(parents=True, exist_ok=True)
                self.registry.write_text(original)
                for name in ('dotfiles-personal',):
                    shutil.rmtree(self.home / name, ignore_errors=True)
                separator = '' if original.endswith('\n') else '\n'
                self.ok('05_add_personal.sh', '--yes')
                self.assertEqual(self.registry.read_text(),
                                 original + separator + 'source.personal="$HOME/dotfiles-personal"\n'
                                 'writer.default_source=personal\n')

    def test_a_different_directory_than_the_registered_one_is_refused(self):
        self.ok('onboard.sh', '--yes')
        registered = self.home / 'registered-personal'
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(registered)], env=self.env, check=True)
        original = ('source.generic="$HOME/dotfiles"\nsource.personal="$HOME/registered-personal"\n'
                    'writer.default_source=personal\n')
        self.registry.parent.mkdir(parents=True, exist_ok=True)
        self.registry.write_text(original)
        result = self.fails('05_add_personal.sh', '--yes', '--dir', str(self.home / 'new-personal'))
        self.assertIn('already points source.personal at', result.stderr)
        self.assertFalse((self.home / 'new-personal').exists())
        self.assertEqual(self.registry.read_text(), original)
        self.assertFalse(self.run_script('05_add_personal.sh', '--status', '--dir',
                                         str(self.home / 'new-personal')).returncode == 0)

    def test_a_path_the_config_cannot_hold_is_refused_before_anything_is_created(self):
        self.ok('onboard.sh', '--yes')
        self.registry.parent.mkdir(parents=True, exist_ok=True)
        original = 'source.generic="$HOME/dotfiles"\n'
        self.registry.write_text(original)
        target = self.home / 'personal\ncheckout'
        result = self.fails('05_add_personal.sh', '--yes', '--dir', str(target))
        self.assertIn('control character', result.stderr)
        self.assertFalse(target.exists())
        self.assertEqual(self.registry.read_text(), original)
        listed = subprocess.run(['bash', str(Path(REAL_ENVMAKER) / 'envmaker.sh'), 'listdirs'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(listed.returncode, 0, listed.stderr)

    def test_an_invalid_registry_is_refused_before_anything_is_created(self):
        self.ok('onboard.sh', '--yes')
        self.registry.parent.mkdir(parents=True, exist_ok=True)
        duplicate = 'source.generic="$HOME/dotfiles"\nsource.generic="$HOME/dotfiles"\n'
        self.registry.write_text(duplicate)
        result = self.fails('05_add_personal.sh', '--yes')
        self.assertIn('Duplicate source ID: generic', result.stderr)
        self.assertFalse((self.home / 'dotfiles-personal').exists())
        self.assertEqual(self.registry.read_text(), duplicate)
        # Complete registry that envmaker cannot use: no setup commit.
        registered = self.home / 'registered-personal'
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(registered)], env=self.env, check=True)
        broken = ('source.generic="$HOME/no-such-checkout"\nsource.personal="$HOME/registered-personal"\n'
                  'writer.default_source=personal\n')
        self.registry.write_text(broken)
        result = self.fails('05_add_personal.sh', '--yes')
        self.assertIn('Source directory not found (generic)', result.stderr)
        head = subprocess.run(['git', '-C', str(registered), 'rev-parse', '--verify', 'HEAD'],
                              env=self.env, capture_output=True)
        self.assertNotEqual(head.returncode, 0)
        self.assertFalse((registered / 'common').exists())
        self.assertEqual(self.registry.read_text(), broken)

    def test_existing_sources_keep_paths_that_envmaker_accepts(self):
        generic = self.home / 'Generic "Work"'
        self.generic.rename(generic)
        self.generic = generic
        personal = self.home / 'Personal\tWork'
        subprocess.run(['bash', str(Path(REAL_ENVMAKER) / 'envmaker.sh'), 'init', str(personal)],
                       env=self.env, check=True, stdout=subprocess.DEVNULL)
        self.registry.parent.mkdir(parents=True, exist_ok=True)
        metadata = f'envmaker.{LOCATION_FIELD}="{Path(REAL_ENVMAKER).resolve()}"\n'.encode()
        original = (metadata + b'source.generic=\'$HOME/Generic "Work"\'\n'
                    b'source.personal=\'$HOME/Personal\tWork\'\n'
                    b'writer.default_source=personal\n')
        self.registry.write_bytes(original)
        inventory = personal / 'docs/plans/public_release_inventory.json'

        self.ok('05_add_personal.sh', '--yes', '--dry-run')
        self.assertEqual(self.registry.read_bytes(), original)
        self.assertFalse(inventory.exists())
        self.assertFalse((self.home / '.zshrc').exists())

        self.ok('05_add_personal.sh', '--yes')
        self.assertEqual(self.registry.read_bytes(), original)
        self.assertTrue(inventory.is_file())
        self.assertTrue((self.home / '.zshrc').is_symlink())
        self.ok('05_add_personal.sh', '--status')

    def test_a_link_replaced_by_a_file_is_not_reported_as_done(self):
        (self.generic / 'common/base/.bashrc').write_text('# bashrc\n')
        self.ok('onboard.sh', '--yes')
        os.unlink(self.home / '.bashrc')
        (self.home / '.bashrc').write_text('mine\n')
        os.unlink(self.generic / 'common/base/.bashrc')
        result = self.fails('onboard.sh', '--yes')
        self.assertNotIn('Stage 4: done', result.stdout)
        self.assertNotIn('All set', result.stdout)
        self.assertIn('Target conflict; preserving replacement', result.stderr)
        self.assertEqual((self.home / '.bashrc').read_text(), 'mine\n')
        self.assertFalse((self.home / '.bashrc').is_symlink())


if __name__ == '__main__':
    unittest.main()
