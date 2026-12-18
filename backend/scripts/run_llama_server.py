"""Run a local Qwen GGUF through native llama.cpp without changing embeddings."""
import argparse
import os
from pathlib import Path
import shlex
import stat
import shutil
import re
import subprocess
import sys


def metal_device(executable: str) -> str:
    result = subprocess.run([executable, '--list-devices'], check=True, capture_output=True,
                            text=True, timeout=15)
    for line in result.stdout.splitlines():
        match = re.match(r'^\s*((?:Metal|MTL)\w*):\s+\S', line)
        if match:
            return match.group(1)
    raise ValueError('No named Metal device is available; refusing CPU fallback')


def command(args: argparse.Namespace) -> list[str]:
    model = args.model.expanduser().resolve(strict=True)
    with model.open('rb') as stream:
        if stream.read(4) != b'GGUF':
            raise ValueError('Model must be a GGUF file')
    if not 1 <= args.port <= 65535:
        raise ValueError('Port must be between 1 and 65535')
    if args.host != '127.0.0.1' and args.api_key_file is None:
        raise ValueError('Non-loopback binding requires --api-key-file')
    executable = shutil.which('llama-server')
    if executable is None and not args.print_command:
        raise FileNotFoundError('llama-server is missing; install llama.cpp before starting')
    result = [executable or 'llama-server', '--model', str(model), '--alias', args.alias,
              '--host', args.host, '--port', str(args.port), '--n-gpu-layers', '-1',
              '--threads', '4', '--threads-batch', '4', '--ctx-size', '8192', '--parallel', '1',
              '--batch-size', '256', '--ubatch-size', '128', '--chat-template', 'chatml',
              '--no-webui', '--no-slots', '--no-context-shift', '--offline', '--log-verbosity', '2']
    if args.require_metal:
        if executable is None:
            raise FileNotFoundError('llama-server is missing; cannot verify Metal')
        device = metal_device(executable)
        result += ['--device', device]
    if args.api_key_file is not None:
        key_file = args.api_key_file.expanduser().resolve(strict=True)
        if stat.S_IMODE(key_file.stat().st_mode) & 0o077:
            raise ValueError('API key file permissions must be restricted to its owner')
        keys = [line.strip() for line in key_file.read_text().splitlines()
                if line.strip() and not line.lstrip().startswith('#')]
        if not keys or any(len(key) < 32 for key in keys):
            raise ValueError('API key file must contain keys of at least 32 characters')
        result += ['--api-key-file', str(key_file)]
    return result


def argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, required=True, help='Existing local Qwen2.5 GGUF path')
    parser.add_argument('--alias', default='qwen2.5:7b')
    parser.add_argument('--host', choices=('127.0.0.1', '0.0.0.0'), default='127.0.0.1')
    parser.add_argument('--port', type=int, default=11435)
    parser.add_argument('--api-key-file', type=Path)
    parser.add_argument('--require-metal', action='store_true',
                        help='Require a named Metal device and explicitly select it; no CPU fallback')
    parser.add_argument('--print-command', action='store_true')
    return parser


def main(argv=None) -> int:
    parser = argument_parser()
    args = parser.parse_args(argv)
    try:
        invocation = command(args)
        if args.print_command:
            print(shlex.join(invocation))
        else:
            os.execv(invocation[0], invocation)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f'llama-server startup failed: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
