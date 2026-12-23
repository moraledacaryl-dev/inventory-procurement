#!/usr/bin/env python3
"""Repair only inaccessible tracked app sources and generated Python runtime files.

Root checkout and pip may inherit a private-backup umask. Runtime/build account
needs read/search access, not ownership or write privileges. Never traverse
symlinks or touch Git metadata, environment files, data, backup or other files.
"""
import argparse
import os
from pathlib import Path, PurePosixPath
import pwd
import stat
import subprocess


class RepairError(RuntimeError):
    pass


def needed_mode(st, uid, groups, required):
    """POSIX access class: owner wins over group, group wins over other."""
    mode = stat.S_IMODE(st.st_mode)
    shift = 6 if st.st_uid == uid else 3 if st.st_gid in groups else 0
    return (mode >> shift) & required == required


def safe_stat(path, directory=None):
    st = path.lstat()
    if stat.S_ISLNK(st.st_mode):
        raise RepairError(f'Symlink is not an approved tracked runtime path: {path}')
    if directory is True and not stat.S_ISDIR(st.st_mode):
        raise RepairError(f'Expected directory: {path}')
    if directory is False and not stat.S_ISREG(st.st_mode):
        raise RepairError(f'Expected regular file: {path}')
    return st


def tracked_sources(root):
    """Git supplies the allowlist; directory ancestors are derived from it."""
    raw = subprocess.check_output(['git', '-C', str(root), 'ls-files', '--stage', '-z', '--', 'frontend', 'backend'])
    paths = {root: (True, 0b001)}  # checkout root: search only, do not grant listing
    for entry in raw.split(b'\0'):
        if not entry:
            continue
        meta, filename = entry.split(b'\t', 1)
        mode, _object, stage = meta.split()
        rel = PurePosixPath(os.fsdecode(filename))
        if rel.is_absolute() or '..' in rel.parts or rel.parts[0] not in ('frontend', 'backend') or stage != b'0':
            raise RepairError('Unexpected Git index path or unresolved conflict')
        if mode not in (b'100644', b'100755'):
            raise RepairError(f'Unsupported tracked runtime entry mode: {rel}')
        p = root.joinpath(*rel.parts)
        paths[p] = (False, 0b101 if mode == b'100755' else 0b100)
        for parent in p.parents:
            if parent == root:
                break
            paths[parent] = (True, 0b101)
    if len(paths) == 1:
        raise RepairError('No tracked frontend/backend paths found')
    return paths


def generated_venv(root):
    """Only the interpreter's generated bin/lib runtime, not arbitrary .venv data."""
    venv = root / 'backend' / '.venv'
    paths = {venv: (True, 0b101), venv / 'pyvenv.cfg': (False, 0b100)}
    safe_stat(venv, True)
    safe_stat(venv / 'pyvenv.cfg', False)
    for directory in (venv / 'bin', venv / 'lib'):
        safe_stat(directory, True)
        paths[directory] = (True, 0b101)
        for dirpath, dirnames, filenames in os.walk(directory, followlinks=False):
            parent = Path(dirpath)
            for name in list(dirnames):
                p = parent / name
                if p.is_symlink():
                    dirnames.remove(name)
                    continue
                safe_stat(p, True)
                paths[p] = (True, 0b101)
            for name in filenames:
                p = parent / name
                if p.is_symlink():
                    continue  # interpreter links are verified by the non-root import probe
                st = safe_stat(p, False)
                paths[p] = (False, 0b101 if stat.S_IMODE(st.st_mode) & 0o111 else 0b100)
    return paths


def repair(root, user, include_venv=False):
    root = Path(root).absolute()
    account = pwd.getpwnam(user)
    uid, gid = account.pw_uid, account.pw_gid
    groups = set(os.getgrouplist(user, gid))
    safe_stat(root, True)
    paths = tracked_sources(root)
    if include_venv:
        safe_stat(root / 'backend', True)
        paths.update(generated_venv(root))
    # Validate every ancestor before touching its children; fail closed on symlinks.
    ordered = sorted(paths, key=lambda p: (len(p.parts), str(p)))
    snapshots = {p: safe_stat(p, paths[p][0]) for p in ordered}
    changed = 0
    for path in ordered:
        st = snapshots[path]
        required = paths[path][1]
        if needed_mode(st, uid, groups, required):
            continue
        mode = stat.S_IMODE(st.st_mode)
        # Operate on the validated inode itself, never a replacement symlink.
        flags = os.O_RDONLY | os.O_NOFOLLOW | (os.O_DIRECTORY if paths[path][0] else 0)
        fd = os.open(path, flags)
        try:
            current = os.fstat(fd)
            if (current.st_dev, current.st_ino) != (st.st_dev, st.st_ino):
                raise RepairError(f'Runtime path changed during repair: {path}')
            if st.st_uid == uid:
                updated = mode | (required << 6)
            else:
                # Keep original uid and existing permission bits; only assign runtime
                # group if no already-associated group grants the account access.
                if st.st_gid not in groups:
                    os.fchown(fd, -1, gid)
                updated = mode | (required << 3)
            os.fchmod(fd, updated)
            if not needed_mode(os.fstat(fd), uid, groups, required):
                raise RepairError(f'Runtime access could not be restored: {path}')
        finally:
            os.close(fd)
        changed += 1
    return changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app-dir', required=True)
    parser.add_argument('--user', required=True)
    parser.add_argument('--include-venv', action='store_true')
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise SystemExit('Native runtime access repair must run as root')
    try:
        count = repair(args.app_dir, args.user, args.include_venv)
    except (OSError, ValueError, RepairError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f'Native runtime access repair failed: {exc}') from exc
    print(f'INVENTORY RUNTIME ACCESS: PASS | repaired {count} inaccessible approved paths')


if __name__ == '__main__':
    main()
