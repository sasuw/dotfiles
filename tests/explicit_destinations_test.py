#!/usr/bin/env python3
"""Exercise editing entry points against separate disposable repositories.

Every run gets a private HOME, ZDOTDIR and XDG directories inside the fixture,
so no caller startup file or source registry is read.

The fixture repositories carry no export inventory and no public-export
marker, so their files are unclassified and an explicit write needs --public.
call() passes it unless public=False; GuardTests covers the default source
and the public guard with classified fixtures.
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
BIN = ROOT / 'common/bin/.bin'
PATH_REL = 'common/shellutil/.shellinclude/path_additions.sh'
ALIAS_REL = 'common/alias/.shellinclude/aliases.sh'


def zz_relative(script, source):
    if script == 'add_to_path.sh':
        return f'common/shellutil/.shellinclude/zz-{source}-paths.sh'
    return f'common/alias/.shellinclude/zz-{source}-aliases.sh'


def standard_relative(script):
    return PATH_REL if script == 'add_to_path.sh' else ALIAS_REL


class DestinationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='dotfiles-writer-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.root)
        self.home = self.root / 'home'
        self.home.mkdir()
        self.xdg_config = self.root / 'xdg-config'
        self.registry = self.xdg_config / 'envmaker/config'
        self.registry.parent.mkdir(parents=True)
        # Only the tool search path is inherited: HOME, startup files, every
        # XDG directory and Git configuration point into the fixture.
        self.env = {
            'PATH': os.environ.get('PATH', '/usr/bin:/bin'),
            'TMPDIR': os.environ.get('TMPDIR', '/tmp'),
            'LC_ALL': 'C',
            'HOME': str(self.home), 'ZDOTDIR': str(self.home),
            'XDG_CONFIG_HOME': str(self.xdg_config),
            'XDG_DATA_HOME': str(self.root / 'xdg-data'),
            'XDG_CACHE_HOME': str(self.root / 'xdg-cache'),
            'XDG_STATE_HOME': str(self.root / 'xdg-state'),
            'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_AUTHOR_NAME': 'Test', 'GIT_COMMITTER_NAME': 'Test',
            'GIT_AUTHOR_EMAIL': 'test@example.invalid',
            'GIT_COMMITTER_EMAIL': 'test@example.invalid',
        }
        self.layers = {}
        for name in ('base', 'company', 'project'):
            repo = self.root / name
            repo.mkdir()
            for relative in (PATH_REL, ALIAS_REL):
                path = repo / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('# fixture\n')
            self.git(repo, 'init', '-q')
            self.git(repo, 'add', '.')
            self.git(repo, 'commit', '-qm', 'fixture')
            self.layers[name] = repo
        remote = self.root / 'project-remote.git'
        subprocess.run(['git', 'init', '-q', '--bare', str(remote)], env=self.env, check=True)
        self.git(self.layers['project'], 'remote', 'add', 'origin', str(remote))
        (self.layers['company'] / 'escape').symlink_to(self.layers['base'])

    def test_nested_repository_is_a_different_layer(self):
        outer = self.layers['company']
        project = self.layers['project']
        nested = outer / 'nested-project'
        project.rename(nested)
        remote = self.root / 'project-remote.git'
        head = self.git(nested, 'rev-parse', 'HEAD')
        outer_head = self.git(outer, 'rev-parse', 'HEAD')
        outer_status = self.git(outer, 'status', '--porcelain')
        cases = [
            ('add_to_path.sh', PATH_REL, [self.home / 'private-tools']),
            ('add_function_for_cmd.sh', ALIAS_REL, ['fixture_cmd', 'print fixture']),
        ]
        for script, relative, args in cases:
            target = nested / relative
            original = target.read_bytes()
            for flags in ([], ['--dry-run'], ['--no-git']):
                with self.subTest(script=script, flags=flags):
                    result = self.call(script, *flags, '--layer-root', outer,
                                       '--file', target, *args)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('different Git repository', result.stderr)
                    self.assertEqual(target.read_bytes(), original)
                    self.assertEqual(self.git(nested, 'status', '--porcelain'), '')
                    self.assertEqual(self.git(nested, 'rev-parse', 'HEAD'), head)
                    self.assertEqual(self.git(outer, 'status', '--porcelain'), outer_status)
                    self.assertEqual(self.git(outer, 'rev-parse', 'HEAD'), outer_head)
                    self.assertEqual(self.git(remote, 'for-each-ref'), '')
            result = self.call(script, '--dry-run', '--layer-root', nested, *args)
            self.assertEqual(result.returncode, 0, result.stderr)

    def git(self, repo, *args):
        return subprocess.run(['git', '-C', str(repo), *args], env=self.env,
                              text=True, capture_output=True, check=True).stdout.strip()

    def call(self, script, *args, **kwargs):
        return self.run_writer(BIN / script, *args, **kwargs)

    def run_writer(self, path, *args, cwd=None, env=None, startup=False, public=True):
        # startup=True drops -f, so zsh reads the fixture ZDOTDIR/.zshenv.
        flags = [] if startup else ['-f']
        if public:
            args = ('--public', *args)
        return subprocess.run(['zsh', *flags, str(path), *map(str, args)],
                              env=self.env if env is None else env,
                              cwd=self.root if cwd is None else cwd,
                              stdin=subprocess.DEVNULL, text=True,
                              capture_output=True, timeout=60)

    def write_registry(self, *lines, newline=True):
        text = '\n'.join(str(line) for line in lines)
        self.registry.write_text(text + ('\n' if newline and lines else ''))

    def args_for(self, script, label='fixture'):
        if script == 'add_to_path.sh':
            return [self.home / f'{label}-tools']
        return [f'{label}_cmd', f'print {label}']

    def make_source(self, name, files, *, remote=False, writers=False):
        """Create a committed source repository on branch main."""
        repo = self.root / name
        repo.mkdir()
        for relative in files:
            path = repo / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f'# {name} {Path(relative).name}\n')
        if writers:
            library = repo / 'common/bin/.bin/lib'
            library.mkdir(parents=True)
            for script in ('add_to_path.sh', 'add_function_for_cmd.sh'):
                shutil.copy2(BIN / script, repo / 'common/bin/.bin' / script)
            shutil.copy2(BIN / 'lib/dotfiles_edit_lib.zsh', library)
        self.git(repo, 'init', '-q')
        self.git(repo, 'symbolic-ref', 'HEAD', 'refs/heads/main')
        self.git(repo, 'add', '.')
        self.git(repo, 'commit', '-qm', 'fixture')
        if remote:
            bare = self.root / f'{name}-remote.git'
            self.git(self.root, 'init', '-q', '--bare', str(bare))
            self.git(repo, 'remote', 'add', 'origin', str(bare))
            self.git(repo, 'push', '-q', 'origin', 'main')
        return repo

    def state(self, *repos, registry=False):
        """Files, raw index bytes, HEAD, index state and remote refs of each repository.

        The raw index is read first and Git runs without optional locks, so
        this snapshot never refreshes the index it compares.
        """
        result = {}
        for repo in repos:
            index = repo / '.git/index'
            raw_index = index.read_bytes() if index.is_file() else None
            files = {}
            for directory, subdirs, names in os.walk(repo):
                subdirs[:] = [d for d in subdirs if d != '.git']
                for name in names:
                    path = Path(directory) / name
                    files[str(path.relative_to(repo))] = (
                        os.readlink(path) if path.is_symlink() else path.read_bytes())
            remotes = {}
            for remote in self.git(repo, 'remote').split():
                url = self.git(repo, 'remote', 'get-url', remote)
                remotes[remote] = self.git(url, 'for-each-ref')
            result[str(repo)] = (files, raw_index, self.git(repo, 'rev-parse', 'HEAD'),
                                 self.git(repo, 'symbolic-ref', '-q', 'HEAD'),
                                 self.git(repo, '--no-optional-locks', 'status', '--porcelain'),
                                 self.git(repo, '--no-optional-locks', 'diff', '--cached',
                                          '--name-only'), remotes)
        if registry:
            result['registry'] = self.registry.read_bytes()
        return result

    def two_sources(self):
        """A generic source holding the writers, and a personal source."""
        generic = self.make_source('generic', [PATH_REL, ALIAS_REL], remote=True, writers=True)
        personal = self.make_source(
            'personal',
            [PATH_REL, ALIAS_REL, zz_relative('add_to_path.sh', 'personal'),
             zz_relative('add_function_for_cmd.sh', 'personal')],
            remote=True)
        self.write_registry(f'source.generic={generic}', f'source.personal={personal}')
        return generic, personal

    def test_explicit_destinations_and_mismatch(self):
        cases = [('add_to_path.sh', PATH_REL, [self.home / 'private-tools']),
                 ('add_function_for_cmd.sh', ALIAS_REL, ['fixture_cmd', 'print fixture'])]
        for script, relative, args in cases:
            with self.subTest(script=script):
                snapshots = {name: (repo / relative).read_bytes()
                             for name, repo in self.layers.items()}
                heads = {name: self.git(repo, 'rev-parse', 'HEAD')
                         for name, repo in self.layers.items()}
                states = {name: self.git(repo, 'status', '--porcelain')
                          for name, repo in self.layers.items()}
                mismatch = self.call(script, '--layer-root', self.layers['company'],
                                     '--file', self.layers['base'] / relative, *args)
                self.assertNotEqual(mismatch.returncode, 0)
                escaped = self.call(script, '--no-git', '--layer-root', self.layers['company'],
                                    '--file', self.layers['company'] / 'escape' / relative, *args)
                self.assertNotEqual(escaped.returncode, 0)
                ambiguous = self.call(script, *args)
                self.assertNotEqual(ambiguous.returncode, 0)
                preview = self.call(script, '--no-git', '--dry-run', '--layer-root',
                                    self.layers['project'], *args)
                self.assertEqual(preview.returncode, 0, preview.stderr)
                git_preview = self.call(script, '--dry-run', '--layer-root',
                                        self.layers['project'], *args)
                self.assertEqual(git_preview.returncode, 0, git_preview.stderr)
                self.assertIn('Would stage and commit', git_preview.stdout)
                refs = subprocess.run(['git', '--git-dir', str(self.root / 'project-remote.git'),
                                       'for-each-ref'], env=self.env, text=True,
                                      capture_output=True, check=True)
                self.assertEqual(refs.stdout, '')
                for name, repo in self.layers.items():
                    self.assertEqual((repo / relative).read_bytes(), snapshots[name])
                    self.assertEqual(self.git(repo, 'rev-parse', 'HEAD'), heads[name])
                    self.assertEqual(self.git(repo, 'status', '--porcelain'), states[name])
                saved = self.call(script, '--no-git', '--layer-root', self.layers['company'], *args)
                self.assertEqual(saved.returncode, 0, saved.stderr)
                self.assertNotEqual((self.layers['company'] / relative).read_bytes(),
                                    snapshots['company'])
                self.assertEqual((self.layers['base'] / relative).read_bytes(), snapshots['base'])
                self.assertEqual((self.layers['project'] / relative).read_bytes(), snapshots['project'])
                saved_project = self.call(script, '--no-git', '--layer-root',
                                          self.layers['project'], *args)
                self.assertEqual(saved_project.returncode, 0, saved_project.stderr)
                self.assertNotEqual((self.layers['project'] / relative).read_bytes(),
                                    snapshots['project'])
                for name, repo in self.layers.items():
                    self.assertEqual(self.git(repo, 'rev-parse', 'HEAD'), heads[name])
                    self.assertEqual(self.git(repo, 'diff', '--cached', '--name-only'), '')

    def test_source_usage_errors(self):
        """Repeated, empty, invalid or combined --source is a usage error."""
        generic, personal = self.two_sources()
        before = self.state(generic, personal, registry=True)
        for script in ('add_to_path.sh', 'add_function_for_cmd.sh'):
            for options, text in [
                (['--source', 'personal', '--source', 'generic'], 'more than once'),
                (['--source=personal', '--source', 'personal'], 'more than once'),
                (['--source', ''], 'source is empty'),
                (['--source='], 'source is empty'),
                (['--source', 'personal=' + str(personal)], 'invalid source ID'),
                (['--source=a=b'], 'invalid source ID'),
                (['--source', '-personal'], 'invalid source ID'),
                (['--source', 'pers onal'], 'invalid source ID'),
                (['--source', 'personal', '--layer-root', personal], 'cannot be combined'),
                (['--layer-root', personal, '--source', 'personal'], 'cannot be combined'),
                (['--layer-root', personal, '--source=personal'], 'cannot be combined'),
            ]:
                for flags in ([], ['--dry-run'], ['--no-git']):
                    with self.subTest(script=script, options=options, flags=flags):
                        result = self.call(script, *flags, *options, *self.args_for(script))
                        self.assertEqual(result.returncode, 2, result.stderr)
                        self.assertIn(text, result.stderr)
                        self.assertEqual(self.state(generic, personal, registry=True), before)
            with self.subTest(script=script, options='--source without a value'):
                result = self.call(script, '--source')
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn('needs a source ID', result.stderr)

    def test_no_implicit_destination_with_registry(self):
        """I1: without writer.default_source, a registry selects no source."""
        generic, personal = self.two_sources()
        before = self.state(generic, personal, registry=True)
        for script in ('add_to_path.sh', 'add_function_for_cmd.sh'):
            for flags in ([], ['--dry-run'], ['--no-git'], ['--dry-run', '--no-git']):
                with self.subTest(script=script, flags=flags):
                    result = self.call(script, *flags, *self.args_for(script))
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn('specify --layer-root, --source or --file', result.stderr)
                    self.assertEqual(self.state(generic, personal, registry=True), before)

    def test_source_selects_only_the_registered_root(self):
        """I2: stowed from generic, --source writes, commits and pushes only there."""
        generic, personal = self.two_sources()
        stowed = self.home / '.bin'
        stowed.mkdir()
        for script in ('add_to_path.sh', 'add_function_for_cmd.sh'):
            (stowed / script).symlink_to(generic / 'common/bin/.bin' / script)
        for script in ('add_to_path.sh', 'add_function_for_cmd.sh'):
            for selected, other, relative in (
                    (personal, generic, zz_relative(script, 'personal')),
                    (generic, personal, standard_relative(script))):
                with self.subTest(script=script, source=selected.name):
                    other_before = self.state(other)
                    head = self.git(selected, 'rev-parse', 'HEAD')
                    original = (selected / relative).read_bytes()
                    result = self.run_writer(stowed / script, '--source', selected.name,
                                             *self.args_for(script, selected.name))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(f'Appended to {selected / relative}', result.stdout)
                    self.assertNotEqual((selected / relative).read_bytes(), original)
                    self.assertEqual(self.git(selected, 'rev-parse', 'HEAD~1'), head)
                    self.assertEqual(
                        self.git(selected, 'diff-tree', '--no-commit-id', '--name-only', '-r', 'HEAD'),
                        relative)
                    self.assertEqual(self.git(selected, 'status', '--porcelain'), '')
                    remote = self.root / f'{selected.name}-remote.git'
                    self.assertEqual(self.git(remote, 'rev-parse', 'main'),
                                     self.git(selected, 'rev-parse', 'HEAD'))
                    self.assertEqual(self.state(other), other_before)

    def test_source_default_includes(self):
        """zz-<ID>-* wins, the standard include is the fallback, else refusal."""
        both = self.make_source('both', [PATH_REL, ALIAS_REL, zz_relative('add_to_path.sh', 'both'),
                                         zz_relative('add_function_for_cmd.sh', 'both')])
        standard = self.make_source('standard', [PATH_REL, ALIAS_REL])
        only_zz = self.make_source('only-zz', [zz_relative('add_to_path.sh', 'only-zz'),
                                               zz_relative('add_function_for_cmd.sh', 'only-zz')])
        # A zz file named after another ID is not this source's include.
        neither = self.make_source('neither', [zz_relative('add_to_path.sh', 'other'),
                                               zz_relative('add_function_for_cmd.sh', 'other')])
        self.write_registry(*(f'source.{repo.name}={repo}'
                              for repo in (both, standard, only_zz, neither)))
        for script in ('add_to_path.sh', 'add_function_for_cmd.sh'):
            for repo, relative in ((both, zz_relative(script, 'both')),
                                   (standard, standard_relative(script)),
                                   (only_zz, zz_relative(script, 'only-zz'))):
                with self.subTest(script=script, source=repo.name):
                    result = self.call(script, '--dry-run', '--no-git', '--source', repo.name,
                                       *self.args_for(script))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(f'Would append to {repo / relative}:', result.stdout)
            with self.subTest(script=script, source='neither'):
                before = self.state(neither)
                result = self.call(script, '--no-git', '--source', 'neither',
                                   *self.args_for(script))
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(str(neither / zz_relative(script, 'neither')), result.stderr)
                self.assertIn(str(neither / standard_relative(script)), result.stderr)
                self.assertIn('--file', result.stderr)
                self.assertEqual(self.state(neither), before)
            with self.subTest(script=script, layer_root='both'):
                result = self.call(script, '--dry-run', '--no-git', '--layer-root', both,
                                   *self.args_for(script))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'Would append to {both / standard_relative(script)}:',
                              result.stdout)
            with self.subTest(script=script, explicit_file='neither'):
                target = neither / zz_relative(script, 'other')
                result = self.call(script, '--dry-run', '--no-git', '--source', 'neither',
                                   '--file', target, *self.args_for(script))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'Would append to {target}:', result.stdout)

    def test_registry_is_data(self):
        """I3: values are never evaluated, globbed or expanded beyond HOME."""
        decoy = self.root / 'workdir'
        decoy.mkdir()
        # A glob or a ~user / $OTHER expansion would turn these into
        # existing directories; every one must stay literal and missing.
        (decoy / 'only-directory').mkdir()
        other = self.root / 'other-dir'
        (other / 'dir').mkdir(parents=True)
        startup = self.root / 'startup'
        startup.mkdir()
        (startup / '.zshenv').write_text('setopt GLOB_SUBST SH_WORD_SPLIT\n')
        hostile_env = dict(self.env, ZDOTDIR=str(startup), OTHER=str(other))
        # The hostile options must really reach a zsh started without -f.
        probe = subprocess.run(['zsh', '-c', '[[ -o globsubst && -o shwordsplit ]]'],
                               env=hostile_env, cwd=decoy, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=30)
        self.assertEqual(probe.returncode, 0, probe.stderr)
        marker = self.root / 'MARKER'
        entries = ['"$(touch MARKER)"', "'$(touch MARKER)'", '$(touch MARKER)',
                   '`touch MARKER`', '$OTHER/dir', '${OTHER}/dir', '~root', '~root/',
                   '*', 'only-*', '$HOME/../other-dir/*', '~"/x"', '$HOMEX', '~x']
        layer = self.layers['company']
        before = self.state(layer)
        for entry in entries:
            self.write_registry(f'source.x={entry}')
            for script in ('add_to_path.sh', 'add_function_for_cmd.sh'):
                for startup_files in (False, True):
                    with self.subTest(entry=entry, script=script, startup=startup_files):
                        result = self.call(script, '--no-git', '--source', 'x',
                                           *self.args_for(script), cwd=decoy,
                                           env=hostile_env, startup=startup_files)
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertIn('source directory not found (x)', result.stderr)
                        self.assertFalse(marker.exists())
                        self.assertFalse((decoy / 'MARKER').exists())
                        self.assertFalse((self.home / 'MARKER').exists())
                        self.assertEqual(self.state(layer), before)
        # Positive control: only a leading ~, $HOME or ${HOME} expands.
        selected = self.make_source('home-source', [PATH_REL, ALIAS_REL])
        (self.home / 'linked').symlink_to(selected)
        for entry in ('~/linked', '$HOME/linked', '${HOME}/linked', '"~/linked"',
                      "'$HOME/linked'", f'  {selected}  '):
            self.write_registry(f'  source.home = {entry}', newline=False)
            for script in ('add_to_path.sh', 'add_function_for_cmd.sh'):
                for startup_files in (False, True):
                    with self.subTest(entry=entry, script=script, startup=startup_files):
                        result = self.call(script, '--dry-run', '--no-git', '--source', 'home',
                                           *self.args_for(script), cwd=decoy,
                                           env=hostile_env, startup=startup_files)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertIn(f'Would append to {selected / standard_relative(script)}:',
                                      result.stdout)

    def test_malformed_registry_fails_closed(self):
        """I4: every malformed registry exits non-zero and changes nothing."""
        first = self.make_source('first', [PATH_REL, ALIAS_REL], remote=True)
        second = self.make_source('second', [PATH_REL, ALIAS_REL], remote=True)
        link = self.root / 'first-link'
        link.symlink_to(first)
        malformed = {
            'mixed legacy and source': ([f'dotfiles_dir={first}', f'source.first={first}'],
                                        'cannot mix'),
            'source before legacy': ([f'source.first={first}', f'{second}'], 'cannot mix'),
            'duplicate ID': ([f'source.first={first}', f'source.first={second}'],
                             'duplicate source ID'),
            'repeated physical root': ([f'source.first={first}', f'source.second={link}'],
                                       'repeated physical source root'),
            'missing directory': ([f'source.first={self.root / "absent"}'],
                                  'source directory not found'),
            'unmatched quote': ([f'source.first="{first}'], 'unmatched source path quote'),
            'mismatched quotes': ([f'source.first="{first}\''], 'unmatched source path quote'),
            'lone quote': (['source.first="'], 'unmatched source path quote'),
            'empty path': (['source.first='], 'empty source path'),
            'empty quoted path': (['source.first=""'], 'empty source path'),
            'invalid ID': ([f'source.bad.id={first}'], 'invalid source ID'),
            'empty ID': ([f'source.={first}'], 'invalid source ID'),
            'ID with a leading dash': ([f'source.-first={first}'], 'invalid source ID'),
            'empty file': ([], 'no source registered'),
            'comment-only file': (['# comment', '   ', '\t# indented'], 'no source registered'),
            'unrelated keys only': (['theme=dark'], 'no source registered'),
        }
        before = self.state(first, second)
        for label, (lines, text) in malformed.items():
            self.write_registry(*lines)
            for script in ('add_to_path.sh', 'add_function_for_cmd.sh'):
                for flags in ([], ['--dry-run'], ['--no-git']):
                    with self.subTest(case=label, script=script, flags=flags):
                        result = self.call(script, *flags, '--source', 'first',
                                           *self.args_for(script))
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertIn(text, result.stderr)
                        self.assertEqual(self.state(first, second), before)
        self.registry.unlink()
        self.registry.mkdir()
        for script in ('add_to_path.sh', 'add_function_for_cmd.sh'):
            with self.subTest(case='registry is a directory', script=script):
                result = self.call(script, '--no-git', '--source', 'first', *self.args_for(script))
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('not a readable file', result.stderr)
        self.registry.rmdir()
        refusals = {
            'registry missing': (None, 'requires a source registry'),
            'legacy dotfiles_dir': ([f'dotfiles_dir={first}'], 'requires stack configuration'),
            'legacy dotfile_dir': ([f'dotfile_dir="{first}"'], 'requires stack configuration'),
            'legacy bare path': ([str(first)], 'requires stack configuration'),
            'unknown ID': ([f'source.second={second}'], 'unknown destination source: first'),
        }
        for label, (lines, text) in refusals.items():
            if lines is None:
                self.assertFalse(self.registry.exists())
            else:
                self.write_registry(*lines)
            for script in ('add_to_path.sh', 'add_function_for_cmd.sh'):
                for flags in ([], ['--dry-run'], ['--no-git']):
                    with self.subTest(case=label, script=script, flags=flags):
                        result = self.call(script, *flags, '--source', 'first',
                                           *self.args_for(script))
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertIn(text, result.stderr)
                        self.assertEqual(self.state(first, second), before)

    def test_symlink_parent_paths_resolve_like_cd(self):
        """LINK/../NAME resolves like cd -L + pwd -P, never to a missing path."""
        deep = self.root / 'deep'
        (deep / 'x').mkdir(parents=True)
        (self.root / 'linkx').symlink_to(deep / 'x')
        physical = self.make_source('deep/lexsrc', [PATH_REL, ALIAS_REL])
        spelled = f'{self.root}/linkx/../lexsrc'
        # The lexical form is missing; only the physical one exists.
        self.assertFalse((self.root / 'lexsrc').exists())
        self.assertTrue(Path(spelled).is_dir())
        for script in ('add_to_path.sh', 'add_function_for_cmd.sh'):
            target = physical / standard_relative(script)
            self.write_registry(f'source.x={spelled}')
            with self.subTest(script=script, case='--source'):
                result = self.call(script, '--dry-run', '--no-git', '--source', 'x',
                                   *self.args_for(script))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'Would append to {target}:', result.stdout)
            with self.subTest(script=script, case='repeated physical root'):
                self.write_registry(f'source.plain={physical}', f'source.x={spelled}')
                before = self.state(physical)
                result = self.call(script, '--no-git', '--source', 'x', *self.args_for(script))
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('repeated physical source root (x)', result.stderr)
                self.assertEqual(self.state(physical), before)
            with self.subTest(script=script, case='--layer-root'):
                self.write_registry(f'source.x={spelled}')
                result = self.call(script, '--dry-run', '--no-git', '--layer-root', spelled,
                                   *self.args_for(script))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'Would append to {target}:', result.stdout)
        # --file: the physical target is used; inside a root it must stay there.
        elsewhere = self.root / 'elsewhere'
        (elsewhere / 'sub').mkdir(parents=True)
        outside = elsewhere / 'outside.sh'
        outside.write_text('# outside\n')
        (physical / 'link').symlink_to(elsewhere / 'sub')
        spelled_file = f'{physical}/link/../outside.sh'
        self.assertFalse((physical / 'outside.sh').exists())
        self.write_registry(f'source.x={physical}')
        for script in ('add_to_path.sh', 'add_function_for_cmd.sh'):
            for destination in (['--layer-root', physical], ['--source', 'x']):
                with self.subTest(script=script, destination=destination[0]):
                    result = self.call(script, '--no-git', *destination, '--file', spelled_file,
                                       *self.args_for(script))
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn('outside the selected layer root', result.stderr)
                    self.assertEqual(outside.read_text(), '# outside\n')
                    self.assertFalse((physical / 'outside.sh').exists())
            with self.subTest(script=script, destination='--file alone'):
                result = self.call(script, '--dry-run', '--no-git', '--file', spelled_file,
                                   *self.args_for(script))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'Would append to {outside}:', result.stdout)

    def test_physically_missing_names_are_refused(self):
        """A name that fails kernel resolution is refused, even if its lexical form exists."""
        source = self.make_source('dsrc', [PATH_REL, ALIAS_REL, 'f.sh'])
        (self.root / 'dangle').symlink_to(self.root / 'nonexistent')
        (source / 'dangle').symlink_to(self.root / 'nonexistent')
        # LINK/../LINK2/DIR: lexically linky/z (exists), physically real/linky/z (missing).
        (self.root / 'real/x').mkdir(parents=True)
        (self.root / 'linkx').symlink_to(self.root / 'real/x')
        (self.root / 'real/y2').mkdir(parents=True)
        (self.root / 'linky').symlink_to(self.root / 'real/y2')
        chained = self.make_source('real/y2/z', [PATH_REL, ALIAS_REL])
        dangling_root = f'{self.root}/dangle/../dsrc'
        chained_root = f'{self.root}/linkx/../linky/z'
        dangling_file = f'{source}/dangle/../f.sh'
        for spelled in (dangling_root, chained_root, dangling_file):
            self.assertFalse(os.path.exists(spelled), spelled)
        self.assertTrue(Path(os.path.normpath(dangling_root)).is_dir())
        self.assertTrue(Path(os.path.normpath(chained_root)).is_dir())
        self.assertTrue(Path(os.path.normpath(dangling_file)).is_file())
        before = self.state(source, chained)
        for script in ('add_to_path.sh', 'add_function_for_cmd.sh'):
            for spelled in (dangling_root, chained_root):
                for flags in ([], ['--dry-run'], ['--no-git']):
                    with self.subTest(script=script, source=spelled, flags=flags):
                        self.write_registry(f'source.x={spelled}')
                        result = self.call(script, *flags, '--source', 'x', *self.args_for(script))
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertIn('source directory not found (x)', result.stderr)
                        self.assertEqual(self.state(source, chained), before)
            self.registry.unlink()
            for options, text in (
                    (['--layer-root', dangling_root], 'layer root must be an existing directory'),
                    (['--layer-root', chained_root], 'layer root must be an existing directory'),
                    (['--file', dangling_file], 'file not found'),
                    (['--layer-root', source, '--file', dangling_file], 'file not found')):
                for flags in ([], ['--dry-run'], ['--no-git']):
                    with self.subTest(script=script, options=options, flags=flags):
                        result = self.call(script, *flags, *options, *self.args_for(script))
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertIn(text, result.stderr)
                        self.assertEqual(self.state(source, chained), before)

    def include_tree(self, relative):
        """A directory with both standard includes, outside any repository."""
        tree = self.root / relative
        for include in (PATH_REL, ALIAS_REL):
            path = tree / include
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('# include\n')
        return tree

    def restrict(self, path, mode):
        """Set a mode and restore it before the fixture is removed."""
        self.addCleanup(os.chmod, path, 0o700)
        os.chmod(path, mode)

    def bash_cd(self, name, cwd, env):
        """The root Bash gives for [[ -d NAME ]] && cd -- NAME && pwd -P, or None."""
        result = subprocess.run(
            ['bash', '-c', '[[ -d "$1" ]] && CDPATH= cd -- "$1" && pwd -P && printf x',
             'bash_cd', name],
            env=env, cwd=cwd, stdin=subprocess.DEVNULL, text=True,
            capture_output=True, timeout=30)
        if result.returncode != 0:
            return None
        resolved = result.stdout[:-2]
        # Bash keeps a leading // of NAME in its logical directory. The kernel,
        # and so the writers, name the same directory with one slash.
        if resolved.startswith('//') and not resolved.startswith('///'):
            resolved = resolved[1:]
        return resolved

    def test_directory_names_resolve_like_bash_cd(self):
        """A root is what Bash cd -- NAME && pwd -P gives, or it is refused."""
        tree = self.root / 'tree'
        (tree / 'real/x').mkdir(parents=True)
        (tree / 'linkx').symlink_to(tree / 'real/x')
        # Lexical and physical forms both exist: Bash takes the lexical one.
        self.include_tree('tree/both')
        self.include_tree('tree/real/both')
        # Only the physical form exists.
        self.include_tree('tree/real/only')
        # Lexically tree/mixed/z (through a link), but tree/mixed/qq is
        # missing there, so Bash has no lexical path and goes physically.
        self.include_tree('tree/real/y2/z')
        (tree / 'mixed').symlink_to(tree / 'real/y2')
        (tree / 'linky').symlink_to(tree / 'real/y2')
        (tree / 'real/mixed/qq').mkdir(parents=True)
        self.include_tree('tree/real/mixed/z')
        # The lexical form exists but cannot be entered.
        (tree / 'locked').mkdir()
        self.include_tree('tree/real/locked')
        (tree / 'dangle').symlink_to(tree / 'nonexistent')
        (tree / 'loop').symlink_to('loop')
        (tree / 'afile').write_text('# file\n')
        (tree / 'filelink').symlink_to(tree / 'afile')
        self.include_tree('tree/rel/target')
        (tree / 'rel/rlink').symlink_to('target')
        self.include_tree('tree/two words')
        self.include_tree('tree/tab\tdir')
        # A glob would turn the first name into the second.
        self.include_tree('tree/gl*b[a]?')
        self.include_tree('tree/glxbax')
        self.include_tree('tree/-')
        self.include_tree('tree/+1')
        self.include_tree('tree/-2')
        for name in ('nox', 'none', 'nor', 'enter', 'noxparent/child'):
            self.include_tree(f'tree/perm/{name}')
        self.restrict(tree / 'locked', 0o000)
        self.restrict(tree / 'perm/nox', 0o600)
        self.restrict(tree / 'perm/none', 0o000)
        self.restrict(tree / 'perm/nor', 0o300)
        self.restrict(tree / 'perm/enter', 0o100)
        self.restrict(tree / 'perm/noxparent', 0o600)
        logical = dict(self.env, PWD=str(tree / 'linkx'))
        shapes = [(name, tree, self.env) for name in (
            f'{tree}/both', f'{tree}/both/', f'{tree}/both/.', f'{tree}/both//',
            f'{tree}//real//both', f'{tree}/./both/./.', f'/{tree}/both',
            f'{tree}/linkx', f'{tree}/linkx/', f'{tree}/linkx/..',
            f'{tree}/linkx/../both', f'{tree}/linkx/../only',
            f'{tree}/linkx/../../both', f'{tree}/linkx/..//../tree/both',
            f'{tree}/real/x/..//../both', f'{tree}/real/x/../..//real/../both',
            f'{tree}/linkx/../mixed/qq/../z', f'{tree}/linkx/../mixed/z',
            f'{tree}/linkx/../linky/z', f'{tree}/mixed/z', f'{tree}/mixed/../both',
            f'{tree}/linkx/../locked', f'{tree}/locked', f'{tree}/locked/..',
            f'{tree}/dangle', f'{tree}/dangle/../both', f'{tree}/loop',
            f'{tree}/loop/../both', f'{tree}/afile', f'{tree}/afile/../both',
            f'{tree}/filelink', f'{tree}/missing', f'{tree}/missing/../both',
            f'{tree}/rel/rlink', f'{tree}/rel/rlink/../target', f'{tree}/rel/rlink/..',
            f'{tree}/two words', f'{tree}/tab\tdir', f'{tree}/gl*b[a]?', f'{tree}/gl*',
            f'{tree}/perm/nox', f'{tree}/perm/none', f'{tree}/perm/nor',
            f'{tree}/perm/enter', f'{tree}/perm/noxparent/child',
            f'{tree}/perm/nox/..', f'{tree}/perm/nox/../nor',
            f'{tree}/both' + '/.' * 1900, f'{tree}/both' + '/.' * 2100,
            f'{tree}/' + 'n' * 256,
            'both', './both', 'linkx/../both', 'linkx/../only', 'real/x/../../both',
            '-', './-', '+1', '-2', '.', '..', 'both/..', 'missing')]
        shapes += [(name, tree / 'linkx', logical) for name in (
            '..', '../both', '../only', '../../tree/both', '.', '../x', '../real/both')]
        expected = {}
        for name, cwd, env in shapes:
            expected[(name, str(cwd))] = self.bash_cd(name, cwd, env)

        def root_of(name, cwd=tree):
            return expected[(name, str(cwd))]

        # The fixture is only meaningful if Bash decides these as designed.
        self.assertEqual(root_of(f'{tree}/linkx/../both'), f'{tree}/both')
        self.assertEqual(root_of(f'{tree}/linkx/../only'), f'{tree}/real/only')
        self.assertEqual(root_of(f'{tree}/linkx/../mixed/qq/../z'), f'{tree}/real/mixed/z')
        self.assertEqual(root_of(f'{tree}/real/x/..//../both'), f'{tree}/both')
        self.assertEqual(root_of(f'/{tree}/both'), f'{tree}/both')
        self.assertEqual(root_of('../both', tree / 'linkx'), f'{tree}/both')
        self.assertEqual(root_of('../only', tree / 'linkx'), f'{tree}/real/only')
        self.assertEqual(root_of(f'{tree}/both' + '/.' * 1900), f'{tree}/both')
        for name in (f'{tree}/dangle/../both', f'{tree}/linkx/../linky/z', f'{tree}/loop',
                     f'{tree}/afile', f'{tree}/both' + '/.' * 2100, f'{tree}/gl*', '-'):
            self.assertIsNone(root_of(name), name)
        if os.geteuid() != 0:
            self.assertEqual(root_of(f'{tree}/linkx/../locked'), f'{tree}/real/locked')
            self.assertEqual(root_of(f'{tree}/perm/nor'), f'{tree}/perm/nor')
            self.assertEqual(root_of(f'{tree}/perm/enter'), f'{tree}/perm/enter')
            for name in (f'{tree}/perm/nox', f'{tree}/perm/none', f'{tree}/locked',
                         f'{tree}/perm/noxparent/child'):
                self.assertIsNone(root_of(name), name)
        accepted = sum(root is not None for root in expected.values())
        self.assertGreater(accepted, 30)
        self.assertGreater(len(expected) - accepted, 15)

        for script in ('add_to_path.sh', 'add_function_for_cmd.sh'):
            relative = standard_relative(script)
            scans = script == 'add_function_for_cmd.sh'
            for name, cwd, env in shapes:
                root = expected[(name, str(cwd))]
                include = None if root is None else f'{root}/{relative}'
                short = name if len(name) < 200 else f'{name[:80]}...({len(name)})'
                with self.subTest(script=script, option='--layer-root', name=short, cwd=cwd.name):
                    if self.registry.exists():
                        self.registry.unlink()
                    result = self.call(script, '--dry-run', '--no-git', '--layer-root', name,
                                       *self.args_for(script), cwd=cwd, env=env)
                    if root is None:
                        self.assertEqual(result.returncode, 1, result.stdout)
                        self.assertIn('layer root must be an existing directory', result.stderr)
                    elif scans and not os.access(root, os.R_OK):
                        # A selected root that cannot be listed would leave
                        # the duplicate scan incomplete.
                        self.assertEqual(result.returncode, 1, result.stdout)
                        self.assertIn('duplicate scan is incomplete: directory needs read and '
                                      f'search permission: {root}', result.stderr)
                    elif os.path.isfile(include):
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertIn(f'Would append to {include}:', result.stdout)
                    else:
                        self.assertEqual(result.returncode, 1, result.stdout)
                        self.assertIn(f'file not found: {include}', result.stderr)
                with self.subTest(script=script, option='--source', name=short, cwd=cwd.name):
                    self.write_registry(f'source.x={name}')
                    result = self.call(script, '--dry-run', '--no-git', '--source', 'x',
                                       *self.args_for(script), cwd=cwd, env=env)
                    if root is None:
                        exists = os.path.isdir(os.path.join(cwd, name))
                        text = 'cannot be entered (x)' if exists else 'not found (x)'
                        self.assertEqual(result.returncode, 1, result.stdout)
                        self.assertIn(f'source directory {text}: {name}', result.stderr)
                    elif scans and not os.access(root, os.R_OK):
                        self.assertEqual(result.returncode, 1, result.stdout)
                        self.assertIn(f'source directory is not readable: {root}', result.stderr)
                    elif os.path.isfile(include):
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertIn(f'Would append to {include}:', result.stdout)
                    else:
                        self.assertEqual(result.returncode, 1, result.stdout)
                        self.assertIn('has no include', result.stderr)
                        self.assertIn(f'nor {include} exists', result.stderr)

    def test_unsearchable_and_unreadable_paths_fail_closed(self):
        """A root that cannot be entered, or scanned, and an unreadable FILE are refused."""
        if os.geteuid() == 0:
            self.skipTest('permission bits do not restrict the superuser')
        target = self.make_source('target', [PATH_REL, ALIAS_REL, 'sub/f.sh', 'plain.sh'],
                                  remote=True)
        locked = self.make_source('locked', [PATH_REL, ALIAS_REL])
        self.addCleanup(os.chmod, locked, 0o700)
        self.addCleanup(os.chmod, target / 'sub', 0o700)
        self.addCleanup(os.chmod, target / 'plain.sh', 0o600)
        before = self.state(target, locked)
        scripts = ('add_to_path.sh', 'add_function_for_cmd.sh')
        all_flags = ([], ['--dry-run'], ['--no-git'])

        def refused(script, flags, options, text):
            result = self.call(script, *flags, *options, *self.args_for(script))
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn(text, result.stderr)

        def unchanged():
            os.chmod(locked, 0o700)
            os.chmod(target / 'sub', 0o700)
            os.chmod(target / 'plain.sh', 0o600)
            self.assertEqual(self.state(target, locked), before)

        # No search permission: envmaker refuses the registry (its cd fails).
        for mode in (0o600, 0o000, 0o200, 0o400):
            for script in scripts:
                for flags in all_flags:
                    with self.subTest(mode=oct(mode), script=script, flags=flags):
                        os.chmod(locked, mode)
                        self.write_registry(f'source.x={locked}')
                        refused(script, flags, ['--source', 'x'],
                                f'source directory cannot be entered (x): {locked}')
                        # One bad entry invalidates the registry for every source.
                        self.write_registry(f'source.target={target}', f'source.x={locked}')
                        refused(script, flags, ['--source', 'target'],
                                f'source directory cannot be entered (x): {locked}')
                        self.registry.unlink()
                        refused(script, flags, ['--layer-root', locked],
                                'layer root must be an existing directory')
                        refused(script, flags, ['--file', locked / standard_relative(script)],
                                'file not found')
                        unchanged()
            # The scan of add_function_for_cmd.sh needs every registered root.
            for options in (['--layer-root', target],
                            ['--file', target / ALIAS_REL],
                            ['--layer-root', target, '--file', target / ALIAS_REL]):
                for registry in ([f'source.target={target}', f'source.x={locked}'],
                                 [f'dotfiles_dir={locked}']):
                    for flags in all_flags:
                        with self.subTest(mode=oct(mode), options=options[0], flags=flags,
                                          registry=registry[-1].split('=')[0]):
                            os.chmod(locked, mode)
                            self.write_registry(*registry)
                            refused('add_function_for_cmd.sh', flags, options,
                                    'the duplicate check cannot cover all sources')
                            unchanged()
        # Search permission without read permission: envmaker accepts the root,
        # but its shell files cannot be listed, so the scan refuses it.
        for mode in (0o300, 0o100):
            for registry in ([f'source.target={target}', f'source.x={locked}'],
                             [f'dotfiles_dir={locked}']):
                stack = registry[0].startswith('source.')
                destinations = [['--layer-root', target], ['--file', target / ALIAS_REL]]
                if stack:
                    destinations += [['--source', 'target'], ['--source', 'x']]
                for options in destinations:
                    for flags in all_flags:
                        with self.subTest(mode=oct(mode), options=options, flags=flags,
                                          stack=stack):
                            os.chmod(locked, mode)
                            self.write_registry(*registry)
                            refused('add_function_for_cmd.sh', flags, options,
                                    'the duplicate check cannot cover all sources: '
                                    f'source directory is not readable: {locked}')
                            unchanged()
            with self.subTest(mode=oct(mode), script='add_to_path.sh'):
                # No scan there: the root resolves exactly as in envmaker.
                os.chmod(locked, mode)
                self.write_registry(f'source.target={target}', f'source.x={locked}')
                result = self.call('add_to_path.sh', '--dry-run', '--no-git', '--source', 'x',
                                   *self.args_for('add_to_path.sh'))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'Would append to {locked / PATH_REL}:', result.stdout)
                unchanged()
        self.registry.unlink()
        # FILE: its directory must be searchable and FILE itself readable.
        for script in scripts:
            for flags in all_flags:
                for destination in ([], ['--layer-root', target]):
                    for mode in (0o600, 0o000):
                        with self.subTest(script=script, flags=flags, directory=oct(mode),
                                          destination=destination[:1]):
                            os.chmod(target / 'sub', mode)
                            refused(script, flags, [*destination, '--file', target / 'sub/f.sh'],
                                    'file not found')
                            unchanged()
                    for mode in (0o000, 0o200):
                        with self.subTest(script=script, flags=flags, file=oct(mode),
                                          destination=destination[:1]):
                            os.chmod(target / 'plain.sh', mode)
                            refused(script, flags, [*destination, '--file', target / 'plain.sh'],
                                    'file is not readable')
                            unchanged()

    def test_source_file_stays_inside_the_selected_root(self):
        """I5: --source with --file narrows the destination, never widens it."""
        first = self.make_source('first', [PATH_REL, ALIAS_REL, 'common/extra/.shellinclude/extra.sh'])
        second = self.make_source('second', [PATH_REL, ALIAS_REL])
        (first / 'escape').symlink_to(second)
        nested = first / 'nested'
        shutil.move(str(self.make_source('nested-source', [PATH_REL, ALIAS_REL])), nested)
        self.write_registry(f'source.first={first}', f'source.second={second}')
        before = self.state(first, second, nested)
        for script in ('add_to_path.sh', 'add_function_for_cmd.sh'):
            relative = standard_relative(script)
            for target, text in ((second / relative, 'outside the selected layer root'),
                                 (first / 'escape' / relative, 'outside the selected layer root'),
                                 (nested / relative, 'different Git repository')):
                for flags in ([], ['--dry-run'], ['--no-git']):
                    with self.subTest(script=script, target=target, flags=flags):
                        result = self.call(script, *flags, '--source', 'first', '--file', target,
                                           *self.args_for(script))
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertIn(text, result.stderr)
                        self.assertEqual(self.state(first, second, nested), before)
            with self.subTest(script=script, target='inside'):
                target = first / 'common/extra/.shellinclude/extra.sh'
                result = self.call(script, '--dry-run', '--no-git', f'--file={target}',
                                   '--source=first', *self.args_for(script))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'Would append to {target}:', result.stdout)


MARKER = '.dotfiles-public-export'
ONBOARD = next((p for p in (ROOT / 'export/public/onboard', ROOT / 'onboard') if p.is_dir()),
               ROOT / 'onboard')
MARK = ONBOARD / 'mark_personal_includes.sh'
HELPER_HEADING = '### Save PATH entries and shell functions'


def public_file(name):
    """NAME in the private export inputs, or in the public clone."""
    for base in (ROOT / 'export/public', ROOT):
        if (base / name).is_file():
            return base / name
    raise FileNotFoundError(name)
INVENTORY = 'docs/plans/public_release_inventory.json'
SPLIT_PROVENANCE = 'docs/plans/layer_split_provenance.json'
SCRIPTS = ('add_to_path.sh', 'add_function_for_cmd.sh')
PATHS_ZZ = zz_relative('add_to_path.sh', 'personal')
ALIAS_ZZ = zz_relative('add_function_for_cmd.sh', 'personal')
MODES = ([], ['--dry-run'], ['--no-git'])


class LayerStackGuardTests(unittest.TestCase):
    """Run each available writer against combined, split and two-source roots."""

    git = DestinationTests.git
    run_writer = DestinationTests.run_writer
    write_registry = DestinationTests.write_registry
    args_for = DestinationTests.args_for
    make_source = DestinationTests.make_source
    state = DestinationTests.state

    def setUp(self):
        DestinationTests.setUp(self)
        cd_script = ROOT / 'parts/application/cd/aliases/.bin/cd_add_alias.sh'
        self.writers = [(BIN / script, zz_relative(script, 'LAYER'), self.args_for(script),
                         ('--no-git',)) for script in SCRIPTS]
        # A standalone public checkout does not ship cdaadd.
        if cd_script.is_file():
            library = self.home / '.bin/lib/dotfiles_edit_lib.zsh'
            library.parent.mkdir(parents=True)
            library.symlink_to(BIN / 'lib/dotfiles_edit_lib.zsh')
            self.writers.append((cd_script,
                                 'parts/application/cd/aliases/.shellinclude/zz-LAYER-cd.sh',
                                 [self.home, 'cd_fixture'], ()))

    def source(self, name, layers, *, stack=False, split=False, inventory=True):
        rows = []
        for layer in layers:
            for _, template, _, _ in self.writers:
                relative = template.replace('LAYER', layer)
                row = {'source': relative, 'layer': 'generic' if layer == 'generic' else 'personal'}
                if stack:
                    row['stack'] = {'layer': layer}
                rows.append(row)
        files = [row['source'] for row in rows]
        if inventory:
            files.append(INVENTORY)
        if split:
            files.append(SPLIT_PROVENANCE)
        repo = self.make_source(name, files)
        if inventory:
            (repo / INVENTORY).write_text(json.dumps({'files': rows}))
        if split:
            (repo / SPLIT_PROVENANCE).write_text(json.dumps({
                'source_repository': 'example/dotfiles', 'source_commit': '0' * 40,
            }))
        self.git(repo, 'add', '.')
        self.git(repo, 'commit', '-qm', 'classification metadata')
        return repo

    def check_default(self, repos, source, repo, target_layer, *, shared):
        for writer, template, args, flags in self.writers:
            with self.subTest(writer=writer.name, source=source, target=target_layer):
                target = repo / template.replace('LAYER', target_layer)
                before = self.state(*repos.values())
                preview = self.run_writer(writer, '--dry-run', *flags, *args, public=False)
                if shared:
                    self.assertEqual(preview.returncode, 1, preview.stdout + preview.stderr)
                    self.assertIn('is in a shared layer', preview.stderr)
                    self.assertIn('writer.default_source=private', preview.stderr)
                    implicit = self.run_writer(writer, *flags, *args, public=True)
                    self.assertEqual(implicit.returncode, 1, implicit.stdout + implicit.stderr)
                    explicit = self.run_writer(writer, *flags, '--file', target, *args, public=False)
                    self.assertEqual(explicit.returncode, 1, explicit.stdout + explicit.stderr)
                    self.assertIn('add --public', explicit.stderr)
                    preview = self.run_writer(writer, '--dry-run', *flags,
                                              '--file', target, *args, public=True)
                self.assertEqual(preview.returncode, 0, preview.stdout + preview.stderr)
                self.assertIn(str(target), preview.stdout)
                self.assertEqual(self.state(*repos.values()), before)

    def test_combined_checkout(self):
        combined = self.source('combined', ('personal', 'site', 'private'), stack=True)
        for source in ('personal', 'site', 'private'):
            self.write_registry(f'source.{source}={combined}', f'writer.default_source={source}')
            # The old personal registry still reaches the private include here.
            target_layer = 'site' if source == 'site' else 'private'
            self.check_default({source: combined}, source, combined, target_layer,
                               shared=source == 'site')

    def test_split_checkouts(self):
        repos = {
            'generic': self.source('generic', ('generic',)),
            'personal': self.source('personal', ('personal', 'generic'), split=True),
            'site': self.source('site', ('site',), split=True, inventory=False),
            'private': self.source('private', ('private',), stack=True),
        }
        sources = [f'source.{layer}={repo}' for layer, repo in repos.items()]
        for layer in ('personal', 'site', 'private'):
            self.write_registry(*sources, f'writer.default_source={layer}')
            self.check_default(repos, layer, repos[layer], layer, shared=layer != 'private')
        for writer, template, args, flags in self.writers:
            target = repos['personal'] / template.replace('LAYER', 'generic')
            result = self.run_writer(writer, *flags, '--file', target, *args, public=False)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn('is exported to the public repository', result.stderr)

    def test_public_two_source_checkout(self):
        generic = self.source('generic', ('generic',))
        personal = self.source('personal', ('personal',))
        # An untracked file with the same name does not mark a shared checkout.
        (personal / SPLIT_PROVENANCE).write_text('{}\n')
        self.write_registry(f'source.generic={generic}', f'source.personal={personal}',
                            'writer.default_source=personal')
        self.check_default({'generic': generic, 'personal': personal}, 'personal',
                           personal, 'personal', shared=False)


class GuardTests(unittest.TestCase):
    """writer.default_source and the public guard (classified fixtures).

    Each script gets four sources: 'mixed' carries an export inventory with
    both layers (standard includes exported, zz-mixed-* private,
    unlisted.sh without a row), 'public' carries the public-export marker,
    'plain' carries neither and 'personal' only private zz-personal-* rows.
    """

    # The fixture and its helpers, without re-running DestinationTests' tests.
    git = DestinationTests.git
    call = DestinationTests.call
    run_writer = DestinationTests.run_writer
    write_registry = DestinationTests.write_registry
    args_for = DestinationTests.args_for
    make_source = DestinationTests.make_source
    state = DestinationTests.state

    def setUp(self):
        DestinationTests.setUp(self)
        self.mixed = self.classified_source(
            'mixed', exported=[PATH_REL, ALIAS_REL],
            private=[zz_relative(s, 'mixed') for s in SCRIPTS], unlisted=['unlisted.sh'])
        self.personal = self.classified_source(
            'personal', exported=[],
            private=[zz_relative(s, 'personal') for s in SCRIPTS])
        self.public = self.make_source('public', [PATH_REL, ALIAS_REL, MARKER], remote=True)
        self.plain = self.make_source('plain', [PATH_REL, ALIAS_REL], remote=True)
        self.links = self.root / 'links'
        self.links.mkdir()
        self.sources = (self.mixed, self.personal, self.public, self.plain)

    def classified_source(self, name, *, exported, private, unlisted=()):
        repo = self.make_source(name, [*exported, *private, *unlisted, INVENTORY], remote=True)
        rows = ([{'source': f, 'layer': 'generic', 'destination': f} for f in exported]
                + [{'source': f, 'layer': 'personal', 'destination': None} for f in private]
                + [{'source': INVENTORY, 'layer': 'personal', 'destination': None}])
        (repo / INVENTORY).write_text(json.dumps({'version': 1, 'files': rows}, indent=1) + '\n')
        self.git(repo, 'commit', '-qam', 'inventory')
        self.git(repo, 'push', '-q', 'origin', 'main')
        return repo

    def registry_for(self, *, default=None, order=None):
        order = order or ('mixed', 'personal', 'public', 'plain')
        repos = {repo.name: repo for repo in self.sources}
        lines = [f'source.{name}={repos[name]}' for name in order]
        if default is not None:
            lines.append(f'writer.default_source={default}')
        self.write_registry(*lines)

    def snapshot(self):
        return self.state(*self.sources, registry=self.registry.exists())

    def expect_denied(self, script, flags, options, text, *, public):
        """Exit 1 with TEXT; bytes, HEAD, index, branch and remotes unchanged."""
        before = self.snapshot()
        result = self.call(script, *flags, *options, *self.args_for(script), public=public)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(text, result.stderr)
        self.assertNotIn('Appended', result.stdout)
        self.assertNotIn('Would append', result.stdout)
        self.assertEqual(self.snapshot(), before)

    def expect_preview(self, script, flags, options, target, *, public):
        before = self.snapshot()
        result = self.call(script, '--dry-run', *flags, *options, *self.args_for(script),
                           public=public)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f'Would append to {target}:', result.stdout)
        self.assertEqual(self.snapshot(), before)

    def test_default_source_selects_the_configured_root(self):
        """writer.default_source writes, commits and pushes only that source."""
        self.registry_for(default='personal')
        for script in SCRIPTS:
            relative = zz_relative(script, 'personal')
            with self.subTest(script=script, mode='preview'):
                self.expect_preview(script, [], [], self.personal / relative, public=False)
                self.expect_preview(script, ['--no-git'], [], self.personal / relative,
                                    public=False)
            with self.subTest(script=script, mode='git'):
                others = self.state(self.mixed, self.public, self.plain)
                head = self.git(self.personal, 'rev-parse', 'HEAD')
                result = self.call(script, *self.args_for(script, 'default'), public=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'Appended to {self.personal / relative}', result.stdout)
                self.assertEqual(self.git(self.personal, 'rev-parse', 'HEAD~1'), head)
                self.assertEqual(self.git(self.personal, 'diff-tree', '--no-commit-id',
                                          '--name-only', '-r', 'HEAD'), relative)
                self.assertEqual(self.git(self.personal, 'status', '--porcelain'), '')
                self.assertEqual(self.git(self.root / 'personal-remote.git', 'rev-parse', 'main'),
                                 self.git(self.personal, 'rev-parse', 'HEAD'))
                self.assertEqual(self.state(self.mixed, self.public, self.plain), others)

    def test_private_includes_with_current_and_legacy_source_ids(self):
        private = self.classified_source(
            'private', exported=[], private=[
                zz_relative(script, source_id)
                for script in SCRIPTS for source_id in ('private', 'personal')
            ])
        for source_id in ('private', 'personal'):
            self.write_registry(f'source.{source_id}={private}', f'writer.default_source={source_id}')
            for script in SCRIPTS:
                target = private / zz_relative(script, 'private')
                for options in ([], ['--source', source_id]):
                    with self.subTest(script=script, source_id=source_id, options=options):
                        self.expect_preview(script, ['--no-git'], options, target, public=False)

    def test_registry_location_follows_xdg_config_home(self):
        """The registry is XDG_CONFIG_HOME/envmaker/config, else HOME/.config/envmaker/config.

        An empty XDG_CONFIG_HOME counts as unset. A registry at the location
        the environment does not select is not read, so no default source
        applies and the run is refused without a change.
        """
        self.registry_for(default='personal')
        text = self.registry.read_text()
        self.registry.unlink()
        home_registry = self.home / '.config/envmaker/config'
        home_registry.parent.mkdir(parents=True)
        unset = {k: v for k, v in self.env.items() if k != 'XDG_CONFIG_HOME'}
        empty = dict(self.env, XDG_CONFIG_HOME='')
        for label, registry, env, selected in (
                ('custom root', self.registry, self.env, True),
                ('custom root, registry only under HOME', home_registry, self.env, False),
                ('unset root', home_registry, unset, True),
                ('unset root, registry only in the custom root', self.registry, unset, False),
                ('empty root', home_registry, empty, True),
                ('empty root, registry only in the custom root', self.registry, empty, False)):
            registry.write_text(text)
            for script in SCRIPTS:
                with self.subTest(case=label, script=script):
                    before = self.state(*self.sources)
                    result = self.call(script, '--dry-run', '--no-git', *self.args_for(script),
                                       env=env, public=False)
                    if selected:
                        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                        target = self.personal / zz_relative(script, 'personal')
                        self.assertIn(f'Would append to {target}:', result.stdout)
                    else:
                        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                        self.assertIn('specify --layer-root, --source or --file', result.stderr)
                        self.assertNotIn('Would append', result.stdout)
                    self.assertEqual(self.state(*self.sources), before)
            registry.unlink()

    def test_explicit_destinations_take_precedence(self):
        """--source, --layer-root and --file win over writer.default_source."""
        self.registry_for(default='personal')
        for script in SCRIPTS:
            private = self.mixed / zz_relative(script, 'mixed')
            exported = self.mixed / standard_relative(script)
            for options, target, public in (
                    (['--source', 'mixed'], private, False),
                    (['--file', private], private, False),
                    (['--layer-root', self.mixed, '--file', private], private, False),
                    (['--layer-root', self.mixed], exported, True),
                    (['--source', 'public'], self.public / standard_relative(script), True),
                    (['--file', self.plain / standard_relative(script)],
                     self.plain / standard_relative(script), True)):
                with self.subTest(script=script, options=options):
                    self.expect_preview(script, ['--no-git'], options, target, public=public)

    def test_missing_blank_and_invalid_default(self):
        """No default refuses as before; an invalid one fails without fallback."""
        missing = 'specify --layer-root, --source or --file'
        repos = {repo.name: repo for repo in self.sources}
        stack = [f'source.{name}={repo}' for name, repo in repos.items()]
        cases = [
            ('no registry', None, missing),
            ('no key', stack, missing),
            ('empty value', [*stack, 'writer.default_source='], missing),
            ('empty quotes', [*stack, 'writer.default_source=""'], missing),
            ('blank value', [*stack, 'writer.default_source=   '], missing),
            ('blank in quotes', [*stack, "writer.default_source='  '"], missing),
            ('unknown ID', [*stack, 'writer.default_source=absent'],
             'writer.default_source names an unknown source: absent'),
            ('invalid ID', [*stack, 'writer.default_source=per sonal'],
             'invalid writer.default_source'),
            ('leading dash', [*stack, 'writer.default_source=-personal'],
             'invalid writer.default_source'),
            ('path value', [*stack, f'writer.default_source={self.personal}'],
             'invalid writer.default_source'),
            ('repeated key', [*stack, 'writer.default_source=personal',
                              'writer.default_source=personal'], 'more than once'),
            ('legacy registry', [f'dotfiles_dir={self.personal}',
                                 'writer.default_source=personal'],
             'writer.default_source requires stack configuration'),
            ('invalid registry', [*stack, f'source.gone={self.root / "gone"}',
                                  'writer.default_source=personal'],
             'writer.default_source cannot be read: source directory not found (gone)'),
        ]
        for label, lines, text in cases:
            if lines is None:
                if self.registry.exists():
                    self.registry.unlink()
            else:
                self.write_registry(*lines)
            for script in SCRIPTS:
                for flags in MODES:
                    with self.subTest(case=label, script=script, flags=flags):
                        self.expect_denied(script, flags, [], text, public=False)
                        # --public never turns a missing default into a destination.
                        self.expect_denied(script, flags, [], text, public=True)
        # A default source without an include fails; no other root is used.
        empty = self.make_source('empty', ['README'])
        self.write_registry(*stack, f'source.empty={empty}', 'writer.default_source=empty')
        for script in SCRIPTS:
            with self.subTest(case='default without include', script=script):
                self.expect_denied(script, ['--no-git'], [], 'source empty has no include',
                                   public=False)
        # An unused invalid default does not block an explicit destination.
        self.write_registry(*stack, 'writer.default_source=absent')
        for script in SCRIPTS:
            with self.subTest(case='explicit with unknown default', script=script):
                self.expect_preview(script, ['--no-git'], ['--source', 'personal'],
                                    self.personal / zz_relative(script, 'personal'),
                                    public=False)

    def test_generic_only_and_reordered_stacks(self):
        """Registry order never makes a source the default; the guard still applies."""
        self.write_registry(f'source.public={self.public}', 'writer.default_source=public')
        for script in SCRIPTS:
            target = self.public / standard_relative(script)
            for flags in MODES:
                for public in (False, True):
                    with self.subTest(stack='generic only', script=script, flags=flags,
                                      public=public):
                        self.expect_denied(script, flags, [],
                                           'the default destination is exported', public=public)
            with self.subTest(stack='generic only', script=script, explicit=True):
                self.expect_denied(script, ['--no-git'], ['--source', 'public'],
                                   'is exported to the public repository', public=False)
                self.expect_preview(script, ['--no-git'], ['--source', 'public'], target,
                                    public=True)
        for order in (('personal', 'public'), ('public', 'personal'),
                      ('plain', 'mixed', 'personal', 'public')):
            for default, allowed in (('personal', True), ('public', False), ('plain', False),
                                     ('mixed', True)):
                if default not in order:
                    continue
                self.registry_for(default=default, order=order)
                for script in SCRIPTS:
                    with self.subTest(order=order, default=default, script=script):
                        repo = {r.name: r for r in self.sources}[default]
                        if allowed:
                            self.expect_preview(script, ['--no-git'], [],
                                                repo / zz_relative(script, default), public=False)
                        else:
                            self.expect_denied(script, ['--no-git'], [], 'the default destination',
                                               public=False)

    def targets(self, script):
        """(label, class, selector options) for every way to reach each class."""
        standard = standard_relative(script)
        zz = zz_relative(script, 'mixed')
        link = self.links / script
        cases = []
        for name, repo, relative, cls in (
                ('mixed-exported', self.mixed, standard, 'exported'),
                ('mixed-private', self.mixed, zz, 'private'),
                ('mixed-unlisted', self.mixed, 'unlisted.sh', 'unclassified'),
                ('public', self.public, standard, 'exported'),
                ('plain', self.plain, standard, 'unclassified')):
            target = repo / relative
            cases.append((f'{name} --file', cls, ['--file', target], target))
            cases.append((f'{name} --layer-root --file', cls,
                          ['--layer-root', repo, '--file', target], target))
            cases.append((f'{name} --source --file', cls,
                          ['--source', repo.name, '--file', target], target))
            spelled = self.links / f'{name}-file'
            spelled.symlink_to(target)
            cases.append((f'{name} --file via symlink', cls, ['--file', spelled], target))
            root_link = self.links / f'{name}-root'
            if not root_link.exists():
                root_link.symlink_to(repo)
            cases.append((f'{name} --layer-root via symlink --file', cls,
                          ['--layer-root', root_link, '--file', root_link / relative], target))
            if relative == standard:
                cases.append((f'{name} --layer-root', cls, ['--layer-root', repo], target))
                cases.append((f'{name} --layer-root via symlink', cls,
                              ['--layer-root', root_link], target))
        cases.append(('mixed --source (zz include)', 'private', ['--source', 'mixed'],
                      self.mixed / zz))
        cases.append(('public --source', 'exported', ['--source', 'public'],
                      self.public / standard))
        cases.append(('plain --source', 'unclassified', ['--source', 'plain'],
                      self.plain / standard))
        # A private-looking name in the mixed checkout that links to the public
        # clone: the final file decides, not the inventory row of the link.
        link.symlink_to(self.public / standard)
        smuggled = self.mixed / f'smuggled-{script}'
        smuggled.symlink_to(self.public / standard)
        cases.append(('symlink to public --file', 'exported', ['--file', link],
                      self.public / standard))
        cases.append(('mixed name linking to public --file', 'exported', ['--file', smuggled],
                      self.public / standard))
        return cases

    def test_public_guard_matrix(self):
        """Every selector and class: allowed iff private, or explicit with --public."""
        for script in SCRIPTS:
            # The registry is set per script so symlinked sources resolve too.
            self.registry_for()
            for label, cls, options, target in self.targets(script):
                for public in (False, True):
                    allowed = cls == 'private' or public
                    for flags in MODES:
                        with self.subTest(script=script, target=label, public=public,
                                          flags=flags):
                            if allowed:
                                self.expect_preview(script, [f for f in flags if f != '--dry-run'],
                                                    options, target, public=public)
                            else:
                                text = ('is exported to the public repository' if cls == 'exported'
                                        else 'cannot tell whether')
                                self.expect_denied(script, flags, options, text, public=public)
            for path in self.links.iterdir():
                path.unlink()

    def test_default_reaching_each_class(self):
        """The default selects a private file only; exported and unclassified fail."""
        for default, cls in (('mixed', 'private'), ('public', 'exported'),
                             ('plain', 'unclassified')):
            self.registry_for(default=default)
            for script in SCRIPTS:
                for public in (False, True):
                    for flags in MODES:
                        with self.subTest(default=default, script=script, public=public,
                                          flags=flags):
                            if cls == 'private':
                                self.expect_preview(
                                    script, [f for f in flags if f != '--dry-run'], [],
                                    self.mixed / zz_relative(script, 'mixed'), public=public)
                            else:
                                text = ('the default destination is exported' if cls == 'exported'
                                        else 'the default destination is not known to be private')
                                self.expect_denied(script, flags, [], text, public=public)
        # The zz include missing, the default falls back to the exported standard
        # include of the same root and is refused, never another root.
        (self.mixed / zz_relative('add_to_path.sh', 'mixed')).unlink()
        (self.mixed / zz_relative('add_function_for_cmd.sh', 'mixed')).unlink()
        self.git(self.mixed, 'commit', '-qam', 'drop zz includes')
        self.registry_for(default='mixed')
        for script in SCRIPTS:
            with self.subTest(case='fallback to exported include', script=script):
                self.expect_denied(script, ['--no-git'], [], 'the default destination is exported',
                                   public=True)

    def test_allowed_and_denied_writes(self):
        """Real appends: a private target changes, a denied public one never does."""
        self.registry_for(default='mixed')
        for script in SCRIPTS:
            private = self.mixed / zz_relative(script, 'mixed')
            exported = self.mixed / standard_relative(script)
            for flags in ([], ['--no-git']):
                with self.subTest(script=script, flags=flags, case='denied'):
                    self.expect_denied(script, flags, ['--file', exported],
                                       'is exported to the public repository', public=False)
                with self.subTest(script=script, flags=flags, case='allowed'):
                    before = private.read_bytes()
                    result = self.call(script, *flags, '--file', private,
                                       *self.args_for(script, f'allowed{len(flags)}'),
                                       public=False)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertTrue(private.read_bytes().startswith(before))
                    self.assertNotEqual(private.read_bytes(), before)
                    if '--no-git' in flags:
                        self.git(self.mixed, 'commit', '-qam', 'keep')
            with self.subTest(script=script, case='explicit --public'):
                before = exported.read_bytes()
                result = self.call(script, '--no-git', '--file', exported,
                                   *self.args_for(script, 'public'), public=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotEqual(exported.read_bytes(), before)
                self.git(self.mixed, 'commit', '-qam', 'keep')

    def mutating_tail(self, action):
        """A tail that changes the target once, after selection, then runs tail."""
        tools = self.root / f'tools-{action}'
        tools.mkdir()
        real = shutil.which('tail', path=self.env['PATH'])
        script = tools / 'tail'
        script.write_text(
            '#!/bin/sh\n'
            'set -e\n'
            'if [ ! -e "$MUTATION_DONE" ]; then\n'
            '  : > "$MUTATION_DONE"\n'
            '  t=$MUTATION_TARGET d=${MUTATION_TARGET%/*} n=${MUTATION_TARGET##*/}\n'
            '  case "$MUTATION" in\n'
            '    swap) cp -p "$t" "$t.new" && mv -f "$t.new" "$t" ;;\n'
            '    link) mv -f "$t" "$t.moved" && ln -s "$MUTATION_LINK" "$t" ;;\n'
            '    marker) : > "$MUTATION_ROOT/.dotfiles-public-export" ;;\n'
            '    marker-touch) : > "$MUTATION_ROOT/.dotfiles-public-export"'
            ' && touch -t 203001010000 "$t" ;;\n'
            '    hardlink) ln "$t" "$MUTATION_ELSEWHERE/$n" ;;\n'
            '    parent-symlink) mv "$d" "$MUTATION_ELSEWHERE/moved" &&'
            ' ln -s "$MUTATION_ELSEWHERE/moved" "$d" ;;\n'
            '    parent-recreated) mv "$d" "$MUTATION_ELSEWHERE/moved" && mkdir "$d" &&'
            ' mv "$MUTATION_ELSEWHERE/moved/$n" "$t" ;;\n'
            '    parent-outside) mv "$d" "$MUTATION_OUTSIDE/moved" &&'
            ' ln -s "$MUTATION_OUTSIDE/moved" "$d" ;;\n'
            '  esac\n'
            'fi\n'
            f'exec {real} "$@"\n')
        script.chmod(0o755)
        return tools

    # parent-symlink moves the include directory into the marked checkout,
    # parent-outside into a plain directory outside every checkout; both leave
    # a symlink at the old name, and the file keeps its inode.
    ACTIONS = ('swap', 'link', 'marker', 'marker-touch', 'hardlink', 'parent-symlink',
               'parent-outside', 'parent-recreated')

    def test_change_between_selection_and_use(self):
        """A target swapped, relinked, reclassified or moved after selection is refused.

        Each repository also holds a staged and an unstaged change; a refusal
        leaves the raw index, the file bytes, HEAD and the branch unchanged.
        """
        for script in SCRIPTS:
            for action in self.ACTIONS:
                for flags in MODES:
                    with self.subTest(script=script, action=action, flags=flags):
                        name = f'race-{script[:6]}-{action}-{len(flags)}{"".join(flags)}'
                        repo = self.classified_source(
                            name, exported=[], private=[zz_relative(script, 'race')],
                            unlisted=['staged.sh', 'unstaged.sh'])
                        (repo / 'staged.sh').write_text('# staged change\n')
                        self.git(repo, 'add', 'staged.sh')
                        (repo / 'unstaged.sh').write_text('# unstaged change\n')
                        target = repo / zz_relative(script, 'race')
                        elsewhere = self.public / f'elsewhere-{name}'
                        elsewhere.mkdir()
                        outside = self.root / f'outside-{name}'
                        outside.mkdir()
                        public_before = self.state(self.public)
                        original = target.read_bytes()
                        before = self.state(repo)
                        index_before = (repo / '.git/index').read_bytes()
                        tools = self.mutating_tail(f'{action}-{repo.name}')
                        env = dict(self.env, PATH=f'{tools}:{self.env["PATH"]}',
                                   MUTATION=action, MUTATION_TARGET=str(target),
                                   MUTATION_LINK=str(self.public / standard_relative(script)),
                                   MUTATION_ROOT=str(repo), MUTATION_ELSEWHERE=str(elsewhere),
                                   MUTATION_OUTSIDE=str(outside),
                                   MUTATION_DONE=str(self.root / f'done-{repo.name}'))
                        if self.registry.exists():
                            self.registry.unlink()
                        result = self.call(script, *flags, '--file', target,
                                           *self.args_for(script), env=env, public=False)
                        index_after = (repo / '.git/index').read_bytes()
                        self.assertTrue((self.root / f'done-{repo.name}').exists())
                        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                        self.assertNotIn('Appended', result.stdout)
                        self.assertNotIn('Would append', result.stdout)
                        if action == 'parent-symlink' and '--no-git' not in flags:
                            # Git preflight resolves the moved, untracked file first.
                            self.assertIn('FILE must be tracked', result.stderr)
                        elif action == 'parent-outside' and '--no-git' not in flags:
                            self.assertIn('FILE must be in a Git working tree', result.stderr)
                        else:
                            self.assertIn('after it was selected; nothing was written',
                                          result.stderr)
                        self.assertEqual(index_after, index_before)
                        moved = {'link': target.with_name(target.name + '.moved'),
                                 'hardlink': elsewhere / target.name,
                                 'parent-symlink': elsewhere / 'moved' / target.name,
                                 'parent-outside': outside / 'moved' / target.name}
                        self.assertEqual(moved.get(action, target).read_bytes(), original)
                        after = self.state(repo)[str(repo)]
                        # The fixture's own changes show in the files and in git
                        # status; the raw index, HEAD, branch, staged names and
                        # remote refs must not change.
                        keep = (1, 2, 3, 5, 6)
                        self.assertEqual([after[i] for i in keep],
                                         [before[str(repo)][i] for i in keep])
                        if action not in ('hardlink', 'parent-symlink', 'parent-outside',
                                          'parent-recreated'):
                            self.assertEqual(self.state(self.public), public_before)

    def mutating_jq(self, label):
        """A jq that runs the real jq, then moves the include directory into the
        marked checkout on call MUTATION_AT, leaving a symlink at the old name."""
        tools = self.root / f'jq-{label}'
        tools.mkdir()
        real = shutil.which('jq', path=self.env['PATH'])
        script = tools / 'jq'
        script.write_text(
            '#!/bin/sh\n'
            'n=$(($(cat "$MUTATION_COUNT" 2>/dev/null || echo 0) + 1))\n'
            'echo "$n" > "$MUTATION_COUNT"\n'
            f'{real} "$@"\n'
            'rc=$?\n'
            'if [ "$n" = "$MUTATION_AT" ]; then\n'
            '  d=${MUTATION_TARGET%/*}\n'
            '  mv "$d" "$MUTATION_ELSEWHERE/moved" && ln -s "$MUTATION_ELSEWHERE/moved" "$d"\n'
            'fi\n'
            'exit "$rc"\n')
        script.chmod(0o755)
        return tools

    def test_change_during_final_classification(self):
        """A move while the last classification runs is caught before the write.

        jq runs once at selection, once in the final check before the append
        descriptor is opened and once more with it open; a preview has only
        the first two. The move happens during the last jq call, so only the
        identity checks after the classification can catch it.
        """
        for script in SCRIPTS:
            for flags in MODES:
                with self.subTest(script=script, flags=flags):
                    name = f'final-{script[:6]}-{len(flags)}{"".join(flags)}'
                    repo = self.classified_source(
                        name, exported=[], private=[zz_relative(script, 'final')],
                        unlisted=['staged.sh'])
                    (repo / 'staged.sh').write_text('# staged change\n')
                    self.git(repo, 'add', 'staged.sh')
                    target = repo / zz_relative(script, 'final')
                    elsewhere = self.public / f'elsewhere-{name}'
                    elsewhere.mkdir()
                    moved = elsewhere / 'moved' / target.name
                    original = target.read_bytes()
                    before = self.state(repo)[str(repo)]
                    last = 2 if '--dry-run' in flags else 3
                    count = self.root / f'count-{name}'
                    tools = self.mutating_jq(name)
                    env = dict(self.env, PATH=f'{tools}:{self.env["PATH"]}',
                               MUTATION_AT=str(last), MUTATION_COUNT=str(count),
                               MUTATION_TARGET=str(target), MUTATION_ELSEWHERE=str(elsewhere))
                    self.write_registry(f'source.final={repo}', 'writer.default_source=final')
                    result = self.call(script, *flags, *self.args_for(script), env=env,
                                       public=False)
                    self.assertEqual(count.read_text().strip(), str(last))
                    self.assertTrue(moved.is_file(), 'the fixture did not move the directory')
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertIn('destination changed after it was selected; nothing was written',
                                  result.stderr)
                    self.assertNotIn('Appended', result.stdout)
                    self.assertNotIn('Would append', result.stdout)
                    self.assertEqual(moved.read_bytes(), original)
                    after = self.state(repo)[str(repo)]
                    keep = (1, 2, 3, 5, 6)
                    self.assertEqual([after[i] for i in keep], [before[i] for i in keep])

    def test_marker_wins_over_nested_inventory(self):
        """Only the checkout root's inventory counts, and a marker above wins."""
        def nested_inventory(repo, relative, layer):
            nested = repo / Path(relative).parent / INVENTORY
            nested.parent.mkdir(parents=True, exist_ok=True)
            nested.write_text(json.dumps({'files': [
                {'source': Path(relative).name, 'layer': layer}]}) + '\n')
            self.git(repo, 'add', '.')
            self.git(repo, 'commit', '-qm', 'nested inventory')
            self.git(repo, 'push', '-q', 'origin', 'main')

        for script in SCRIPTS:
            standard = standard_relative(script)
            # A public clone whose include directory carries a private claim.
            marked = self.make_source(f'marked-{script[:6]}', [standard, MARKER], remote=True)
            nested_inventory(marked, standard, 'personal')
            # A root inventory that exports the include, and a nested private claim.
            rooted = self.classified_source(f'rooted-{script[:6]}', exported=[standard],
                                            private=[])
            nested_inventory(rooted, standard, 'personal')
            # Only a nested private claim: the file stays unclassified.
            only_nested = self.make_source(f'nested-{script[:6]}', [standard], remote=True)
            nested_inventory(only_nested, standard, 'personal')
            # A root private row wins over a nested generic claim.
            private_root = self.classified_source(f'private-{script[:6]}', exported=[],
                                                  private=[standard])
            nested_inventory(private_root, standard, 'generic')
            self.sources = (*self.sources[:4], marked, rooted, only_nested, private_root)
            for repo, cls in ((marked, 'exported'), (rooted, 'exported'),
                              (only_nested, 'unclassified'), (private_root, 'private')):
                self.write_registry(*(f'source.{r.name}={r}' for r in self.sources),
                                    f'writer.default_source={repo.name}')
                target = repo / standard
                for flags in MODES:
                    preview_flags = [f for f in flags if f != '--dry-run']
                    with self.subTest(script=script, repo=repo.name, flags=flags):
                        if cls == 'private':
                            self.expect_preview(script, preview_flags, [], target, public=False)
                            self.expect_preview(script, preview_flags, ['--source', repo.name],
                                                target, public=False)
                            continue
                        text = ('exported to the public repository' if cls == 'exported'
                                else 'not known to be private')
                        self.expect_denied(script, flags, [], text, public=False)
                        self.expect_denied(script, flags, [], text, public=True)
                        text = ('is exported to the public repository' if cls == 'exported'
                                else 'cannot tell whether')
                        for options in (['--source', repo.name], ['--file', target],
                                        ['--layer-root', repo]):
                            self.expect_denied(script, flags, options, text, public=False)
                        # The explicit opt-in still works.
                        self.expect_preview(script, preview_flags, ['--source', repo.name],
                                            target, public=True)

    def test_hard_links_are_not_private(self):
        """A private file that shares its inode with another name is unclassified."""
        for script in SCRIPTS:
            private = self.mixed / zz_relative(script, 'mixed')
            linked = self.public / f'linked-{script}'
            os.link(private, linked)
            self.registry_for(default='mixed')
            for flags in MODES:
                with self.subTest(script=script, flags=flags):
                    self.expect_denied(script, flags, [], 'hard links', public=False)
                    self.expect_denied(script, flags, [], 'hard links', public=True)
                    for options in (['--source', 'mixed'], ['--file', private],
                                    ['--file', linked]):
                        text = ('hard links' if options[-1] != linked
                                else 'is exported to the public repository')
                        self.expect_denied(script, flags, options, text, public=False)
                    self.expect_preview(script, [f for f in flags if f != '--dry-run'],
                                        ['--file', private], private, public=True)
            linked.unlink()
            with self.subTest(script=script, case='link removed'):
                self.expect_preview(script, ['--no-git'], [], private, public=False)

    def readme_text(self):
        """The public README, or the exported README.md in the public clone."""
        text = public_file('README.md').read_text()
        self.assertIn(HELPER_HEADING, text)
        return text

    def readme_section(self):
        """The ```sh and ```text blocks of the README's helper section."""
        text = self.readme_text()
        start = text.index(HELPER_HEADING)
        section = text[start:re.compile(r'\n#{1,3} ').search(text, start + 1).start()]
        blocks = []
        for part in section.split('\n```')[1::2]:
            kind, _, body = part.partition('\n')
            blocks.append((kind.strip(), body))
        return blocks

    def public_layout(self):
        """HOME with the published checkout ~/dotfiles and ~/dotfiles-personal."""
        generic = self.home / 'dotfiles'
        personal = self.home / 'dotfiles-personal'
        for repo, files in ((generic, [PATH_REL, ALIAS_REL, MARKER]), (personal, ['README'])):
            for relative in files:
                (repo / relative).parent.mkdir(parents=True, exist_ok=True)
                (repo / relative).write_text('# fixture\n')
            self.git(self.home, 'init', '-q', '-b', 'main', str(repo))
            self.git(repo, 'add', '.')
            self.git(repo, 'commit', '-qm', 'fixture')
            bare = self.root / f'{repo.name}-remote.git'
            self.git(self.root, 'init', '-q', '--bare', str(bare))
            self.git(repo, 'remote', 'add', 'origin', str(bare))
            self.git(repo, 'push', '-q', '-u', 'origin', 'main')
        self.write_registry('source.generic="$HOME/dotfiles"',
                            'source.personal="$HOME/dotfiles-personal"')
        return generic, personal

    def run_shell(self, commands, tools=None):
        """Run COMMANDS in bash from $HOME; TOOLS goes first on PATH."""
        path = f'{BIN}:{self.env["PATH"]}' if tools is None else f'{tools}:{BIN}:{self.env["PATH"]}'
        env = dict(self.env, PATH=path)
        return subprocess.run(['bash', '-c', 'set -eu\ncd "$HOME"\n' + commands], env=env,
                              cwd=self.home, stdin=subprocess.DEVNULL, text=True,
                              capture_output=True, timeout=300)

    def mark(self, *args, tools=None):
        """Run onboard/mark_personal_includes.sh from $HOME (default repository)."""
        command = ' '.join(['bash', shlex.quote(str(MARK)), *map(shlex.quote, args)])
        return self.run_shell(command, tools=tools)

    def inspect(self):
        return self.mark('--check')

    def expect_stop(self, text, repo, *outside):
        """The check stops with TEXT and changes no byte, index, ref or Git state."""
        before = self.setup_state(repo, *outside)
        result = self.inspect()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('Stop: ', result.stderr)
        self.assertIn(text, result.stderr)
        self.assertNotIn('Pending setup', result.stdout)
        self.assertNotIn('Setup is complete', result.stdout)
        self.assertEqual(self.setup_state(repo, *outside), before)

    def run_setup(self, tools=None):
        """The whole setup: create, inventory, stage and commit, answering yes."""
        result = self.mark('--yes', tools=tools)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def setup_state(self, repo, *outside):
        """Entries below REPO and each OUTSIDE (symlinks as targets, directories as None),
        the raw index, every ref and Git's operation state, read without Git locks."""
        def tree(top):
            entries = {}
            for directory, subdirs, names in os.walk(top):
                if Path(directory) == repo:
                    subdirs[:] = [d for d in subdirs if d != '.git']
                for name in subdirs + names:
                    path = Path(directory) / name
                    entries[str(path.relative_to(top))] = (
                        os.readlink(path) if path.is_symlink()
                        else None if path.is_dir() else path.read_bytes())
            return entries
        git_dir = repo / '.git'
        index = git_dir / 'index'
        operations = {}
        for name in ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'ORIG_HEAD',
                     'rebase-merge', 'rebase-apply'):
            path = git_dir / name
            if path.is_file():
                operations[name] = path.read_bytes()
            elif path.is_dir():
                operations[name] = tree(path)
        return (tree(repo), [tree(p) for p in outside],
                index.read_bytes() if index.is_file() else None,
                (git_dir / 'HEAD').read_bytes(),
                self.git(repo, 'for-each-ref', '--format=%(refname) %(objectname)'),
                operations)

    def porcelain(self, repo):
        """Unstripped `git status --porcelain` lines, read without optional locks."""
        return set(subprocess.run(
            ['git', '-C', str(repo), '--no-optional-locks', 'status', '--porcelain'],
            env=self.env, text=True, capture_output=True, check=True).stdout.splitlines())

    def committed(self, repo):
        return set(self.git(repo, 'diff-tree', '--no-commit-id', '--name-only', '-r',
                            'HEAD').splitlines())

    def expect_writers_accept(self, personal):
        """Both README writer commands append to the personal includes without --public."""
        for command, relative, text in (
                ('add_to_path.sh --source personal --no-git "$HOME/tools/bin"',
                 zz_relative('add_to_path.sh', 'personal'), '/tools/bin'),
                ("add_function_for_cmd.sh --source personal --no-git show_root"
                 " 'git rev-parse --show-toplevel'",
                 zz_relative('add_function_for_cmd.sh', 'personal'), 'show_root')):
            result = self.run_shell(command)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn(f'Appended to {personal / relative}:', result.stdout)
            self.assertIn(text, (personal / relative).read_text())

    SETUP_PATHS = {PATHS_ZZ, ALIAS_ZZ, INVENTORY}

    def test_readme_examples_work_as_written(self):
        """The README's helper commands run as written once stage 5 has prepared the
        personal repository."""
        generic, personal = self.public_layout()
        self.assertIn('writer.default_source=personal', self.readme_text())
        self.run_setup()
        with self.registry.open('a') as registry:
            registry.write('writer.default_source=personal\n')
        commands = [body for kind, body in self.readme_section() if kind in ('sh', 'bash')]
        self.assertEqual(len(commands), 2, commands)
        result = self.run_shell('\n'.join(commands))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        paths = (personal / zz_relative('add_to_path.sh', 'personal')).read_text()
        self.assertIn('/tools/bin', paths)
        self.assertIn('show_root', (personal / zz_relative('add_function_for_cmd.sh',
                                                            'personal')).read_text())
        self.assertIn('/tools/bin', (generic / PATH_REL).read_text())
        # Without --public the same write to the published checkout is refused.
        result = self.run_shell('add_to_path.sh --source generic --no-git "$HOME/third/bin"')
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('is exported to the public repository', result.stderr)

    def test_readme_setup_check_only_reads(self):
        """--check and --dry-run leave a fresh checkout unchanged, whatever they print."""
        _, personal = self.public_layout()
        before = self.setup_state(personal)
        for flags in (['--check'], ['--dry-run'], ['--status']):
            with self.subTest(flags=flags):
                result = self.mark(*flags)
                self.assertEqual(result.returncode, 0 if flags != ['--status'] else 1,
                                 result.stdout + result.stderr)
                self.assertEqual(self.setup_state(personal), before)
        result = self.inspect()
        self.assertIn('Pending setup', result.stdout)
        self.assertIn('Run this script without --check', result.stdout)

    def test_readme_setup_fresh_repository(self):
        """Cases 1-2, normal route: the manual steps commit exactly the three files."""
        _, personal = self.public_layout()
        head = self.git(personal, 'rev-parse', 'HEAD')
        self.run_setup()
        self.assertEqual(self.git(personal, 'rev-parse', 'HEAD~1'), head)
        self.assertEqual(self.git(personal, 'log', '-1', '--format=%s'),
                         'Mark the personal includes as private')
        self.assertEqual(self.committed(personal), self.SETUP_PATHS)
        self.assertEqual(self.porcelain(personal), set())
        rows = json.loads((personal / INVENTORY).read_text())['files']
        self.assertEqual(sorted(row['source'] for row in rows),
                         sorted(self.SETUP_PATHS - {INVENTORY}))
        self.assertEqual((personal / INVENTORY).stat().st_nlink, 1)
        result = self.inspect()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Setup is complete; nothing to change or commit.', result.stdout)
        self.expect_writers_accept(personal)

    def test_readme_setup_failed_inventory_write(self):
        """Cases 1-2: a failed or short draft write never reaches the inventory or Git."""
        _, personal = self.public_layout()
        inventory = personal / INVENTORY
        draft = personal / (INVENTORY + '.new')
        tools = self.root / 'tools-short-write'
        tools.mkdir()
        # A jq that writes only part of the new inventory and then exits STATUS.
        real_jq = shutil.which('jq', path=self.env['PATH'])
        (tools / 'jq').write_text(
            '#!/bin/sh\n'
            'case "$1" in -n) head -c 40 /dev/zero | tr "\\0" x; exit "$SHORT_WRITE_STATUS" ;; esac\n'
            f'exec {real_jq} "$@"\n')
        (tools / 'jq').chmod(0o755)
        head = self.git(personal, 'rev-parse', 'HEAD')
        for status in ('0', '1'):
            with self.subTest(short_write_status=status):
                self.env['SHORT_WRITE_STATUS'] = status
                self.addCleanup(lambda: draft.unlink(missing_ok=True))
                result = self.mark('--yes', tools=tools)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertFalse(inventory.exists() or inventory.is_symlink())
                self.assertEqual(len(draft.read_bytes()), 40)
                # Nothing is staged or committed; HEAD and the index are unchanged.
                self.assertEqual(self.git(personal, 'rev-parse', 'HEAD'), head)
                self.assertEqual(self.git(personal, 'diff', '--cached', '--name-only'), '')
                # A leftover draft refuses the next run until it is deleted.
                result = self.mark('--yes')
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('leftover draft', result.stderr)
                self.assertFalse(inventory.exists())
                self.assertEqual(len(draft.read_bytes()), 40)
                draft.unlink()
        if os.geteuid() != 0:
            with self.subTest(case='unwritable docs/plans'):
                plans = inventory.parent
                plans.chmod(0o555)
                self.addCleanup(plans.chmod, 0o755)
                result = self.mark('--yes')
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertFalse(inventory.exists())
                self.assertEqual(self.git(personal, 'rev-parse', 'HEAD'), head)
                plans.chmod(0o755)
        self.run_setup()
        self.assertEqual(self.committed(personal), self.SETUP_PATHS)
        self.assertFalse(draft.exists())
        for text in ('', '{\n  "files": [\n', '[]\n', '{"files": {}}\n'):
            with self.subTest(inventory=text):
                inventory.write_text(text)
                self.expect_stop('is empty or invalid; repair it and commit nothing', personal)
        self.git(personal, 'commit', '-qam', 'broken inventory')
        self.expect_stop('is empty or invalid; repair it and commit nothing', personal)

    def test_readme_setup_refuses_deleted_targets(self):
        """Case 3: a target deleted in the index or in the working tree stops the check."""
        _, personal = self.public_layout()
        self.run_setup()
        for relative in sorted(self.SETUP_PATHS):
            path = personal / relative
            for case in ('staged', 'working tree', 'staged and recreated', 'untracked again'):
                with self.subTest(path=relative, case=case):
                    try:
                        if case == 'working tree':
                            path.unlink()
                        elif case == 'untracked again':
                            self.git(personal, 'rm', '-q', '--cached', '--', relative)
                        else:
                            self.git(personal, 'rm', '-q', '--', relative)
                            if case == 'staged and recreated':
                                path.parent.mkdir(parents=True, exist_ok=True)
                                path.write_text('')
                        self.expect_stop(f'{relative} is deleted in Git', personal)
                    finally:
                        self.git(personal, 'reset', '-q', '--hard', 'HEAD')

    def test_readme_setup_refuses_symlinks(self):
        """Case 4: a symlinked target or parent stops the check; the link target stays
        untouched."""
        _, personal = self.public_layout()
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / 'sentinel').write_text('outside\n')
        dangling = outside / 'missing'
        for relative in ['common', 'docs', 'docs/plans', 'common/alias/.shellinclude',
                         *sorted(self.SETUP_PATHS)]:
            for target in (dangling, outside / 'sentinel', outside):
                with self.subTest(path=relative, target=target.name):
                    link = personal / relative
                    link.parent.mkdir(parents=True, exist_ok=True)
                    link.symlink_to(target)
                    try:
                        self.expect_stop(' is a symlink', personal, outside)
                        self.assertFalse(dangling.exists())
                    finally:
                        link.unlink()

    def test_readme_setup_ignored_paths(self):
        """Case 5: Git's effective ignore rules decide; a negated rule re-includes."""
        _, personal = self.public_layout()
        ignore = personal / '.gitignore'
        exclude = personal / '.git/info/exclude'
        for rules, path, stopped in (
                ('zz-*\n', ignore, zz_relative('add_to_path.sh', 'personal')),
                ('zz-*\n!zz-personal-paths.sh\n', ignore,
                 zz_relative('add_function_for_cmd.sh', 'personal')),
                ('docs/\n!docs/plans/public_release_inventory.json\n', ignore, INVENTORY),
                ('*.json\n', exclude, INVENTORY)):
            with self.subTest(rules=rules, file=path.name):
                original = path.read_bytes() if path.exists() else None
                path.write_text(rules)
                try:
                    self.expect_stop(f'{stopped} is ignored by Git', personal)
                finally:
                    if original is None:
                        path.unlink()
                    else:
                        path.write_bytes(original)
        ignore.write_text('zz-*\n!zz-personal-paths.sh\n!zz-personal-aliases.sh\ndocs/*\n'
                          '!docs/plans/\n')
        result = self.inspect()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.run_setup()
        self.assertEqual(self.committed(personal), self.SETUP_PATHS)
        self.assertEqual(self.porcelain(personal), {'?? .gitignore'})
        self.expect_writers_accept(personal)

    def test_readme_setup_untracked_shown_whatever_status_config(self):
        """status.showUntrackedFiles never hides the pending files from --check."""
        _, personal = self.public_layout()
        for relative in (PATHS_ZZ, ALIAS_ZZ):
            (personal / relative).parent.mkdir(parents=True, exist_ok=True)
            (personal / relative).write_text('')
        (personal / INVENTORY).parent.mkdir(parents=True, exist_ok=True)
        (personal / INVENTORY).write_text(json.dumps({'files': [
            {'source': PATHS_ZZ, 'layer': 'personal'},
            {'source': ALIAS_ZZ, 'layer': 'personal'}]}) + '\n')
        for setting in ('normal', 'no'):
            with self.subTest(showUntrackedFiles=setting):
                self.git(personal, 'config', 'status.showUntrackedFiles', setting)
                before = self.setup_state(personal)
                result = self.inspect()
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                for relative in self.SETUP_PATHS:
                    self.assertIn(f'?? {relative}\n', result.stdout)
                self.assertIn('Pending setup', result.stdout)
                self.assertNotIn('Setup is complete', result.stdout)
                self.assertEqual(self.setup_state(personal), before)
        # The run shows the same untracked files before it stages and commits them.
        result = self.mark('--yes')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for relative in self.SETUP_PATHS:
            self.assertIn(f'?? {relative}\n', result.stdout)
        self.assertEqual(self.committed(personal), self.SETUP_PATHS)
        result = self.inspect()
        self.assertIn('Setup is complete; nothing to change or commit.', result.stdout)

    def clear_unchecked(self, repo, *relatives):
        """The README's two commands; one update-index call applies only one flag mode."""
        self.git(repo, 'update-index', '--no-assume-unchanged', '--', *relatives)
        self.git(repo, 'update-index', '--no-skip-worktree', '--', *relatives)

    def test_readme_setup_refuses_unchecked_files(self):
        """A target that Git does not check for changes (assume-unchanged, skip-worktree,
        core.ignoreStat) stops the check, so a hidden edit cannot pass as complete."""
        _, personal = self.public_layout()
        self.git(personal, 'config', 'core.ignoreStat', 'true')
        self.run_setup()
        self.assertEqual(self.committed(personal), self.SETUP_PATHS)
        inventory = personal / INVENTORY
        data = json.loads(inventory.read_text())
        data['files'].append({'source': 'other.sh', 'layer': 'personal'})
        inventory.write_text(json.dumps(data) + '\n')
        # core.ignoreStat marked the staged files, so Git hides the edit.
        self.assertEqual(self.porcelain(personal), set())
        self.expect_stop(f'{PATHS_ZZ} is marked assume-unchanged or skip-worktree', personal)
        self.git(personal, 'config', '--unset', 'core.ignoreStat')
        # The README's clearing commands make the hidden edit visible again.
        self.clear_unchecked(personal, *sorted(self.SETUP_PATHS))
        result = self.inspect()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f' M {INVENTORY}\n', result.stdout)
        self.assertIn('Pending setup', result.stdout)
        self.git(personal, 'checkout', '-q', '--', INVENTORY)
        for relative in sorted(self.SETUP_PATHS):
            for flag in ('--assume-unchanged', '--skip-worktree'):
                with self.subTest(path=relative, flag=flag):
                    self.git(personal, 'update-index', flag, '--', relative)
                    try:
                        self.expect_stop(f'{relative} is marked assume-unchanged or skip-worktree',
                                         personal)
                    finally:
                        self.clear_unchecked(personal, relative)
        result = self.inspect()
        self.assertIn('Setup is complete; nothing to change or commit.', result.stdout)

    def test_readme_setup_retry_after_refused_commit(self):
        """Case 6: a refused commit leaves the files staged; a rerun names them and then
        commits only them."""
        _, personal = self.public_layout()
        bystander = personal / 'notes.md'
        bystander.write_text('draft\n')
        hook = personal / '.git/hooks/pre-commit'
        hook.parent.mkdir(exist_ok=True)
        hook.write_text('#!/bin/sh\nexit 1\n')
        hook.chmod(0o755)
        head = self.git(personal, 'rev-parse', 'HEAD')
        result = self.mark('--yes')
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('The files stay staged', result.stderr)
        self.assertEqual(self.git(personal, 'rev-parse', 'HEAD'), head)
        before = self.setup_state(personal)
        result = self.inspect()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for relative in self.SETUP_PATHS:
            self.assertIn(f'A  {relative}\n', result.stdout)
        self.assertIn('Pending setup', result.stdout)
        self.assertEqual(self.setup_state(personal), before)
        # Without --yes and without a terminal, the run asks and therefore stops.
        result = self.mark()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.git(personal, 'rev-parse', 'HEAD'), head)
        hook.unlink()
        self.run_setup()
        self.assertEqual(self.git(personal, 'rev-parse', 'HEAD~1'), head)
        self.assertEqual(self.committed(personal), self.SETUP_PATHS)
        self.assertEqual(self.porcelain(personal), {'?? notes.md'})
        self.assertEqual(bystander.read_text(), 'draft\n')
        self.expect_writers_accept(personal)

    def test_readme_setup_refuses_git_operations(self):
        """Case 7: a merge, cherry-pick, revert or rebase in progress stops the check."""
        _, personal = self.public_layout()
        readme = personal / 'README'
        env = dict(self.env, GIT_EDITOR='true')
        self.git(personal, 'switch', '-q', '-c', 'side')
        readme.write_text('side\n')
        self.git(personal, 'commit', '-qam', 'side')
        self.git(personal, 'switch', '-q', 'main')
        for text in ('main\n', 'main 2\n'):
            readme.write_text(text)
            self.git(personal, 'commit', '-qam', text.strip())
        for start, state in ((['merge', 'side'], 'MERGE_HEAD'),
                             (['cherry-pick', 'side'], 'CHERRY_PICK_HEAD'),
                             (['revert', 'HEAD~1'], 'REVERT_HEAD'),
                             (['rebase', 'side'], 'rebase-merge')):
            with self.subTest(operation=start[0]):
                result = subprocess.run(['git', '-C', str(personal), *start], env=env,
                                        text=True, capture_output=True)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertTrue(Path(self.git(personal, 'rev-parse', '--path-format=absolute',
                                              '--git-path', state)).exists())
                self.expect_stop(f'finish or abort the merge, rebase or cherry-pick ({state})',
                                 personal)
                subprocess.run(['git', '-C', str(personal), start[0], '--abort'], env=env,
                               check=True, capture_output=True)
                self.assertEqual(self.git(personal, 'symbolic-ref', 'HEAD'), 'refs/heads/main')

    def test_readme_setup_wrong_checkout(self):
        """The check stops outside the top level of the personal checkout and in the
        published one."""
        generic, personal = self.public_layout()
        self.env['GIT_CEILING_DIRECTORIES'] = str(self.root)
        real = self.root / 'personal-real'
        personal.rename(real)
        plain = self.root / 'plain-dir'
        plain.mkdir()
        for target, text in ((generic, 'this is the published checkout'),
                             (generic / 'common', 'the checkout starts at'),
                             (plain, 'not a Git checkout')):
            with self.subTest(target=target.name):
                personal.symlink_to(target)
                try:
                    before = self.setup_state(generic), self.setup_state(real)
                    result = self.inspect()
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertIn(text, result.stderr)
                    self.assertNotIn('Pending setup', result.stdout)
                    self.assertEqual((self.setup_state(generic), self.setup_state(real)),
                                     before)
                finally:
                    personal.unlink()
        result = self.inspect()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(f'no {personal}', result.stderr)

    def test_readme_setup_keeps_existing_work(self):
        """Case 8: an existing inventory keeps its rows, the script adds only the missing
        rows, and the commit takes only the setup files."""
        _, personal = self.public_layout()
        settings = personal / 'common/personal/.shellinclude/zz-personal-settings.sh'
        aliases = personal / zz_relative('add_function_for_cmd.sh', 'personal')
        inventory = personal / INVENTORY
        rule = personal / 'rules/tool'
        existing_row = {'source': str(settings.relative_to(personal)), 'layer': 'personal'}
        for path, text in ((settings, 'export A=1\n'), (aliases, 'alias ll="ls -l"\n'),
                           (rule, '#!/bin/sh\nexit 0\n'),
                           (inventory, json.dumps({'files': [existing_row]}) + '\n')):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git(personal, 'add', '.')
        self.git(personal, 'commit', '-qm', 'existing work')
        head = self.git(personal, 'rev-parse', 'HEAD')
        # Unfinished work: an edit, an untracked draft and a staged change.
        with settings.open('a') as handle:
            handle.write('export DRAFT=wip\n')
        (personal / 'docs/notes.md').write_text('draft\n')
        rule.write_text('#!/bin/sh\nexit 1\n')
        self.git(personal, 'add', 'rules/tool')
        aliases_before = aliases.read_bytes()
        rows = {relative: {'source': relative, 'layer': 'personal'}
                for relative in sorted(self.SETUP_PATHS - {INVENTORY})}
        for extra, text in (([rows[ALIAS_ZZ], rows[ALIAS_ZZ]], 'has conflicting rows for'),
                            ([dict(rows[ALIAS_ZZ], layer='generic')], 'has conflicting rows for'),
                            ([dict(rows[ALIAS_ZZ], layer='personal'),
                              dict(rows[ALIAS_ZZ], layer='excluded')], 'has conflicting rows for')):
            with self.subTest(rows=extra):
                inventory.write_text(json.dumps({'files': [existing_row, *extra]}) + '\n')
                self.expect_stop(f'{text} {ALIAS_ZZ}', personal)
        inventory.write_text(json.dumps({'files': [existing_row]}) + '\n')
        result = self.inspect()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for relative in rows:
            self.assertIn(f'{relative}: []\n', result.stdout)
        self.assertIn('Pending setup', result.stdout)
        # The inventory is modified in the working tree; the run commits that edit.
        self.run_setup()
        result = self.inspect()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for relative in rows:
            self.assertIn(f'{relative}: ["personal"]\n', result.stdout)
        self.assertEqual(self.git(personal, 'rev-parse', 'HEAD~1'), head)
        self.assertEqual(self.committed(personal), {PATHS_ZZ, INVENTORY})
        committed = json.loads(self.git(personal, 'show', f'HEAD:{INVENTORY}'))['files']
        self.assertEqual(committed[0], existing_row)
        self.assertEqual(sorted(committed[1:], key=lambda row: row['source']),
                         sorted(rows.values(), key=lambda row: row['source']))
        self.assertEqual(aliases.read_bytes(), aliases_before)
        self.assertEqual(self.porcelain(personal),
                         {'M  rules/tool',
                          ' M common/personal/.shellinclude/zz-personal-settings.sh',
                          '?? docs/notes.md'})
        self.assertIn('DRAFT', settings.read_text())
        self.assertEqual(self.git(personal, 'show', ':rules/tool'), '#!/bin/sh\nexit 1')
        # The other edits are still pending, but the setup itself is complete.
        before = self.setup_state(personal)
        result = self.inspect()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Setup is complete; nothing to change or commit.', result.stdout)
        self.assertEqual(self.setup_state(personal), before)
        self.expect_writers_accept(personal)

    def test_readme_migration_from_path_additions(self):
        """A personal path_additions.sh moves into the kept zz-personal-paths.sh."""
        prose = public_file('docs/helper_scripts.md').read_text()
        advice = [p for p in (' '.join(p.split()) for p in re.split(r'\n\n|\n(?=- )', prose))
                  if 'keep that file' in p.lower()]
        self.assertEqual(len(advice), 1, advice)
        self.assertIn('path_additions.sh', advice[0])
        self.assertNotRegex(advice[0].lower(), r'\b(delete|remove|rm)\b')
        _, personal = self.public_layout()
        legacy = personal / PATH_REL
        zz_paths = personal / zz_relative('add_to_path.sh', 'personal')
        entry = 'path=("$HOME/legacy/bin" $path)'
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text(f'# personal PATH entries\n{entry}\n')
        self.git(personal, 'add', '.')
        self.git(personal, 'commit', '-qm', 'legacy PATH entries')
        self.run_setup()
        # The documented migration: keep zz-personal-paths.sh, move the entries.
        self.assertEqual(zz_paths.read_text(), '')
        zz_paths.write_text(f'{entry}\n')
        legacy.write_text('# personal PATH entries\n')
        self.git(personal, 'commit', '-qam', 'move PATH entries')
        with self.registry.open('a') as registry:
            registry.write('writer.default_source=personal\n')
        for label, options in (('default', ''), ('source', '--source personal ')):
            with self.subTest(case=label):
                result = self.run_shell(f'add_to_path.sh {options}--no-git "$HOME/{label}/bin"')
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(f'Appended to {zz_paths}:', result.stdout)
                self.assertIn(f'/{label}/bin', zz_paths.read_text())
                self.assertTrue(zz_paths.read_text().startswith(f'{entry}\n'))
                self.assertEqual(legacy.read_text(), '# personal PATH entries\n')

    def test_usage_examples_work_as_written(self):
        """The --help examples run as written once the personal includes are private."""
        self.public_layout()
        self.run_setup()
        with self.registry.open('a') as registry:
            registry.write('writer.default_source=personal\n')
        (self.home / 'private').mkdir()
        (self.home / 'private/paths.sh').write_text('# private paths\n')
        for script in SCRIPTS:
            help_text = self.call(script, '--help', public=False).stdout
            examples = help_text[help_text.index('Examples'):].splitlines()[1:]
            examples = [line.split('#')[0].strip() for line in examples if line.strip()]
            self.assertGreaterEqual(len(examples), 3)
            for example in examples:
                with self.subTest(script=script, example=example):
                    self.assertTrue(example.startswith(script + ' '))
                    result = self.run_shell(example)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
