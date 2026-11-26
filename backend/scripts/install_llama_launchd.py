"""Prepare or install a per-user llama-server LaunchAgent on macOS."""
import copy
import os
from pathlib import Path
import plistlib
import shutil
import socket
import subprocess
import sys

from scripts import run_llama_server

LABEL = 'com.health-assistant.llama-server'
BACKEND = Path(__file__).resolve().parents[1]


def configuration(args) -> dict:
    if args.api_key_file is None:
        raise ValueError('LaunchAgent requires --api-key-file')
    validation_args = copy.copy(args)
    validation_args.print_command = False
    invocation = run_llama_server.command(validation_args)
    logs = Path.home() / 'Library' / 'Logs' / 'health-assistant'
    return {
        'Label': LABEL,
        'ProgramArguments': invocation,
        'EnvironmentVariables': {'PATH': str(Path(invocation[0]).parent) + ':/usr/bin:/bin:/usr/sbin:/sbin'},
        'RunAtLoad': True,
        'KeepAlive': True,
        'ThrottleInterval': 30,
        'StandardOutPath': str(logs / 'llama-server.stdout.log'),
        'StandardErrorPath': str(logs / 'llama-server.stderr.log'),
    }


def install(prepared: Path, target: Path, *, replace: bool = False) -> None:
    content = prepared.read_bytes()
    if target.is_symlink():
        raise ValueError('Refusing to replace a symlink LaunchAgent')
    if target.exists():
        existing = target.read_bytes()
        if existing == content:
            return
        if not replace:
            raise ValueError(f'Different LaunchAgent already exists: {target}; use --replace after review')
        prepared.with_suffix('.previous.plist').write_bytes(existing)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('wb' if replace else 'xb') as stream:
        stream.write(content)


def main(argv=None) -> int:
    parser = run_llama_server.argument_parser()
    parser.description = __doc__
    parser.add_argument('--install', action='store_true', help='Install for the next user login')
    parser.add_argument('--replace', action='store_true', help='Back up and replace an existing installed plist')
    parser.add_argument('--start', action='store_true', help='Also bootstrap now; requires --install and a free port')
    args = parser.parse_args(argv)
    if sys.platform != 'darwin':
        parser.error('LaunchAgents are supported only on macOS')
    if args.start and not args.install:
        parser.error('--start requires --install')
    if args.replace and not args.install:
        parser.error('--replace requires --install')
    try:
        payload = configuration(args)
        prepared = BACKEND / 'runtime' / 'llama-server' / (LABEL + '.plist')
        prepared.parent.mkdir(parents=True, exist_ok=True)
        prepared.write_bytes(plistlib.dumps(payload))
        print(f'Prepared: {prepared}')
        if args.install:
            target = Path.home() / 'Library' / 'LaunchAgents' / prepared.name
            Path(payload['StandardErrorPath']).parent.mkdir(parents=True, exist_ok=True)
            install(prepared, target, replace=args.replace)
            print(f'Installed for user login: {target}')
            if args.start:
                with socket.socket() as probe:
                    probe.settimeout(1)
                    if probe.connect_ex(('127.0.0.1', args.port)) == 0:
                        raise ValueError(f'Port {args.port} is occupied; existing server left running. '
                                         'LaunchAgent is installed for next login but not bootstrapped')
                launchctl = shutil.which('launchctl')
                if launchctl is None:
                    raise FileNotFoundError('launchctl is missing')
                subprocess.run([launchctl, 'bootstrap', f'gui/{os.getuid()}', str(target)], check=True)
                print('Bootstrap requested; verify launchctl status, logs and authenticated model health')
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f'LaunchAgent setup failed: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
