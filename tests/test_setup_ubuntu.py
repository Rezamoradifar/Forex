import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock

sys.dont_write_bytecode = True
REPO = Path(__file__).absolute().parents[1]
spec = importlib.util.spec_from_file_location('setup_under_test', REPO / 'setup_ubuntu.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='forex-bootstrap-test-')
        self.base = Path(self.temp.name)
        self.repo = self.base / 'repo'
        self.repo.mkdir()
        for name in list(m.PAYLOAD) + ['checksums.json', 'install.py', 'setup_ubuntu.py']:
            dest = self.repo / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / name, dest)
        self.home = self.base / 'app'
        self.prefix = self.home / 'prefix'
        self.mt5 = self.prefix / 'drive_c/MT5-Research'
        self.state_dir = self.base / 'state'
        self.account = SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid(), pw_dir=str(self.home), pw_shell='/usr/sbin/nologin')
        self.state = {'format':m.MAGIC, 'username':m.USERNAME, 'home':str(self.home), 'prefix':str(self.prefix), 'uid':os.getuid(), 'token':'a'*32, 'ready':False}
        self.patches = patch.multiple(m, APP_HOME=self.home, PREFIX=self.prefix, MT5_DIR=self.mt5,
                                     PREFIX_MARKER=self.prefix / '.forex-research-bootstrap.json',
                                     STATE_DIR=self.state_dir, STATE_FILE=self.state_dir / 'state.json')
        self.patches.start()
        self.stdout = contextlib.redirect_stdout(io.StringIO())
        self.stdout.__enter__()
    def tearDown(self):
        self.stdout.__exit__(None,None,None)
        self.patches.stop()
        self.temp.cleanup()
    def mkdir(self, path):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.chmod(0o700)
    def pe(self, path, architecture=0x8664):
        self.mkdir(path.parent)
        header = bytearray(256)
        header[:2] = b'MZ'
        struct.pack_into('<I', header, 60, 128)
        header[128:134] = b'PE\x00\x00' + struct.pack('<H', architecture)
        with path.open('wb') as f:
            f.write(header)
            f.truncate(1024*1024)
    def marker(self):
        self.mkdir(self.prefix)
        m.atomic_write(m.PREFIX_MARKER, m.json_bytes({'format':m.MAGIC,'token':self.state['token'],'prefix':str(self.prefix)}))
    def actual_fixture(self):
        self.mkdir(self.home)
        self.marker()
        for name in m.BINARIES:
            self.pe(self.mt5 / name)
        library = self.mt5 / 'MQL5/Include/Trade/Trade.mqh'
        self.mkdir(library.parent)
        library.write_text('// fixture standard library\n')
    def test_exact_whitelisted_snapshot(self):
        version, files = m.verified_sources(self.repo)
        self.assertEqual(version, '0.5.0')
        self.assertEqual(set(files), set(m.PAYLOAD) | {'checksums.json','install.py'})
    def test_payload_tamper_fails_before_system_changes(self):
        (self.repo / next(iter(m.PAYLOAD))).write_text('tamper')
        with patch.object(m,'operating_system') as os_call, patch.object(m,'install_packages') as apt:
            with self.assertRaises(m.SetupError):
                m.bootstrap(self.repo)
            os_call.assert_not_called()
            apt.assert_not_called()
            self.assertFalse(self.state_dir.exists())
    def test_installer_tamper_fails(self):
        with (self.repo/'install.py').open('a') as f:
            f.write('\n# changed\n')
        with self.assertRaisesRegex(m.SetupError, 'install.py does not match'):
            m.verified_sources(self.repo)
    def test_manifest_traversal_rejected(self):
        path=self.repo/'checksums.json'; data=json.loads(path.read_text())
        data['files'][0]['source']='../escape'
        path.write_text(json.dumps(data))
        with self.assertRaises(m.SetupError): m.verified_sources(self.repo)
    def test_source_symlink_rejected(self):
        path=self.repo/next(iter(m.PAYLOAD)); saved=self.base/'saved'
        path.rename(saved); path.symlink_to(saved)
        with self.assertRaisesRegex(m.SetupError,'without symlinks'): m.verified_sources(self.repo)
    def test_standard_ubuntu_os_release_symlink(self):
        real=self.base/'usr/lib/os-release'; real.parent.mkdir(parents=True)
        real.write_text('ID=ubuntu\nVERSION_ID="24.04"\nVERSION_CODENAME=noble\n')
        alias=self.base/'etc/os-release'; alias.parent.mkdir()
        alias.symlink_to('../usr/lib/os-release')
        path_factory=lambda value: alias if str(value)=='/etc/os-release' else Path(value)
        with patch.object(m,'Path',side_effect=path_factory), patch.object(m.os,'uname',return_value=SimpleNamespace(machine='x86_64')), patch.object(m,'run',return_value=SimpleNamespace(stdout='amd64\n')):
            self.assertEqual(m.operating_system(), ('24.04','noble'))
    def test_unsupported_ubuntu_release_rejected(self):
        real=self.base/'os-release'; real.write_text('ID=ubuntu\nVERSION_ID="20.04"\nVERSION_CODENAME=focal\n')
        with patch.object(m,'Path',side_effect=lambda value: real if str(value)=='/etc/os-release' else Path(value)):
            with self.assertRaisesRegex(m.SetupError,'Supported systems'): m.operating_system()
    def test_ubuntu_resolute_amd64_supported(self):
        real=self.base/'os-release'
        real.write_text('ID=ubuntu\nVERSION_ID="26.04"\nVERSION_CODENAME=resolute\n')
        path_factory=lambda value: real if str(value)=='/etc/os-release' else Path(value)
        with patch.object(m,'Path',side_effect=path_factory), patch.object(m.os,'uname',return_value=SimpleNamespace(machine='x86_64')), patch.object(m,'run',return_value=SimpleNamespace(stdout='amd64\n')):
            self.assertEqual(m.operating_system(), ('26.04','resolute'))
    def test_ubuntu_resolute_codename_mismatch_rejected(self):
        real=self.base/'os-release'
        real.write_text('ID=ubuntu\nVERSION_ID="26.04"\nVERSION_CODENAME=noble\n')
        with patch.object(m,'Path',side_effect=lambda value: real if str(value)=='/etc/os-release' else Path(value)), patch.object(m,'run') as command:
            with self.assertRaisesRegex(m.SetupError,'version and codename disagree'): m.operating_system()
            command.assert_not_called()
    def test_exact_official_sources_for_all_supported_releases(self):
        for codename, architectures in (('jammy','amd64 i386'),('noble','amd64 i386'),('resolute','amd64')):
            with self.subTest(codename=codename):
                expected=('Types: deb\nURIs: https://dl.winehq.org/wine-builds/ubuntu\n'
                          'Suites: '+codename+'\nComponents: main\nArchitectures: '+architectures+'\n'
                          'Signed-By: /etc/apt/keyrings/winehq-archive.key\n')
                self.assertEqual(m.source_text(codename), expected)
    def mocked_package_install(self, codename, foreign_architectures='', remote_source=None):
        key=self.base/'winehq-archive.key'; key.write_bytes(b'fixture key')
        target=self.base/('winehq-'+codename+'.sources')
        self.package_commands=[]
        def fake_run(command, **kwargs):
            self.package_commands.append([str(value) for value in command])
            if command[:2]==['dpkg','--print-foreign-architectures']:
                return SimpleNamespace(stdout=foreign_architectures,returncode=0)
            if command[:2]==['apt-cache','policy']:
                return SimpleNamespace(stdout='  Candidate: 11.0.0.0~'+codename+'-1\n',returncode=0)
            return SimpleNamespace(stdout='',returncode=0)
        def fake_download(url, limit):
            if url==m.WINE_KEY_URL:
                return b'fixture key'
            self.assertEqual(url,'https://dl.winehq.org/wine-builds/ubuntu/dists/{0}/winehq-{0}.sources'.format(codename))
            return remote_source if remote_source is not None else m.source_text(codename).encode('ascii')
        with patch.object(m,'WINE_KEY',key), patch.object(m,'validate_apt_sources',return_value=target), patch.object(m,'run',side_effect=fake_run), patch.object(m,'download',side_effect=fake_download), patch.object(m,'key_fingerprint'), patch.object(m,'wine_packages_ready',return_value=True):
            m.install_packages(codename)
        return self.package_commands
    def test_package_architecture_changes_follow_official_release(self):
        cases=(('jammy','',True),('noble','',True),('jammy','i386\n',False),
               ('noble','i386\n',False),('resolute','',False),('resolute','i386\n',False))
        for codename, existing, must_add in cases:
            with self.subTest(codename=codename,existing=existing):
                commands=self.mocked_package_install(codename,existing)
                self.assertEqual(['dpkg','--add-architecture','i386'] in commands,must_add)
                self.assertFalse(any('--remove-architecture' in command for command in commands))
                if codename=='resolute':
                    self.assertFalse(any(command[0]=='dpkg' for command in commands))
                installs=[command for command in commands if command[:2]==['apt-get','install']]
                self.assertEqual(len(installs),2)
                self.assertTrue(all('--no-remove' in command for command in installs))
    def test_resolute_rejects_unexpected_i386_source(self):
        incorrect=m.source_text('resolute').replace('Architectures: amd64\n','Architectures: amd64 i386\n').encode('ascii')
        with self.assertRaisesRegex(m.SetupError,'source format changed'):
            self.mocked_package_install('resolute',remote_source=incorrect)
        self.assertFalse(any(command[0]=='dpkg' for command in self.package_commands))
    def test_unknown_existing_home_rejected(self):
        self.mkdir(self.home)
        with patch.object(m,'account_or_none',return_value=None):
            with self.assertRaisesRegex(m.SetupError,'without this bootstrap'): m.preflight_state(None)
    def test_sudo_explicit_no_grants_allows_both_query_exit_codes(self):
        for returncode in (0, 1):
            for hostname in ('ubuntu-server', 'research.example.test', 'host_01'):
                with self.subTest(returncode=returncode, hostname=hostname):
                    m.validate_sudo_listing(returncode,
                        'User forexresearch is not allowed to run sudo on {}.\n'.format(hostname))
    def test_sudo_matching_policy_entries_rejected(self):
        for entry in ('(ALL : ALL) ALL', '(root) NOPASSWD: /usr/bin/id', '(root) !ALL'):
            with self.subTest(entry=entry):
                with self.assertRaisesRegex(m.SetupError, 'matching sudo policy entries'):
                    m.validate_sudo_listing(0,
                        'User forexresearch may run the following commands on test-host:\n    '+entry+'\n')
    def test_sudo_empty_and_error_outputs_fail_closed(self):
        for returncode in (0, 1, 2):
            for output in ('', None, 'sudo: a password is required\n',
                           'sudo: error initializing audit plugin sudoers_audit\n',
                           'sudo: unable to open /etc/sudoers: Permission denied\n',
                           'sudo: unknown user forexresearch\n', 'unexpected success\n'):
                with self.subTest(returncode=returncode, output=output):
                    with self.assertRaisesRegex(m.SetupError, 'Cannot verify'):
                        m.validate_sudo_listing(returncode, output)
    def test_sudo_denial_for_other_identity_is_not_accepted(self):
        for username in ('root', 'forexresearch2', 'otheruser'):
            with self.subTest(username=username):
                with self.assertRaisesRegex(m.SetupError, 'Cannot verify'):
                    m.validate_sudo_listing(0,
                        'User {} is not allowed to run sudo on test-host.\n'.format(username))
    def test_sudo_denial_with_extra_output_is_not_accepted(self):
        denied='User forexresearch is not allowed to run sudo on test-host.\n'
        for extra in ('sudo: unable to resolve host test-host\n', 'unexpected output\n',
                      'User forexresearch may run the following commands on test-host:\n    (ALL) ALL\n'):
            for output in (extra+denied, denied+extra):
                with self.subTest(output=output):
                    with self.assertRaises(m.SetupError):
                        m.validate_sudo_listing(0, output)
    def test_sudo_no_grants_still_rejects_abnormal_exit(self):
        for returncode in (-9, 2, 127):
            with self.subTest(returncode=returncode):
                with self.assertRaisesRegex(m.SetupError, 'Cannot verify'):
                    m.validate_sudo_listing(returncode,
                        'User forexresearch is not allowed to run sudo on test-host.\n')
    def test_account_validation_queries_sudo_without_executing_a_command(self):
        commands=[]
        def fake_run(command, **kwargs):
            commands.append(command)
            if command[0]=='passwd':
                return SimpleNamespace(stdout='forexresearch L 2026-12-19 0 99999 7 -1\n',returncode=0)
            self.assertEqual(command, ['/usr/bin/sudo', '-n', '-l', '-U', 'forexresearch'])
            self.assertEqual(kwargs, {'timeout':30,'capture':True,'allowed':(0,1)})
            return SimpleNamespace(stdout='User forexresearch is not allowed to run sudo on test-host.\n',returncode=0)
        with patch.object(m.grp,'getgrgid',return_value=SimpleNamespace(gr_name=m.USERNAME)), patch.object(m.os,'getgrouplist',return_value=[self.account.pw_gid]), patch.object(m.os,'geteuid',return_value=0), patch.object(m.shutil,'which',return_value='/usr/bin/sudo'), patch.object(m,'run',side_effect=fake_run):
            m.validate_account(self.account,self.state)
        self.assertEqual(len(commands),2)
        self.assertEqual(m.BASE_ENV['LC_ALL'],'C')
        self.assertEqual(m.BASE_ENV['LANG'],'C')
    def test_unknown_existing_prefix_marker_rejected(self):
        self.mkdir(self.prefix)
        with self.assertRaises(m.SetupError): m.check_prefix_marker(self.state['token'])
    def test_prefix_marker_mismatch_rejected(self):
        self.marker()
        with self.assertRaisesRegex(m.SetupError,'not proven'): m.check_prefix_marker('b'*32)
    def test_empty_insecure_state_directory_rejected(self):
        self.state_dir.mkdir(mode=0o777); self.state_dir.chmod(0o777)
        with self.assertRaisesRegex(m.SetupError,'root-owned and private'): m.read_state()
    def test_existing_owned_processes_refused_without_kill(self):
        self.mkdir(self.home)
        with patch.object(m,'account_or_none',return_value=self.account), patch.object(m,'validate_account'), patch.object(m.os,'geteuid',return_value=0), patch.object(m,'owned_processes',return_value=[123]), patch.object(m.os,'killpg') as kill:
            with self.assertRaisesRegex(m.SetupError,'already has running processes'): m.preflight_state(self.state)
            kill.assert_not_called()
    def test_real_binaries_and_standard_library_required(self):
        for name in m.BINARIES: self.pe(self.mt5/name)
        with self.assertRaises(m.SetupError): m.verify_mt5()
        library=self.mt5/'MQL5/Include/Trade/Trade.mqh'; self.mkdir(library.parent); library.write_text('// genuine fixture\n')
        m.verify_mt5()
        (self.mt5/'terminal64.exe').write_bytes(b'MZ')
        with self.assertRaises(m.SetupError): m.verify_mt5()
    def test_wrong_pe_architecture_rejected(self):
        path=self.base/'wrong.exe'; self.pe(path,0x14c)
        with self.assertRaisesRegex(m.SetupError,'native amd64'): m.verify_pe(path)
    def test_key_rejects_extra_primary_and_accepts_subkey(self):
        fpr='fpr:::::::::'+m.WINE_FINGERPRINT+':\n'
        good='pub::::::::::\n'+fpr+'sub::::::::::\nfpr:::::::::'+'1'*40+':\n'
        with patch.object(m,'run',return_value=SimpleNamespace(stdout=good)):
            m.key_fingerprint(b'fixture')
        bad=good+'pub::::::::::\nfpr:::::::::'+'2'*40+':\n'
        with patch.object(m,'run',return_value=SimpleNamespace(stdout=bad)):
            with self.assertRaisesRegex(m.SetupError,'fingerprint changed'): m.key_fingerprint(b'fixture')
    def test_staging_only_whitelisted_files(self):
        self.mkdir(self.home/'staging')
        _,files=m.verified_sources(self.repo)
        # Ownership call is mocked: never chown even temporary data in this test.
        with patch.object(m.os,'chown'):
            stage=m.stage_sources(files,self.account)
        actual={str(path.relative_to(stage)) for path in stage.rglob('*') if path.is_file()}
        self.assertEqual(actual,set(files))
        self.assertNotIn('setup_ubuntu.py',actual)
        m.verified_sources(stage)
    def test_wine_environment_has_only_explicit_private_prefix(self):
        with patch.dict(m.os.environ,{'DISPLAY':':98','XAUTHORITY':'/tmp/private-cookie'},clear=True):
            env=m.wine_environment()
        self.assertEqual(env['WINEPREFIX'],str(self.prefix))
        self.assertEqual(env['WINEARCH'],'wow64')
        self.assertNotIn('HOME',env)
        self.assertNotIn('CODEX_HOME',env)
        self.assertNotIn('LD_PRELOAD',env)
    def test_headless_installer_uses_available_software_manifest(self):
        lib = self.base/'libvulkan_lvp.so'
        lib.touch()
        with patch.multiple(m, VULKAN_ICD_DIR=self.base, LAVAPIPE=lib):
            for name in ('lvp_icd.json','lvp_icd.x86_64.json'):
                path = self.base/name
                path.write_text(json.dumps({'ICD': {'library_path': str(lib)}}))
                graphics = m.headless_graphics()
                self.assertEqual(graphics['VK_DRIVER_FILES'], str(path))
                self.assertEqual(graphics['VK_ICD_FILENAMES'], str(path))
                self.assertEqual(graphics['LIBGL_ALWAYS_SOFTWARE'],'true')
    def test_headless_without_software_driver_does_not_override_vulkan(self):
        with patch.multiple(m, VULKAN_ICD_DIR=self.base, LAVAPIPE=self.base/'missing'), \
                patch.dict(m.os.environ, {'DISPLAY':':98','XAUTHORITY':'/tmp/mock',
                                         'VK_DRIVER_FILES':'ignore','VK_ICD_FILENAMES':'ignore'},clear=True):
            env = m.wine_environment()
            self.assertNotIn('VK_DRIVER_FILES',env)
            self.assertNotIn('VK_ICD_FILENAMES',env)
            self.assertEqual(env['LIBGL_ALWAYS_SOFTWARE'],'true')
            self.assertEqual(env['WINEDEBUG'],'fixme-all')
            self.assertEqual(m.os.environ['VK_DRIVER_FILES'],'ignore')
    def test_headless_ignores_invalid_or_unrelated_manifest(self):
        lib = self.base/'libvulkan_lvp.so'
        lib.touch()
        path = self.base/'lvp_icd.json'
        with patch.multiple(m, VULKAN_ICD_DIR=self.base, LAVAPIPE=lib):
            for body in ('not JSON','[]','{"ICD":null}', '{"ICD":{"library_path":"/tmp/other.so"}}'):
                path.write_text(body)
                self.assertEqual(m.headless_graphics(),{'LIBGL_ALWAYS_SOFTWARE':'true'})
    def test_ready_worker_never_launches_wine_or_terminal(self):
        if os.getuid()==0: self.skipTest('requires ordinary fixture UID')
        self.actual_fixture(); self.mkdir(self.home/'staging')
        with patch.object(m.os,'chown'):
            _,files=m.verified_sources(self.repo); stage=m.stage_sources(files,self.account)
        args=SimpleNamespace(stage=str(stage),token=self.state['token'],ready=True)
        with patch.object(m.pwd,'getpwnam',return_value=self.account), patch.object(m,'initialize_mt5') as init, patch.object(m,'run') as command:
            m.worker(args)
            init.assert_not_called()
            self.assertEqual(command.call_count,1)
            self.assertIn('--mt5-dir',command.call_args.args[0])
    def test_abnormal_worker_shutdown_is_prefix_scoped_and_unprivileged(self):
        self.marker(); process=Mock(pid=4321); process.wait.return_value=7
        with patch.object(m,'run') as run, patch.object(m.os,'killpg') as kill:
            m.cleanup_failed_worker(process,self.state)
            self.assertEqual(run.call_count,2)
            for call in run.call_args_list:
                self.assertEqual(call.args[0][:4],['runuser','--user',m.USERNAME,'--'])
                self.assertEqual(call.kwargs['env']['WINEPREFIX'],str(self.prefix))
            kill.assert_called_once_with(4321,m.signal.SIGTERM)
    def test_idle_wine_requires_successful_wait_in_worker_and_parent(self):
        env = {'WINEPREFIX': str(self.prefix)}
        for parent in (False, True):
            with self.subTest(parent=parent), patch.object(m.subprocess, 'run') as command:
                command.side_effect = [subprocess.CompletedProcess([], 1, ''),
                                       subprocess.CompletedProcess([], 0, '')]
                m.stop_prefix(env, via_runuser=parent)
                launcher = ['runuser', '--user', m.USERNAME, '--'] if parent else []
                self.assertEqual([c.args[0] for c in command.call_args_list],
                                 [launcher + [str(m.WINESERVER), flag] for flag in ('-k', '-w')])
                for call in command.call_args_list:
                    self.assertEqual(call.kwargs['env'], env)
                    self.assertEqual(call.kwargs['timeout'], 30)
    def test_failed_or_timed_out_wait_blocks_completion(self):
        for failure in (subprocess.CompletedProcess([], 1, 'cannot wait'),
                        subprocess.TimeoutExpired('wineserver', 30)):
            with self.subTest(failure=failure), patch.object(m.subprocess, 'run') as command:
                command.side_effect = [subprocess.CompletedProcess([], 1, ''), failure]
                with self.assertRaisesRegex(m.SetupError, 'Wine cleanup failed'):
                    with m.wine_session({'WINEPREFIX': str(self.prefix)}):
                        pass
    def test_wine_kill_diagnostic_and_abnormal_exit_rejected(self):
        for rc, detail in ((1, 'wineserver: not owned by you'), (1, 'runuser: cannot run'), (2, '')):
            with self.subTest(rc=rc, detail=detail), patch.object(m.subprocess, 'run') as command:
                command.return_value = subprocess.CompletedProcess([], rc, detail)
                with self.assertRaises(m.SetupError) as failure:
                    m.stop_prefix({'WINEPREFIX': str(self.prefix)}, via_runuser=True)
                self.assertIn(detail or 'exited 2', str(failure.exception))
    def test_no_shutdown_without_the_private_prefix(self):
        with patch.object(m, 'run') as command:
            for env in ({}, {'WINEPREFIX': str(self.base/'different')}):
                with self.assertRaises(m.SetupError):
                    m.stop_prefix(env)
            command.assert_not_called()
    def test_installer_missing_files_visible_after_wine_has_exited(self):
        self.marker()
        self.mkdir(self.home/'downloads')
        (self.home/'downloads/orocapitalgroup5setup.exe').write_bytes(b'fixture')
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(m, 'wine_environment', return_value={'WINEPREFIX': str(self.prefix)}))
            stack.enter_context(patch.object(m, 'run_wine', side_effect=[0, 1]))
            stack.enter_context(patch.object(m, 'download'))
            stack.enter_context(patch.object(m, 'wait_for', return_value=False))
            command = stack.enter_context(patch.object(m.subprocess, 'run'))
            command.side_effect = [subprocess.CompletedProcess([], 1, ''), subprocess.CompletedProcess([], 0, '')]
            launch = stack.enter_context(patch.object(m.subprocess, 'Popen'))
            with self.assertRaisesRegex(m.SetupError, 'ORO installer exited 1.*verification failed'):
                m.initialize_mt5()
            launch.assert_not_called()
            self.assertEqual(command.call_count, 2)
            for name in m.BINARIES:
                self.assertIn(name, sys.stdout.getvalue())
    def test_secondary_cleanup_error_does_not_replace_primary_failure(self):
        with patch.object(m, 'stop_prefix', side_effect=m.SetupError('wait failed')):
            with self.assertRaisesRegex(m.SetupError, 'original failure'):
                with m.wine_session({'WINEPREFIX': str(self.prefix)}):
                    raise m.SetupError('original failure')
            self.assertIn('wait failed', sys.stdout.getvalue())
    def test_wine_timeout_keeps_cause_and_reaps_process(self):
        process = Mock(returncode=None)
        process.wait.side_effect = [subprocess.TimeoutExpired('setup.exe', 600), 0]
        with patch.object(m.subprocess, 'Popen', return_value=process), patch.object(m, 'stop_prefix') as stop:
            with self.assertRaisesRegex(m.SetupError, 'setup.exe timed out after 600'):
                with m.wine_session({'WINEPREFIX': str(self.prefix)}) as launch:
                    m.run_wine(['setup.exe'], launch, self.base/'install.log', 600)
            stop.assert_called_once()
            self.assertEqual(process.wait.call_count, 2)
    def test_initialized_terminal_stopped_once_per_session_with_orders_disabled(self):
        self.actual_fixture()
        self.mkdir(self.home/'logs')
        terminal = Mock(returncode=None)
        with patch.object(m, 'wine_environment', return_value={'WINEPREFIX': str(self.prefix)}), \
                patch.object(m, 'run_wine', return_value=0), patch.object(m, 'stop_prefix') as stop, \
                patch.object(m.subprocess, 'Popen', return_value=terminal) as launch:
            m.initialize_mt5()
            launch.assert_called_once()
            self.assertIn('/portable', launch.call_args.args[0])
            self.assertEqual(stop.call_count, 2)
            terminal.wait.assert_called_once_with(timeout=30)
            self.assertIn(b'AllowLiveTrading=0', (self.mt5/'research-init.ini').read_bytes())
    def test_incomplete_check_reports_partial_install_without_wine(self):
        self.marker()
        self.pe(self.mt5 / 'terminal64.exe')
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(m, 'operating_system', return_value=('26.04', 'resolute')))
            stack.enter_context(patch.object(m, 'wine_packages_ready', return_value=True))
            stack.enter_context(patch.object(m, 'read_state', return_value=self.state))
            stack.enter_context(patch.object(m, 'preflight_state', return_value=self.account))
            launch = stack.enter_context(patch.object(m.subprocess, 'Popen'))
            self.assertEqual(m.check_mode(self.repo), 0)
            output = sys.stdout.getvalue()
            self.assertIn('Bootstrap state: incomplete', output)
            self.assertIn('terminal64.exe: verified', output)
            self.assertIn('metatester64.exe: Required path does not exist', output)
            launch.assert_not_called()
            self.assertFalse(self.state['ready'])
    def test_cleanup_error_still_terminates_own_xvfb_group(self):
        self.marker(); process=Mock(pid=4322); process.wait.return_value=1
        with patch.object(m,'run',side_effect=m.SetupError('mock cleanup failure')),patch.object(m.os,'killpg') as kill:
            with self.assertRaisesRegex(m.SetupError,'prefix cleanup failed'): m.cleanup_failed_worker(process,self.state)
            kill.assert_called_once_with(4322,m.signal.SIGTERM)
    def test_nonzero_worker_result_triggers_cleanup(self):
        process=Mock(pid=4323); process.wait.return_value=137
        with patch.object(m.subprocess,'Popen',return_value=process),patch.object(m,'cleanup_failed_worker') as cleanup:
            with self.assertRaisesRegex(m.SetupError,'exited 137'): m.run_worker(b'print(1)',self.base/'stage',self.state)
            cleanup.assert_called_once_with(process,self.state)
    def test_readonly_check_never_launches_wine_or_modifies_system(self):
        with patch.object(m,'operating_system',return_value=('24.04','noble')), patch.object(m,'wine_packages_ready',return_value=False), patch.object(m,'read_state',return_value=None), patch.object(m,'preflight_state',return_value=None), patch.object(m,'install_packages') as apt, patch.object(m,'prepare_account') as account, patch.object(m,'run_worker') as wine:
            self.assertEqual(m.check_mode(self.repo),0)
            apt.assert_not_called(); account.assert_not_called(); wine.assert_not_called()
    def test_ready_bootstrap_skips_apt_and_account_changes(self):
        self.actual_fixture(); self.mkdir(self.home/'staging'); self.mkdir(self.state_dir)
        state=dict(self.state,ready=True)
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(m,'operating_system',return_value=('24.04','noble')))
            stack.enter_context(patch.object(m.os,'geteuid',return_value=0))
            stack.enter_context(patch.object(m.shutil,'which',return_value='/usr/bin/fixture'))
            stack.enter_context(patch.object(m,'setup_lock',return_value=contextlib.nullcontext()))
            stack.enter_context(patch.object(m,'read_state',return_value=state))
            stack.enter_context(patch.object(m,'preflight_state',return_value=self.account))
            stack.enter_context(patch.object(m.shutil,'disk_usage',return_value=SimpleNamespace(free=4*1024**3)))
            stack.enter_context(patch.object(m,'stage_sources',return_value=self.home/'staging/fixture'))
            runner=stack.enter_context(patch.object(m,'run_worker'))
            stack.enter_context(patch.object(m,'owned_processes',return_value=[]))
            apt=stack.enter_context(patch.object(m,'install_packages'))
            account=stack.enter_context(patch.object(m,'prepare_account'))
            wine=stack.enter_context(patch.object(m,'wine_packages_ready',return_value=False))
            m.bootstrap(self.repo)
            runner.assert_called_once(); apt.assert_not_called(); account.assert_not_called(); wine.assert_not_called()
    def test_bounded_wait_allows_transient_but_rejects_persistent_processes(self):
        with patch.object(m.time,'sleep'):
            self.assertTrue(m.wait_for(Mock(side_effect=[False,False,True]),15))
        with patch.object(m.time,'monotonic',side_effect=[0,0,20]),patch.object(m.time,'sleep'):
            self.assertFalse(m.wait_for(lambda:False,15))

if __name__=='__main__':
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(BootstrapTests)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    evidence={'kind':'temporary fixture and mocked boundary checks','tests_run':result.testsRun,
              'failures':len(result.failures),'errors':len(result.errors),'skipped':len(result.skipped),
              'test_names':[name for name in unittest.defaultTestLoader.getTestCaseNames(BootstrapTests)],
              'system_changes_executed':False,'fresh_ubuntu_end_to_end_tested':False}
    print(json.dumps(evidence, indent=2))
    sys.exit(not result.wasSuccessful())
