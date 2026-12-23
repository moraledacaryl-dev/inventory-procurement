#!/usr/bin/env python3
"""Root-only synthetic regression: actual restrictive checkout, non-root read."""
import importlib.util
import os
from pathlib import Path
import pwd
import stat
import subprocess
import sys
import tempfile

SPEC = importlib.util.spec_from_file_location('runtime_access', Path(__file__).with_name('prepare-native-runtime-access.py'))
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


def root_regression():
    if os.geteuid() != 0:
        raise SystemExit('Run this disposable root/non-root permission regression as root')
    user = pwd.getpwnam('nobody')
    with tempfile.TemporaryDirectory(prefix='inventory-permission-regression-', dir='/tmp') as tmp:
        parent = Path(tmp)
        parent.chmod(0o755)
        checkout = parent / 'checkout'
        checkout.mkdir(mode=0o755)
        def git(*args):
            return subprocess.check_output(['git', '-C', str(checkout), *args], stderr=subprocess.STDOUT).decode().strip()
        git('init', '-q');git('config', 'user.name', 'Synthetic');git('config', 'user.email', 'synthetic@example.invalid')
        (checkout/'frontend').mkdir();(checkout/'backend').mkdir();(checkout/'backend'/'app.py').write_text('synthetic=1\n')
        (checkout/'frontend'/'base.txt').write_text('base\n');git('add','.');git('commit','-qm','base');base=git('rev-parse','HEAD')
        (checkout/'frontend'/'app'/'change-password').mkdir(parents=True);page=checkout/'frontend'/'app'/'change-password'/'page.tsx';page.write_text('synthetic source\n');git('add','.');git('commit','-qm','new route');target=git('rev-parse','HEAD');git('checkout','--detach',base)
        old_umask=os.umask(0o077)
        try:
            git('checkout','--detach',target)
            # Simulate packages installed by an earlier failed root installer.
            venv=checkout/'backend'/'.venv';(venv/'bin').mkdir(parents=True);(venv/'lib'/'python3.12'/'site-packages'/'fixture').mkdir(parents=True)
            package=venv/'lib'/'python3.12'/'site-packages'/'fixture'/'__init__.py';package.write_text('fixture=1\n')
            (venv/'pyvenv.cfg').write_text('synthetic\n');(venv/'bin'/'python').symlink_to(sys.executable)
            secret=checkout/'frontend'/'.private-untracked';secret.write_text('protected synthetic secret\n')
            outside=parent/'outside-private';outside.write_text('never follow this symlink\n');(venv/'bin'/'not-runtime-link').symlink_to(outside)
        finally:
            os.umask(old_umask)
        def snapshot(path):
            st=path.lstat();return (stat.S_IMODE(st.st_mode),st.st_uid,st.st_gid)
        secret_before=snapshot(secret);outside_before=snapshot(outside);git_before=snapshot(checkout/'.git');page_uid=page.stat().st_uid
        probe='from pathlib import Path; import os,sys; p=Path(sys.argv[1]); list(os.scandir(p/"frontend/app/change-password")); assert (p/"frontend/app/change-password/page.tsx").read_text(); assert (p/"backend/.venv/lib/python3.12/site-packages/fixture/__init__.py").read_text()'
        cmd=['runuser','-u',user.pw_name,'--',sys.executable,'-c',probe,str(checkout)]
        assert subprocess.run(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode!=0, 'fixture must fail before repair'
        assert mod.repair(checkout,user.pw_name,include_venv=True)>0
        subprocess.run(cmd,check=True)
        assert page.stat().st_uid==page_uid and page.stat().st_mode & 0o022==0
        assert snapshot(secret)==secret_before and snapshot(outside)==outside_before and snapshot(checkout/'.git')==git_before
        assert mod.repair(checkout,user.pw_name,include_venv=True)==0, 'repair must be idempotent'
        # Unexpected tracked symlink must fail before touching its target.
        link=checkout/'frontend'/'unsafe-link';link.symlink_to(outside);git('add','frontend/unsafe-link')
        try:mod.repair(checkout,user.pw_name)
        except mod.RepairError:pass
        else:raise AssertionError('tracked symlink not refused')
        assert snapshot(outside)==outside_before
        print('PASS root umask077 checkout and generated venv: non-root read/search repaired; owner, untracked secret, Git metadata and symlink target unchanged')


if __name__=='__main__':
    root_regression()
