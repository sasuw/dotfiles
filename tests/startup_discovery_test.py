#!/usr/bin/env python3
"""Check source-local rule selection and base startup in disposable homes."""

import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent.parent


class StartupDiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix='dotfiles-startup-test-'))
        self.addCleanup(shutil.rmtree, self.home)
        (self.home / '.bin').mkdir()
        (self.home / '.shellinclude').mkdir()
        for name in ('.zshenv', '.zshrc', '.zshvars', '.zshversions'):
            (self.home / name).symlink_to(ROOT / 'common/zsh' / name)
        (self.home / '.bin/common.sh').symlink_to(ROOT / 'common/bin/.bin/common.sh')
        (self.home / '.bin/lib').symlink_to(ROOT / 'common/bin/.bin/lib')
        self.env = dict(os.environ, HOME=str(self.home), TERM='dumb')
        self.env.pop('DOTFILE_DIR', None)
        self.env.pop('DOTFILES_DIR', None)
        self.env.pop('ZDOTDIR', None)

    def shell(self, command, interactive=False):
        args = ['zsh', '-i' if interactive else '-c']
        if interactive:
            args.append('-c')
        result = subprocess.run(args + [command], env=self.env, text=True,
                                capture_output=True, check=True)
        return result.stdout.strip().splitlines()[-1]

    def test_default_hook_and_caller_override(self):
        self.assertEqual(self.shell('print -r -- $DOTFILE_DIR'), str(self.home / 'dotfiles'))
        hook = self.home / '.shellinclude/00-private-root.sh'
        hook.write_text('DOTFILE_DIR="$HOME/custom root"\n')
        self.assertEqual(self.shell('print -r -- $DOTFILE_DIR'), str(self.home / 'custom root'))
        self.env['DOTFILE_DIR'] = str(self.home / 'caller root')
        self.assertEqual(self.shell('print -r -- $DOTFILE_DIR', interactive=True),
                         self.env['DOTFILE_DIR'])
        self.assertEqual(self.shell('source ~/.zshrc; print -r -- $DOTFILE_DIR', interactive=True),
                         self.env['DOTFILE_DIR'])

    def test_interactive_zsh_sources_personal_env_once_before_includes(self):
        marker = self.home / 'markers'
        includes = self.home / '.shellinclude'
        for name, label in (
            ('01-personal-env.sh', 'early'),
            ('10-first.sh', 'first'),
            ('20-second.sh', 'second'),
            ('30-last.zsh', 'zsh'),
        ):
            (includes / name).write_text(f'printf "{label}\\n" >> "$HOME/markers"\n')

        subprocess.run(['zsh', '-i', '-c', 'exit'], env=self.env, stdin=subprocess.DEVNULL,
                       text=True, capture_output=True, check=True)
        self.assertEqual(marker.read_text().splitlines(), ['early', 'first', 'second', 'zsh'])

        marker.unlink()
        os_category = self.shell('print -r -- $OS_CATEGORY')
        localenv_dir = self.home / f'.localenv-interactive-os-{os_category}'
        localenv_dir.mkdir()
        (localenv_dir / '01-personal-env.sh').write_text('printf "localenv\\n" >> "$HOME/markers"\n')

        subprocess.run(['zsh', '-i', '-c', 'exit'], env=self.env, stdin=subprocess.DEVNULL,
                       text=True, capture_output=True, check=True)
        self.assertEqual(marker.read_text().splitlines(),
                         ['localenv', 'early', 'first', 'second', 'zsh'])

    def test_layer_order_and_maven_parity(self):
        includes = self.home / '.shellinclude'
        (self.home / '.bashrc').symlink_to(ROOT / 'common/bash/.bashrc')
        marker = self.home / 'markers'
        layers = (
            ('00-private-values.sh', 'values'),
            ('00-private-root.sh', 'root'),
            ('01-personal-env.sh', 'personal'),
            ('01-site-env.sh', 'site'),
            ('01-private-env.sh', 'private'),
        )
        maven = (
            ('00-maven-versions-env.sh', 'versions'),
            ('maven-exports.sh', 'maven'),
            ('zz-private-maven.sh', 'private-maven'),
        )
        for selected in ((), layers[2:4], layers):
            snippets = selected + (maven if selected == layers else maven[:2])
            for name, label in snippets:
                (includes / name).write_text(f'printf "{label}\\n" >> "$HOME/markers"\n')
            for command in (['bash', '--noprofile', '--norc', '-c', '. ~/.bashrc'],
                            ['zsh', '-i', '-c', 'exit']):
                with self.subTest(shell=command[0], layers=len(selected)):
                    result = subprocess.run(command, env=self.env, stdin=subprocess.DEVNULL,
                                            text=True, capture_output=True, check=True)
                    self.assertEqual(result.stderr, '')
                    self.assertEqual(marker.read_text().splitlines(),
                                     [label for _, label in snippets])
                    marker.unlink()

    def test_zshrc_reload_with_only_the_previous_root_function(self):
        includes = self.home / '.shellinclude'
        for name, label in (
            ('00-private-values.sh', 'values'),
            ('00-private-root.sh', 'root'),
            ('01-personal-env.sh', 'personal'),
            ('01-site-env.sh', 'site'),
            ('01-private-env.sh', 'private'),
            ('10-later.sh', 'later'),
        ):
            (includes / name).write_text(
                f'printf "%s:%s\\n" "{label}" "${{PROMPT_SEPARATOR:+prompt}}" >> "$HOME/markers"\n'
            )
        # -f skips .zshenv. Only the pre-update function is already loaded.
        result = subprocess.run(
            ['zsh', '-f', '-i', '-c', 'dotfiles_init_root() { :; }; source "$HOME/.zshrc"'],
            env=self.env, stdin=subprocess.DEVNULL, text=True, capture_output=True, check=True,
        )
        self.assertEqual(result.stderr, '')
        self.assertEqual((self.home / 'markers').read_text().splitlines(),
                         ['values:', 'root:', 'personal:', 'site:', 'private:', 'later:prompt'])

    def test_shells_start_with_dangling_prerestow_links(self):
        includes = self.home / '.shellinclude'
        for old_name in ('00-personal-root.sh', 'zz-personal-cd.sh', 'zz-personal-paths.sh'):
            (includes / old_name).symlink_to(self.home / 'removed' / old_name)
        (self.home / '.bashrc').symlink_to(ROOT / 'common/bash/.bashrc')
        for command in (['bash', '--noprofile', '--norc', '-c', '. ~/.bashrc; printf "%s" "$DOTFILE_DIR"'],
                        ['zsh', '-i', '-c', 'print -nr -- "$DOTFILE_DIR"']):
            with self.subTest(shell=command[0]):
                result = subprocess.run(command, env=self.env, stdin=subprocess.DEVNULL,
                                        text=True, capture_output=True, check=True)
                self.assertEqual(result.stderr, '')
                self.assertEqual(result.stdout, str(self.home / 'dotfiles'))

    def rule(self, name, env):
        return subprocess.run([ROOT / 'rules' / name], env=env,
                              text=True, capture_output=True)

    def test_version_rules_use_source_pins_before_installing_dotfiles(self):
        empty_home = self.home / 'empty home'
        empty_home.mkdir()
        installs = self.home / 'test installs'
        arch = {'x86_64': 'amd64', 'amd64': 'amd64', 'aarch64': 'arm64',
                'arm64': 'arm64'}.get(platform.machine(), platform.machine())
        lego = installs / f'lego_v4.33.0_{platform.system().lower()}_{arch}' / 'lego'
        env = dict(self.env, HOME=str(empty_home), DOTFILE_DIR=str(self.home / 'ignored'),
                   STOW_INSTALL_ROOT=str(installs), JMETER_INSTALL_ROOT=str(installs),
                   LEGO_INSTALL_ROOT=str(installs))

        for name in ('stow', 'jmeter', 'lego'):
            with self.subTest(rule=name, installed=False):
                result = self.rule(name, env)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr, '')

        for path in (installs / 'stow-2.4.1', installs / 'apache-jmeter-5.6.3', lego.parent):
            path.mkdir(parents=True, exist_ok=True)
        lego.write_text('#!/bin/sh\nexit 99\n')
        lego.chmod(0o755)
        for context in (env, dict(env, DOTFILES_DIR=str(ROOT))):
            for name in ('stow', 'jmeter', 'lego'):
                with self.subTest(rule=name, installed=True, wrapper='DOTFILES_DIR' in context):
                    result = self.rule(name, context)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stderr, '')
        self.assertEqual(list(empty_home.iterdir()), [])

    def test_version_rules_do_not_evaluate_pin_files(self):
        source = self.home / 'source checkout'
        pins = source / 'common/zsh/.zshversions'
        pins.parent.mkdir(parents=True)
        install = self.home / 'install'
        (install / 'stow-fixture').mkdir(parents=True)
        marker = self.home / 'pin-file-executed'
        env = dict(self.env, DOTFILES_DIR=str(source), PIN_TRIPWIRE=str(marker),
                   STOW_INSTALL_ROOT=str(install), STOW_VERSION='fixture')
        for contents, status in [
            ('touch "$PIN_TRIPWIRE"\nSTOW_VERSION=fixture\n', 0),
            ('STOW_VERSION=fixture\nSTOW_VERSION=fixture\n', 1),
            ('STOW_VERSION=$(touch "$PIN_TRIPWIRE")\n', 1),
            ('JMETER_VERSION=fixture\n', 1),
        ]:
            with self.subTest(contents=contents):
                pins.write_text(contents)
                result = self.rule('stow', env)
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertFalse(marker.exists())

    def test_zsh_rules_skip_user_startup(self):
        marker = self.home / 'zsh-startup-executed'
        (self.home / '.zshenv').rename(self.home / '.original-zshenv')
        (self.home / '.zshenv').write_text('touch "$STARTUP_TRIPWIRE"\n')
        tools = self.home / 'tools'
        tools.mkdir()
        for name in ('dpkg',):
            tool = tools / name
            tool.write_text('#!/bin/sh\nexit 0\n')
            tool.chmod(0o755)
        env = dict(self.env, PATH=f'{tools}:{self.env["PATH"]}', STARTUP_TRIPWIRE=str(marker))
        subprocess.run(['zsh', '-c', ':'], env=env, check=True)
        self.assertTrue(marker.exists())
        marker.rename(self.home / 'negative-control')
        for name in ('libgtk',):
            with self.subTest(rule=name):
                result = self.rule(name, env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(marker.exists())

    def test_application_creation_requires_explicit_layer_and_rejects_escape(self):
        layer = self.home / 'company'
        (layer / 'parts/application').mkdir(parents=True)
        outside = self.home / 'outside'
        outside.mkdir()
        (layer / 'parts/application/escape').symlink_to(outside)
        self.assertEqual(self.shell('dotfiles_add_application_config app >/dev/null 2>&1; print $?',
                                    interactive=True), '1')
        self.assertEqual(self.shell(f'dotfiles_add_application_config "{layer}" ../outside >/dev/null 2>&1; print $?',
                                    interactive=True), '1')
        self.assertEqual(self.shell(f'dotfiles_add_application_config "{layer}" escape >/dev/null 2>&1; print $?',
                                    interactive=True), '1')
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(self.shell(f'dotfiles_add_application_config "{layer}" example >/dev/null; print $?',
                                    interactive=True), '0')
        self.assertTrue((layer / 'parts/application/example/default/.shellinclude/default_example.sh').is_file())


if __name__ == '__main__':
    unittest.main()
