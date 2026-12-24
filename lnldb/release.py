"""
The build the site is running, for the page footer, for asset URLs and for error reports.

Read straight from the ``.git`` folder, so it works where the ``git`` program is not installed.
"""
import os


def _read(*path):
    with open(os.path.join(*path)) as handle:
        return handle.read().strip()


def git_sha(path):
    """
    The commit checked out in the repository at ``path``, or None if that cannot be worked out.

    Copes with a detached HEAD, with refs that have been packed, and with a worktree (where
    ``.git`` is a file naming the real folder).
    """
    try:
        git_dir = os.path.join(path, '.git')
        if os.path.isfile(git_dir):
            # A worktree or submodule: ".git" holds "gitdir: <path>".
            pointer = _read(git_dir)
            if not pointer.startswith('gitdir:'):
                return None
            git_dir = os.path.normpath(os.path.join(path, pointer[len('gitdir:'):].strip()))

        head = _read(git_dir, 'HEAD')
        if not head.startswith('ref:'):
            return head or None  # detached: HEAD holds the commit itself
        ref = head[len('ref:'):].strip()

        # A worktree keeps its branches in the main repository's folder.
        common_dir = git_dir
        if os.path.isfile(os.path.join(git_dir, 'commondir')):
            common_dir = os.path.normpath(os.path.join(git_dir, _read(git_dir, 'commondir')))

        ref_file = os.path.join(common_dir, *ref.split('/'))
        if os.path.isfile(ref_file):
            return _read(ref_file) or None

        if os.path.isfile(os.path.join(common_dir, 'packed-refs')):
            for line in _read(common_dir, 'packed-refs').splitlines():
                sha, _, name = line.strip().partition(' ')
                if name == ref:
                    return sha
    except (OSError, UnicodeDecodeError):
        pass
    return None
